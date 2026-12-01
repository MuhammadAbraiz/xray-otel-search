"""Offline tests for the pass/fail check. They use a fake X-Ray client and never connect to anything."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lab"))
import compare  # noqa: E402
import regression  # noqa: E402


def good_report():
    return {label: {"sent": 4, "stored": 4, "missing": [], "searches": {
        name: {"expr": name, "found": list(found), "other_variants": 4 if name in regression.SHARED else 0, "unknown": 0}
        for name, found in want.items()}} for label, want in regression.EXPECTED.items()}


def run(report, tmp_path):
    f = tmp_path / "report.json"
    f.write_text(json.dumps(report))
    return subprocess.run([sys.executable, ROOT / "lab/regression.py", f], capture_output=True, text=True)


def test_expected_results_pass(tmp_path):
    p = run(good_report(), tmp_path)
    assert p.returncode == 0 and "regression check: passed" in p.stdout


CONTROL, USER = "wrong value (control)", "user"


@pytest.mark.parametrize("edit,text", [
    (lambda r: r["sdk"]["searches"][CONTROL].update(found=[200]), "expected [], found [200]"),
    (lambda r: r["sdk"]["searches"][CONTROL].update(other_variants=1), "from other variants"),
    (lambda r: r["sdk"]["searches"][CONTROL].update(unknown=1), "didn't send"),
    (lambda r: r["sdk"]["searches"]["error = true"].update(unknown=1), "didn't send"),
    (lambda r: r["default"]["searches"][USER].update(found=[200]), "expected [], found [200]"),
    (lambda r: r["enduser"]["searches"][USER].update(found=[]), "expected [200], found []"),
    (lambda r: r["sdk"]["searches"].update({USER: {"expr": "x", "error": "InvalidRequestException: bad"}}), "query failed"),
    (lambda r: r["indexed"].update(stored=3, missing=[429]), "never stored: [429]"),
    (lambda r: r["indexed"].update(sent=3), "sent 3 traces"),
    (lambda r: r["sdk"]["searches"].pop(CONTROL), "list of searches"),
    (lambda r: r.pop("default"), "variants"),
], ids=["control matches", "control matches another variant", "control matches an unknown trace", "shared search matches an unknown trace",
        "a search finds too much", "an expected trace isn't found", "invalid query", "trace ID not stored", "too few sent",
        "missing search", "missing variant"])
def test_anything_unexpected_exits_1(edit, text, tmp_path):
    report = copy.deepcopy(good_report())
    edit(report)
    p = run(report, tmp_path)
    assert p.returncode == 1 and text in p.stdout and "FAILED" in p.stdout


class FakeXRay:
    class exceptions:
        class InvalidRequestException(Exception):
            response = {"Error": {"Message": "bad filter"}}

    def __init__(self, ids=(), invalid=False):
        self.ids, self.invalid = ids, invalid

    def get_paginator(self, _):
        return self

    def paginate(self, **_):
        if self.invalid:
            raise self.exceptions.InvalidRequestException()
        return [{"TraceSummaries": [{"Id": i} for i in self.ids]}]


def test_every_match_is_counted_including_other_traces():
    row = compare.checks(FakeXRay(["a", "b", "x"]), "sdk", {200: "a"}, {"b"}, 0)[CONTROL]
    assert (row["found"], row["other_variants"], row["unknown"]) == ([200], 1, 1)


def test_an_invalid_filter_is_recorded_as_an_error():
    row = compare.checks(FakeXRay(invalid=True), "sdk", {200: "a"}, set(), 0)[CONTROL]
    assert "bad filter" in row["error"] and "found" not in row
