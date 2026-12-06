"""Select the small native child used to read a measurement parent's floor."""
import os
import shutil


def true_program():
    """Return a stable executable path, or refuse before measuring a failed exec."""
    program = shutil.which('true')
    if program is None:
        raise SystemExit('REFUSED measurement-true-unavailable: no executable true on PATH')
    return os.path.abspath(program)
