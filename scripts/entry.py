"""PyInstaller entry point (a script, so the package is imported absolutely)."""

import sys

from driveshift.cli import main

if __name__ == "__main__":
    sys.exit(main())
