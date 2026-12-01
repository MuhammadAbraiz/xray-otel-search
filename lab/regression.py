"""The pass/fail check for CI. It's separate from the comparison, which just reports what each search found.

EXPECTED is what the four variants and the old SDK gave on AWS Emulator 1.0.826. It is not a claim about real X-Ray.
Usage (checks a saved report again): python lab/regression.py REPORT.json
"""
import json
import sys
from pathlib import Path

ALL = [200, 404, 429, 500]
# These searches don't name a variant, so they also match the other variants' traces.
SHARED = {"error = true", "throttle = true", "fault = true"}
SAME_FOR_ALL = {
    "annotation[shop_order_id]": [],
    "service": ALL,
    "error = true": [404],  # what the emulator does; AWS describes error as any 4xx
    "throttle = true": [429],
    "fault = true": [500],
    "wrong value (control)": [],
}


def expected(order_id, dotted, user):
    found = {"annotation[order_id]": order_id, "annotation[shop.order_id]": dotted, "user": user}
    return {**{k: [200] if v else [] for k, v in found.items()}, **SAME_FOR_ALL}


EXPECTED = {
    "sdk": expected(True, False, True),
    "default": expected(False, False, False),
    "indexed": expected(True, True, False),
    "spanattr": expected(True, True, False),
    "enduser": expected(True, True, True),
}


def problems(report):
    """Return every way the report differs from EXPECTED. An empty list means the check passed."""
    out = []
    if set(report) != set(EXPECTED):
        out.append(f"variants: expected {sorted(EXPECTED)}, got {sorted(report)}")
    for label in sorted(set(report) & set(EXPECTED)):
        v, want = report[label], EXPECTED[label]
        if v["sent"] != len(ALL):
            out.append(f"{label}: sent {v['sent']} traces, expected {len(ALL)}")
        if v["missing"]:
            out.append(f"{label}: these orders' trace IDs were never stored: {v['missing']}")
        if set(v["searches"]) != set(want):
            out.append(f"{label}: the list of searches is different")
        for name in sorted(set(v["searches"]) & set(want)):
            r = v["searches"][name]
            if "error" in r:
                out.append(f"{label}, {name}: the query failed: {r['error']}")
                continue
            if r["found"] != want[name]:
                out.append(f"{label}, {name}: expected {want[name]}, found {r['found']}")
            if r["unknown"]:
                out.append(f"{label}, {name}: matched {r['unknown']} traces this run didn't send")
            if r["other_variants"] and name not in SHARED:
                out.append(f"{label}, {name}: matched {r['other_variants']} traces from other variants")
    return out


def verdict(report):
    """Print the result and return an exit code."""
    found = problems(report)
    for p in found:
        print("UNEXPECTED ", p)
    print(f"regression check: {'FAILED' if found else 'passed'}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(verdict(json.loads(Path(sys.argv[1]).read_text())))
