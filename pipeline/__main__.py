"""Entry point: python -m pipeline <command>."""

import sys

from pipeline.cli import main

if __name__ == "__main__":
    sys.exit(main())
