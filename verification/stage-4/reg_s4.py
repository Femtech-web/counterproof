"""Verifier: run the stage-1 / stage-2 / stage-3 verifier checks against a stage-4 service.

Normalisation (LEDGER K12), applied to every response before the older checks compare it:
- stage 4: an advisory record's `amended_day: null` and `withdrawn_day: null`, and an exposure
  record's `accepted_until: null`, are dropped (stage 4: "always carries"); nothing else.
- s1/s2 only, as in stage 3: a release record's `requires: []` is dropped.
Stage-1 check `stale` is excluded: its scan-two-days-back expectation is replaced by stage 4
("A scan's `day` may be up to 14 lower"); check_s4 late_window re-asserts the rest.

    python reg_s4.py s1 --base ... --strip-plain [--container NAME]
    python reg_s4.py s2 --base ... [--s1-base ...] [--container NAME]
    python reg_s4.py s3 --base ... [--s2-base ...] [--container NAME]
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ("stage-1", "stage-2", "stage-3"):
    sys.path.insert(0, os.path.join(HERE, "..", sub))
import check_s1 as c1  # noqa: E402

_orig = c1.call
DROP_REQUIRES = True


def _adv(a):
    return {k: v for k, v in a.items()
            if not (k in ("amended_day", "withdrawn_day") and v is None)}


def _exp(e):
    return {k: v for k, v in e.items() if not (k == "accepted_until" and v is None)}


def _norm(data):
    if not isinstance(data, dict):
        return data
    data = dict(data)
    if isinstance(data.get("advisory"), dict):
        data["advisory"] = _adv(data["advisory"])
    if isinstance(data.get("exposures"), list):
        data["exposures"] = [_exp(e) if isinstance(e, dict) else e for e in data["exposures"]]
    if DROP_REQUIRES and isinstance(data.get("release"), dict) \
            and data["release"].get("requires") == []:
        data["release"] = {k: v for k, v in data["release"].items() if k != "requires"}
    return data


def call(*a, **kw):
    s, d = _orig(*a, **kw)
    return s, _norm(d)


c1.call = call

if __name__ == "__main__":
    which = sys.argv.pop(1)
    if which == "s1":
        if "--only" not in sys.argv:
            sys.argv += ["--only", ",".join(f.__name__ for f in c1.CHECKS if f.__name__ != "stale")]
        c1.main()
    elif which == "s2":
        import check_s2 as c2
        c2.call = call
        c2.main()
    else:
        DROP_REQUIRES = False
        import check_s3 as c3
        c3.call = call
        c3.main()
