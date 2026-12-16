import os
import sys


def exe_dir():
    """Folder of the packaged executable the user launched.

    Nuitka onefile runs from an extraction dir (e.g. %LOCALAPPDATA%/ScoringHero/<build>),
    where sys.executable lives; sys.argv[0] is the launched .exe.
    """
    if os.environ.get("NUITKA_ONEFILE_PARENT"):
        return os.path.dirname(os.path.abspath(sys.argv[0]))
    return os.path.dirname(os.path.abspath(sys.executable))
