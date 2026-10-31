"""Dispatcher entry point.

Started as ``python dispatch_entry.py dispatch --server ...``. Used instead of the
``cairn.exe`` console script because uv trampolines embed absolute paths and break
when the project directory is moved.
"""

from cairn.cli import main

if __name__ == "__main__":
    main()
