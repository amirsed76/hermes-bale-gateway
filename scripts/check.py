"""Offline tests against the installed Hermes and its existing dependencies.

Call with a Python interpreter whose environment already contains Hermes deps.
Does not invoke the Hermes launcher (which may trigger dependency installation).
"""
import argparse
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest

parser=argparse.ArgumentParser()
parser.add_argument("--hermes-root",type=Path,default=Path.home()/".hermes/hermes-agent")
args=parser.parse_args()
project=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(project),str(args.hermes_root.resolve())]
with tempfile.TemporaryDirectory(prefix="bale-gateway-tests-") as home:
    # Tests have no credentials or external network access, including imports.
    os.environ.clear()
    os.environ.update(HOME=home,HERMES_HOME=home)
    def deny_network(*args,**kwargs): raise RuntimeError("Network disabled during offline tests")
    socket.socket.connect=deny_network
    socket.socket.connect_ex=deny_network
    tests=unittest.defaultTestLoader.discover(str(project/"tests"))
    result=unittest.TextTestRunner(verbosity=2).run(tests)
    raise SystemExit(0 if result.wasSuccessful() else 1)
