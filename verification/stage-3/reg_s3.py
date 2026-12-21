"""Verifier: run the stage-1 / stage-2 verifier checks against a stage-3 service. The only
normalisation is the stage-3 change "The release record always shows `requires`, `[]` when
there is none": a release record whose `requires` is `[]` has that one key dropped before the
older checks compare shapes. Everything else is compared exactly as before.

    python reg_s3.py s1 --base ... --strip-plain [--container NAME]
    python reg_s3.py s2 --base ... [--s1-base ...] [--container NAME]
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "stage-1"))
sys.path.insert(0, os.path.join(HERE, "..", "stage-2"))
import check_s1 as c1  # noqa: E402

_orig = c1.call


def _norm(data):
    if isinstance(data, dict) and isinstance(data.get("release"), dict) \
            and data["release"].get("requires") == []:
        data = {**data, "release": {k: v for k, v in data["release"].items() if k != "requires"}}
    return data


def call(*a, **kw):
    s, d = _orig(*a, **kw)
    return s, _norm(d)


c1.call = call

if __name__ == "__main__":
    which = sys.argv.pop(1)
    if which == "s1":
        c1.main()
    else:
        import check_s2 as c2
        c2.call = call
        c2.main()
