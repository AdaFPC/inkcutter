"""Run one cut job in a console window (spawned by the Inkscape extension).

python cricut_cut_job.py <job.json>
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.dirname(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from cricut_link.runner import main  # noqa: E402


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: cricut_cut_job.py <job.json>")
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
