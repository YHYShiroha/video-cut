"""支持 ``python -m videocut``。"""

import sys

from videocut.cli import main

if __name__ == "__main__":
    sys.exit(main())
