"""Run project tools with Hermes' already installed dependency environment."""
import argparse
import os
from pathlib import Path
import sys

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("--hermes-root",type=Path,default=Path.home()/".hermes/hermes-agent")
parser.add_argument("command",choices=["test","install"])
args, remaining=parser.parse_known_args()
root=args.hermes_root.resolve()
sys.path.insert(0,str(root))
from pm.environments import project_python
python=project_python(root)
if not python.is_file():
    parser.error("Hermes dependency environment is missing; repair the Hermes installation first")
target=Path(__file__).parent/("check.py" if args.command=="test" else "install.py")
if args.command=="test":remaining=["--hermes-root",str(root),*remaining]
code="import sys, runpy; sys.path.insert(0,sys.argv.pop(1)); runpy.run_path(sys.argv.pop(1), run_name='__main__')"
os.execv(str(python),[str(python),"-c",code,str(root),str(target),*remaining])
