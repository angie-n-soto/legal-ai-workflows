"""Check the renamer eval itself: a usable answer key, fair scoring and up-to-date results."""
import re

import run_eval
from run_eval import HERE, chart, read_csv, report, run, score, shared_names

CLIENTS = [{"first_name": "Maria", "last_name": "Rivera"}]
CASE = {"id": "1", "group": "g", "tests": "t", "received": "2026-10-07", "plaintiffs": "Maria Rivera",
        "cause_number": "DC-1", "court": "District Court", "description": "Order", "legible": "yes",
        "expected_confidence": "HIGH", "expected_client": "Maria Rivera",
        "expected_filename": "20261007 RIVERA MARIA ORDER"}


def test_answer_key_is_complete_and_follows_the_naming_rule():
    cases = read_csv("cases.csv")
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


def test_right_needs_both_the_client_and_the_filename():
    assert score(CASE, CLIENTS).right
    assert not score({**CASE, "expected_filename": "20261007 RIVERA MARIA MOTION"}, CLIENTS).right
    # When only a person can tell, naming a client is a wrong guess.
    ask = {**CASE, "expected_client": "", "expected_filename": "", "expected_confidence": "LOW"}
    assert not score(ask, CLIENTS).right
    assert score({**ask, "plaintiffs": "Pat Stranger"}, CLIENTS).right


def test_a_crash_is_reported_as_wrong(monkeypatch):
    def broken(document, clients):
        raise ValueError("bad row")

    monkeypatch.setattr(run_eval, "rename_document", broken)
    result = score(CASE, CLIENTS)
    assert result.rating == run_eval.CRASHED and not result.right


def test_shared_filenames_are_reported():
    assert shared_names([score(CASE, CLIENTS)]) == []
    assert shared_names([score(CASE, CLIENTS)] * 2) == ["20261007 RIVERA MARIA ORDER"]


def test_saved_results_are_up_to_date():
    scores = run()
    hint = "run: python evals/efiling/run_eval.py"
    assert (HERE / "results.md").read_text(encoding="utf-8") == report(scores), hint
    assert (HERE / "results.svg").read_text(encoding="utf-8") == chart(scores), hint
