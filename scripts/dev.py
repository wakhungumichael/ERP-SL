#!/usr/bin/env python3
"""Compatibility entry point for the shared Windows/Linux development launcher."""
from pathlib import Path
import os
import shutil
import subprocess
import sys

if __name__ == '__main__':
    node = shutil.which('node')
    if not node:
        raise SystemExit('Node.js is required. See docs/LOCAL_SETUP.md.')
    launcher = Path(__file__).resolve().with_name('dev.mjs')
    command = [node, str(launcher), *sys.argv[1:]]
    if os.name == 'nt':
        # execv on Windows does not quote a Node path containing spaces.
        try:
            raise SystemExit(subprocess.call(command))
        except KeyboardInterrupt:
            raise SystemExit(130)
    os.execv(node, command)
