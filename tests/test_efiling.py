import json
from datetime import date

import pytest

from conftest import SAMPLE_INPUTS
from legal_workflows.efiling.renamer import (
    HIGH, LOW, MEDIUM, clean_part, date_code, rename_all, rename_document,
)

CLIENTS = [{"first_name": "Maria", "last_name": "Rivera", "claim_id": 1},
           {"first_name": "Derek", "last_name": "Johnson", "claim_id": 2}]


def doc(plaintiffs, received="2026-10-07", **caption):
    base = {"plaintiffs": plaintiffs, "defendants": ["Example Transport LLC"], "cause_number": "DC-1",
            "court": "District Court", "description": "Motion for Continuance", "legible": True}
    return {"original_filename": "x.pdf", "received": received, "caption": {**base, **caption}}


def test_date_code_is_yyyymmdd_with_leading_zeros():
    assert date_code(date(2026, 10, 8)) == "20261008"
    assert date_code(date(2026, 1, 5)) == "20260105"
    assert date_code(date(2026, 11, 1)) != date_code(date(2026, 1, 11))  # no two dates share a code


def test_clean_part_caps_and_strips_punctuation():
    assert clean_part("Plaintiff's  Original-Petition!") == "PLAINTIFFS ORIGINAL PETITION"


def test_single_known_plaintiff_is_high():
    r = rename_document(doc(["Maria Rivera"]), CLIENTS)
    assert r.confidence == HIGH
    assert r.new_filename == "20261007 RIVERA MARIA MOTION FOR CONTINUANCE"


def test_uses_received_date_not_document_date():
    assert rename_document(doc(["Maria Rivera"], received="2026-10-14"), CLIENTS).new_filename.startswith("20261014 ")


def test_multiple_plaintiffs_is_low_and_says_why():
    r = rename_document(doc(["Derek Johnson", "Tanya Johnson"]), CLIENTS)
    assert r.confidence == LOW
    assert any("Multiple plaintiffs" in reason for reason in r.reasons)


def test_last_name_only_match_is_medium():
    assert rename_document(doc(["M. Rivera"]), CLIENTS).confidence == MEDIUM


def test_unknown_plaintiff_and_illegible_caption_are_low():
    assert rename_document(doc(["Pat Stranger"]), CLIENTS).confidence == LOW
    r = rename_document(doc([], legible=False, description=""), CLIENTS)
    assert r.confidence == LOW and "UNKNOWN CLIENT" in r.new_filename


def test_sample_inbox_sorted_low_and_medium_first(client):
    docs = json.loads((SAMPLE_INPUTS / "efiling_inbox.json").read_text())["documents"]
    order = [r.confidence for r in rename_all(docs, client.list_clients())]
    assert order == sorted(order, key=[LOW, MEDIUM, HIGH].index)
    assert order.count(HIGH) == 2


def rename(*plaintiffs, clients=("Maria Rivera",), **changes):
    """Rename one filing. A client is written "First Last"; the first word is the first name."""
    roster = [dict(zip(("first_name", "last_name"), c.split(" ", 1))) for c in clients]
    return rename_document(doc(list(plaintiffs), **changes), roster)


def test_accented_letters_become_plain_letters():
    assert clean_part("José Muñoz") == "JOSE MUNOZ"
    assert clean_part("Đức Łukasz Søren") == "DUC LUKASZ SOREN"


@pytest.mark.parametrize("caption, client", [
    ("JOSE MUNOZ", "José Muñoz"), ("juan de la cruz", "Juan De La Cruz"), ("Shauna O\u2019Brien", "Shauna O'Brien"),
    ("Thomas Reed, Jr.", "Thomas Reed Jr."),
])
def test_same_name_written_differently_is_high(caption, client):
    r = rename(caption, clients=[client])
    assert (r.confidence, r.client, r.reasons) == (HIGH, client, [])


@pytest.mark.parametrize("caption, client", [
    ("M. Rivera", "Maria Rivera"), ("Maria L. Rivera", "Maria Rivera"), ("Maria Rivera", "M. Rivera"),
    ("Maria Rivera Jr.", "Maria Rivera"), ("Estate of Maria Rivera", "Maria Rivera"),
    ("Maria Rivera, Individually and as Next Friend of A.R.", "Maria Rivera"),
])
def test_partial_name_is_medium_with_a_reason(caption, client):
    r = rename(caption, clients=[client])
    assert (r.confidence, r.client) == (MEDIUM, client)
    assert r.reasons


@pytest.mark.parametrize("caption", ["Sofia Rivera", "Miguel Rivera", "Rivera Maria"])
def test_someone_else_is_never_filed_under_a_client(caption):
    r = rename(caption)
    assert (r.confidence, r.client) == (LOW, "")
    assert "UNKNOWN CLIENT" in r.new_filename and "not in the client list" in r.reasons[0]


def test_name_that_fits_two_clients_is_not_guessed():
    r = rename("Perez", clients=["Carlos Perez", "Luis Perez"])
    assert (r.confidence, r.client) == (LOW, "")
    assert "Carlos Perez, Luis Perez" in r.reasons[0]


def test_father_and_son_need_a_person():
    r = rename("Thomas Reed", clients=["Thomas Reed", "Thomas Reed Jr."])
    assert r.confidence == MEDIUM and "Thomas Reed Jr." in r.reasons[0]


@pytest.mark.parametrize("received", ["", None, "10/07/2026"])
def test_missing_or_unusual_date_is_flagged(received):
    r = rename("Maria Rivera", received=received)
    assert r.confidence == MEDIUM and "eceived date" in r.reasons[0]
    assert r.new_filename.startswith("UNKNOWN DATE ")


def test_letters_a_filename_would_lose_are_flagged():
    assert rename("Li \u738b", clients=["Li \u738b"]).confidence == MEDIUM


def test_no_two_files_get_the_same_name():
    first, copy, other = (doc(["Maria Rivera"], cause_number=c) for c in ("DC-1", "dc-1", "DC-2"))
    for i, d in enumerate((first, copy, other)):
        d["original_filename"] = f"{i}.pdf"
    results = {r.original_filename: r for r in rename_all([first, copy, other], CLIENTS)}
    assert len({r.new_filename for r in results.values()}) == 3
    assert results["0.pdf"].confidence == HIGH
    assert results["1.pdf"].confidence == MEDIUM and "second copy of 0.pdf" in results["1.pdf"].reasons[0]
    assert results["2.pdf"].confidence == MEDIUM and "what makes this one different" in results["2.pdf"].reasons[0]
