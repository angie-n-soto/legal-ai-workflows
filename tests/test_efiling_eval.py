"""Check the renamer eval itself: a usable answer key, fair scoring and up-to-date results."""
import re

import pytest
import run_eval
from run_eval import HERE, chart, read_csv, report, run, score, shared_names

CLIENTS = [{"first_name": "Maria", "last_name": "Rivera"}]
CASE = {"id": "1", "group": "g", "tests": "t", "received": "2026-10-07", "plaintiffs": "Maria Rivera",
        "cause_number": "DC-1", "court": "District Court", "description": "Order", "legible": "yes",
        "expected_confidence": "HIGH", "expected_client": "Maria Rivera",
        "expected_filename": "20261007 RIVERA MARIA ORDER"}


@pytest.mark.parametrize("name", ["cases.csv", "fresh_cases.csv"])
def test_answer_key_is_complete_and_follows_the_naming_rule(name):
    cases = read_csv(name)
    names = {f"{c['first_name']} {c['last_name']}" for c in read_csv("clients.csv")}
    assert len({c["id"] for c in cases}) == len(cases)
    for c in cases:
        where = f"case {c['id']}"
        assert c["expected_confidence"] in run_eval.RATINGS, where
        assert c["legible"] in ("yes", "no"), where
        assert c["expected_client"] in names | {""}, where
        # Excel can rewrite dates as 10/7/2026 when it saves a CSV.
        assert re.fullmatch(r"(\d{4}-\d\d-\d\d)?", c["received"]), f"{where}: write dates as YYYY-MM-DD"
        if c["expected_filename"]:
            assert re.fullmatch(r"\d{8}( [A-Z0-9]+){3,}", c["expected_filename"]), where
            assert c["expected_filename"].startswith(c["received"].replace("-", "")), where
        else:
            assert c["expected_confidence"] != "HIGH", f"{where}: a sure answer needs a filename"


def one(**changes):
    return score([{**CASE, **changes}], CLIENTS)[0]


def test_right_needs_both_the_client_and_the_filename():
    assert one().right
    assert not one(expected_filename="20261007 RIVERA MARIA MOTION").right


def test_naming_a_client_is_wrong_when_only_a_person_can_tell():
    ask = {"expected_client": "", "expected_filename": "", "expected_confidence": "LOW", "legible": "no"}
    guessed = one(**ask)
    assert guessed.rating == "LOW" and guessed.wrong_client and not guessed.right
    assert one(**ask, plaintiffs="Pat Stranger").right


def test_high_is_wrong_when_a_person_should_check():
    result = one(expected_confidence="MEDIUM")
    assert result.rating == "HIGH" and not result.right


def test_one_crash_is_reported_and_the_rest_still_run(monkeypatch):
    def breaks_on_first(document, clients):
        if document["original_filename"] == "case_1.pdf":
            raise ValueError("bad row")

    monkeypatch.setattr(run_eval, "rename_document", breaks_on_first)
    first, second = score([CASE, {**CASE, "id": "2"}], CLIENTS)
    assert first.rating == run_eval.CRASHED and not first.right
    assert second.right


def test_shared_filenames_are_reported():
    assert shared_names([one()]) == []
    assert shared_names([one(), one(id="2")]) == ["20261007 RIVERA MARIA ORDER"]


def test_saved_results_are_up_to_date():
    scores, fresh = run(), run("fresh_cases.csv")
    hint = "run: python evals/efiling/run_eval.py"
    assert (HERE / "results.md").read_text(encoding="utf-8") == report(scores, fresh), hint
    assert (HERE / "results.svg").read_text(encoding="utf-8") == chart(scores), hint
