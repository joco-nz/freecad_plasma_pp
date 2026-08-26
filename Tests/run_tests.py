#!/home/james/freecad_env/usr/bin/python
"""Test runner — FreeCAD env setup + pytest entry point.

Usage:
    ./Tests/run_tests.py           # Run all tests
    ./Tests/run_tests.py -v        # Verbose
    ./Tests/run_tests.py test_monokrom.py  # Single file
"""
import sys
import os

FC_ENV = os.path.expanduser("~/freecad_env")
sys.path.insert(0, os.path.join(FC_ENV, "usr", "Mod"))
sys.path.insert(0, os.path.join(FC_ENV, "usr", "lib"))
sys.path.insert(0, os.path.join(FC_ENV, "usr", "lib", "python3.11"))
sys.path.insert(0, os.path.join(FC_ENV, "usr", "lib", "python3.11", "lib-dynload"))

import pytest

if __name__ == "__main__":
    pytest.main([os.path.dirname(os.path.abspath(__file__))] + sys.argv[1:])
