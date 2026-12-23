"""Start the tool, then open http://127.0.0.1:8610

  python run.py          simulation: 19 pretend server pairs, nothing leaves this computer
  python run.py --live   real servers over SSH, with its own separate records
"""
import argparse
from pathlib import Path

import uvicorn

from bwupgrade.api import create_app

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--live", action="store_true", help="work on real servers over SSH")
    p.add_argument("--port", type=int, default=8610)
    p.add_argument("--data", default=str(Path(__file__).resolve().parent / "data"))
    a = p.parse_args()
    print(f"\n  {'LIVE: real servers' if a.live else 'Simulation'}: http://127.0.0.1:{a.port}\n")
    uvicorn.run(create_app(a.data, live=a.live), host="127.0.0.1", port=a.port, log_level="warning")
