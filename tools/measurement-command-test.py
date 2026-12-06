#!/usr/bin/env python3
"""Portable native no-op selection for measurement floors, independent of /bin."""
import ast
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CALLERS = ('add-scale-test.py', 'helper-failure-test.py', 'pull-scale-test.py',
           'speed-measure.py', 'diff-scale-test.py', 'diff-scale-measurement-test.py')


class MeasurementCommandTest(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / 'target/tmp'
        scratch.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(prefix='measurement-command-', dir=scratch)
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)

    def resolver(self):
        return runpy.run_path(str(ROOT / 'tools/measurement-command.py'))['true_program']

    def native_true(self):
        found = shutil.which('true', path=os.defpath)
        self.assertIsNotNone(found, 'a native true executable is required for this fixture')
        return found

    def test_true_resolves_from_only_path_entry(self):
        binary = self.work / 'bin'
        binary.mkdir()
        selected = binary / 'true'
        selected.symlink_to(self.native_true())
        resolver = self.resolver()
        with patch.dict(os.environ, PATH=str(binary)):
            command = resolver()
            self.assertEqual(command, str(selected))
            result = subprocess.run([command], cwd=self.work, capture_output=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b'', b''))

    def test_relative_path_stays_valid_after_working_directory_changes(self):
        binary = self.work / 'bin'
        binary.mkdir()
        (binary / 'true').symlink_to(self.native_true())
        resolver = self.resolver()
        original = Path.cwd()
        self.addCleanup(os.chdir, original)
        os.chdir(self.work)
        with patch.dict(os.environ, PATH='bin'):
            command = resolver()
        os.chdir(original)
        self.assertEqual(command, str(binary / 'true'))
        self.assertEqual(subprocess.run([command], cwd=original).returncode, 0)

    def test_missing_true_refuses_by_name(self):
        resolver = self.resolver()
        with patch.dict(os.environ, PATH=str(self.work)):
            with self.assertRaisesRegex(SystemExit, 'REFUSED measurement-true-unavailable:'):
                resolver()

    def test_nonexecutable_true_refuses_by_name(self):
        (self.work / 'true').write_text('not executable\n')
        (self.work / 'true').chmod(0o644)
        resolver = self.resolver()
        with patch.dict(os.environ, PATH=str(self.work)):
            with self.assertRaisesRegex(SystemExit, 'REFUSED measurement-true-unavailable:'):
                resolver()

    def test_floor_callers_use_portable_true(self):
        for name in CALLERS:
            with self.subTest(caller=name):
                tree = ast.parse((ROOT / 'tools' / name).read_text())
                hardcoded = [node.value for node in ast.walk(tree)
                             if isinstance(node, ast.Constant) and node.value in ('/bin/true', '/usr/bin/true')]
                self.assertEqual(hardcoded, [], name + ' hardcodes a true executable')
                uses = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                        and ((isinstance(node.func, ast.Name) and node.func.id == 'true_program')
                             or (isinstance(node.func, ast.Attribute) and node.func.attr == 'true_program'))]
                self.assertTrue(uses, name + ' does not use the portable measurement child')


if __name__ == '__main__':
    unittest.main(verbosity=2)
