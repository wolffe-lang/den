"""Check the pinned Linux oracle or the same Git version on macOS."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tomllib


def require_git(git):
    root = Path(__file__).resolve().parents[1]
    with (root / 'den-oracle.toml').open('rb') as manifest:
        pin = tomllib.load(manifest)['oracle']
    if sys.platform == 'darwin':
        version = subprocess.check_output([git, '--version'], text=True, timeout=10).strip()
        if version != pin['version_line']:
            raise SystemExit(f'expected {pin["version_line"]}, got {version}')
    elif hashlib.sha256(Path(git).read_bytes()).hexdigest() != pin['binary_sha256']:
        raise SystemExit('DEN_GIT does not match the pinned oracle binary')
