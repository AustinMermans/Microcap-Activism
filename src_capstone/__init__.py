"""Dissent-lead agent: find microcap shareholders publicly criticising their board.

Pipeline (see ``graph.py``): universe -> collect (per venue) -> store -> resolve
-> extract -> gates -> verify -> rank -> top N.

Design rules enforced across the package:

1. Code supplies every fact (ticker, CIK, market cap, dates, quote match).
   Models only read and judge.
2. Code, not a model, decides what gets searched: every ticker x every enabled venue.
3. API keys arrive in a ``Keys`` object, are passed explicitly, and are never
   written to ``os.environ``, disk or logs.
4. Every run has a ``run_id``; raw items are stored before any model sees them.
5. Only ``verification == "confirmed"`` leads reach the output.
"""

__version__ = "0.1.0"
