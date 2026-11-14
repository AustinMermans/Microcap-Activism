"""Collector tool: reddit_archive. Usage and output: see _tool.py (python reddit_subs.py --loop LOOP --plan | --tickers T1,T2 [--pages N] [--peek K])."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _tool import main  # noqa: E402

if __name__ == "__main__":
    main("reddit_archive")
