"""Time budgets and rate-limit back-off shared by every collector (C1).

A collector's stats dict may carry "_deadline" (epoch seconds). Every request and every pause checks it; past the deadline the
collector stops by raising Deadline, which search.py catches: the records written so far are kept and the venue's stats say
"stopped_at_deadline": true. Live re-fetches for the gates pass no stats, so they never stop on a deadline.

HTTP 429 (rate limited): wait at most BACKOFF_429 seconds, at most TRIES_429 tries per request, then give up on that request and
count it ("rate_limited" per 429 answer, "rate_limit_gave_up" per abandoned request). Never worked around.
"""
import os
import time

BACKOFF_429 = 20      # seconds, upper bound per wait
TRIES_429 = 3         # 429 answers per request before giving up


class Deadline(Exception):
    """The venue's time budget is spent."""


class VenueDown(Deadline):
    """MAX_CONSEC_FAIL requests in a row failed after their retries (5xx or network): the venue is down, stop it early."""


MAX_CONSEC_FAIL = 6


def failed(stats):
    """Record a request that failed after its retries; raise VenueDown after MAX_CONSEC_FAIL in a row (collectors only: needs stats)."""
    if stats is None:
        return
    bump(stats, "failed_requests")
    stats["_consec_fail"] = stats.get("_consec_fail", 0) + 1
    if stats.get("_deadline") and stats["_consec_fail"] >= MAX_CONSEC_FAIL:
        raise VenueDown()


def bump(stats, k, n=1):
    if stats is not None:
        stats[k] = stats.get(k, 0) + n


def check(stats):
    dl = (stats or {}).get("_deadline")
    stop_file = os.environ.get("MICROCAP_RUN_STOP_FILE")
    if (dl and time.time() >= dl) or (stop_file and os.path.isfile(stop_file)):
        raise Deadline()


def nap(sec, stats=None):
    """Sleep, but never past the deadline; raise Deadline if it has passed."""
    check(stats)
    dl = (stats or {}).get("_deadline")
    if dl:
        sec = min(sec, max(0.0, dl - time.time()))
    if sec > 0:
        time.sleep(sec)
    check(stats)


def backoff_429(stats, attempt):
    """Called after the attempt-th 429 (1-based) on one request. Returns False when the request should be given up."""
    bump(stats, "rate_limited")
    if attempt >= TRIES_429:
        bump(stats, "rate_limit_gave_up")
        return False
    nap(min(BACKOFF_429, 5 * 2 ** (attempt - 1) + 5), stats)     # 10 s, then 15 s (both <= 20 s)
    return True
