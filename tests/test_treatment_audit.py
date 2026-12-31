from datetime import date
from decimal import Decimal

import pytest

from legal_workflows.common import provider_key
from legal_workflows.treatment_audit.audit import audit_case, custodian_list, to_markdown, treatment_status

AS_OF = date(2026, 10, 16)


@pytest.fixture
def report(client):
    return audit_case(client.get_claim(10001), client.get_claim_contacts(10001), client.get_ledger(10001),
                      client.get_treatment_notes(10001), client.get_documents(10001), AS_OF)


def flags_for(report, provider):
    return [f.issue for f in report.flags if f.provider == provider]


def test_provider_names_normalize():
    assert provider_key("Metro Pain & Spine") == provider_key("Metro Pain and Spine, PLLC")


def test_one_line_per_provider_with_total(report):
    assert [l.provider for l in report.lines] == [
        "Northside Chiropractic", "Lakeview Imaging Center", "Metro Pain & Spine", "Riverbend Physical Therapy",
    ]
    assert report.total == Decimal("11800.50")
    assert not report.total_is_final


def test_duplicate_ledger_entry_is_flagged_and_not_double_counted(report):
    lakeview = next(l for l in report.lines if l.provider == "Lakeview Imaging Center")
    assert lakeview.total == Decimal("2100.50")
    assert any("duplicate ledger entry" in f for f in flags_for(report, "Lakeview Imaging Center"))


def test_copies_across_folders_are_not_counted_twice(report):
    # Lakeview's bill is in both billing and intake; Metro's is in billing and archive.
    assert not any("does not match" in f for f in flags_for(report, "Lakeview Imaging Center"))
    assert not any("does not match" in f for f in flags_for(report, "Metro Pain & Spine"))


def test_ongoing_treatment_is_never_assumed_finished(report):
    north = next(l for l in report.lines if l.provider == "Northside Chiropractic")
    assert north.possibly_treating and north.not_final
    assert "Follow-up scheduled" in north.status_reason


def test_referral_in_another_note_counts_as_possible_treatment(report):
    river = next(l for l in report.lines if l.provider == "Riverbend Physical Therapy")
    assert river.possibly_treating
    assert any("No ledger entry" in f for f in flags_for(report, "Riverbend Physical Therapy"))
    assert any("only in the intake folder" in f for f in flags_for(report, "Riverbend Physical Therapy"))


def test_discharged_provider_is_finished_but_missing_records_flagged(report):
    metro = next(l for l in report.lines if l.provider == "Metro Pain & Spine")
    assert not metro.possibly_treating and not metro.not_final
    issues = flags_for(report, "Metro Pain & Spine")
    assert "Missing medical records" in issues
    assert any("spelled differently" in f for f in issues)


def test_no_note_and_no_status_means_uncertain():
    treating, reason = treatment_status("Someone", [], None, None, AS_OF)
    assert treating and "No treatment note" in reason


def test_markdown_table_and_custodian_list(client, report):
    md = to_markdown(report)
    assert "| **Total** | | **$11,800.50 NOT FINAL** |" in md
    assert md.index("| Provider |") < md.index("## Red Flags")
    text, flags = custodian_list(client.get_claim_contacts(10001), report)
    assert text.count("Records Custodian for") == 4
    assert "Sam Ortiz, M.D.\nPriya Shah, M.D.\nMetro Pain & Spine" in text
    assert [f.provider for f in flags] == ["Riverbend Physical Therapy"]  # no address: flagged, not invented


# --- Still treating: one sign of ongoing care outweighs a note that sounds finished -----------

def note(day, text, provider="Metro Pain & Spine"):
    return {"provider": provider, "date": day, "text": text}


def status(notes, cms_status=None, last_service=None):
    return treatment_status("Metro Pain & Spine", notes, cms_status, last_service, AS_OF)


DISCHARGED = note("2026-06-30", "Discharged at MMI. Final visit 6/30.")


def test_recent_visit_outweighs_a_discharge_note():
    treating, reason = status([DISCHARGED], "Discharged", date(2026, 10, 9))
    assert treating and "10/09/2026" in reason


def test_visit_outside_the_window_does_not_reopen_a_discharge():
    assert status([DISCHARGED], "Discharged", date(2026, 6, 30))[0] is False


def test_referral_after_a_discharge_means_possibly_treating():
    referral = note("2026-09-05", "Referred client back to Metro Pain and Spine.", "Northside Chiropractic")
    treating, reason = status([DISCHARGED, referral])
    assert treating and "Northside Chiropractic" in reason


def test_referral_that_was_already_finished_does_not_count():
    referral = note("2026-03-01", "Referred client to Metro Pain and Spine.", "Northside Chiropractic")
    assert status([referral, DISCHARGED])[0] is False


def test_upcoming_appointment_outweighs_a_later_discharge():
    booked = note("2026-06-01", "Follow-up scheduled 11/15.")
    treating, reason = status([booked, DISCHARGED])
    assert treating and "11/15/2026" in reason


def test_past_appointment_is_closed_by_a_later_discharge():
    assert status([note("2026-06-01", "Follow-up scheduled 6/15."), DISCHARGED])[0] is False


def test_appointment_without_a_year_can_fall_in_the_next_year():
    booked = note("2026-10-01", "Next visit 1/12.")
    done = note("2026-10-02", "Discharged.")
    treating, reason = status([booked, done])
    assert treating and "01/12/2027" in reason


def test_pain_score_is_not_read_as_an_appointment():
    assert status([note("2026-06-01", "Follow-up visit. Pain 11/12."), DISCHARGED])[0] is False


def test_completed_visit_does_not_close_an_open_treatment_plan():
    plan = note("2026-06-01", "Client continuing care 2x/week.")
    visit = note("2026-06-20", "Session 4 completed.")
    treating, reason = status([plan, visit], "Completed")
    assert treating and "continuing care" in reason


def test_undated_follow_up_note_keeps_the_doubt():
    assert status([note(None, "Follow-up recommended."), DISCHARGED])[0] is True


def test_active_status_in_the_cms_outweighs_a_discharge_note():
    treating, reason = status([DISCHARGED], "Active")
    assert treating and "Active" in reason


def test_finished_mri_closes_its_own_appointment():
    booked = note("2026-03-10", "MRI scheduled 3/20.")
    assert status([booked, note("2026-03-20", "MRI completed. No further imaging ordered.")])[0] is False


def test_completed_treatment_closes_an_older_plan():
    plan = note("2026-04-01", "Client continuing care 2x/week.")
    assert status([plan, note("2026-06-30", "Client completed treatment.")])[0] is False


@pytest.mark.parametrize("written", ["2026-11-15", "Nov 15", "November 15th, 2026", "on 11/15/26"])
def test_appointment_date_formats(written):
    treating, reason = status([note("2026-06-01", f"Next visit {written}."), DISCHARGED])
    assert treating and "11/15/2026" in reason


@pytest.mark.parametrize("text", ["Patient not yet discharged.", "Has not reached MMI.", "Hasn't completed care."])
def test_not_finished_wording_is_not_read_as_finished(text):
    assert status([note("2026-06-30", text)], "Completed")[0] is True


@pytest.mark.parametrize("text, treating", [
    ("Medical records released to attorney.", True), ("Released to light duty.", True), ("Released from care.", False)])
def test_released_counts_only_when_it_is_the_client(text, treating):
    assert status([note("2026-06-30", text)])[0] is treating


@pytest.mark.parametrize("cms_status, treating", [
    ("Finished", False), ("Discharged - MMI", False), ("Not discharged", True), ("Pending", True)])
def test_cms_status_wording(cms_status, treating):
    assert status([], cms_status)[0] is treating


@pytest.mark.parametrize("broken", [note("06/30/2026", "Follow-up needed."), note("2026-06-30", None)])
def test_unreadable_note_never_crashes_or_counts_as_finished(broken):
    assert status([broken])[0] is True


def test_bill_later_than_the_records_counts_as_a_recent_visit(client):
    documents = [
        {"doc_id": "R", "folder": "records", "kind": "record", "provider": "Metro Pain & Spine",
         "service_from": "2026-03-10", "service_to": "2026-06-30"},
        {"doc_id": "B", "folder": "billing", "kind": "bill", "provider": "Metro Pain & Spine", "amount": 3600,
         "service_from": "2026-03-10", "service_to": "2026-10-09"},
    ]
    report = audit_case({}, [], [], [DISCHARGED], documents, AS_OF)
    assert report.lines[0].possibly_treating


# --- Missing charges are never shown as $0.00 ------------------------------------------------

def money_case(charges, bill_amounts=()):
    """One finished provider with these ledger charges and bill amounts."""
    ledger = [{"ledger_id": i, "payee": "Metro Pain & Spine", "entry_type": "Medical Expense",
               "date": f"2026-0{i}-01", "charge": c} for i, c in enumerate(charges, start=1)]
    documents = [{"doc_id": f"B{i}", "folder": "billing", "kind": "bill", "provider": "Metro Pain & Spine",
                  "amount": a, "service_from": "2026-03-10", "service_to": "2026-06-30", "final": True}
                 for i, a in enumerate(bill_amounts)]
    return audit_case({}, [], ledger, [DISCHARGED], documents, AS_OF)


@pytest.mark.parametrize("blank", [None, "", "TBD"])
def test_missing_ledger_charge_is_missing_not_zero(blank):
    report = money_case([blank])
    assert report.lines[0].amount == "MISSING"
    assert "$0.00" not in to_markdown(report)
    assert "| **Total** | | **MISSING** |" in to_markdown(report)
    assert any("no charge amount" in f for f in flags_for(report, "Metro Pain & Spine"))


def test_missing_ledger_charge_uses_the_bill_but_is_not_final():
    report = money_case([None], [1250])
    assert report.lines[0].amount == "$1,250.00 NOT FINAL"
    issues = flags_for(report, "Metro Pain & Spine")
    assert any("no charge amount" in f for f in issues) and not any("does not match" in f for f in issues)


def test_one_missing_charge_makes_the_sum_not_final():
    report = money_case([3600, None], [3600])
    assert report.lines[0].amount == "$3,600.00 NOT FINAL"
    assert not report.total_is_final


def test_bill_without_an_amount_is_flagged_and_not_counted_as_zero():
    report = money_case([], [None])
    assert report.lines[0].amount == "MISSING"
    assert any("Bill has no amount" in f for f in flags_for(report, "Metro Pain & Spine"))


def test_bill_without_an_amount_does_not_look_like_a_mismatch():
    report = money_case([3600], [None])
    assert report.lines[0].amount == "$3,600.00 NOT FINAL"
    assert not any("does not match" in f for f in flags_for(report, "Metro Pain & Spine"))


def test_a_charge_that_really_is_zero_stays_zero():
    assert money_case([0], [0]).lines[0].amount == "$0.00"


# --- The archive folder is reference only: its bills are flagged, never counted ---------------

def document(folder, kind="bill", amount=900, start="2026-03-10", end="2026-06-30", **extra):
    doc = {"doc_id": f"{folder}-{kind}-{amount}", "folder": folder, "kind": kind, "provider": "Metro Pain & Spine",
           "service_from": start, "service_to": end, "final": True, **extra}
    return doc if kind == "record" else {**doc, "amount": amount}


def archive_case(*documents, charge=None):
    ledger = [] if charge is None else [{"ledger_id": 1, "payee": "Metro Pain & Spine", "charge": charge,
                                         "entry_type": "Medical Expense", "date": "2026-06-30"}]
    report = audit_case({}, [], ledger, [DISCHARGED], list(documents), AS_OF)
    return report, report.lines[0], flags_for(report, "Metro Pain & Spine")


def test_bill_only_in_the_archive_is_flagged_not_counted():
    report, line, issues = archive_case(document("archive"))
    assert line.amount == "MISSING" and "900" not in report.total_amount
    assert any("only in the archive folder" in f and "$900.00" in f for f in issues)
    assert not any("intake" in f for f in issues)


def test_archive_bill_does_not_change_a_total_that_has_other_bills():
    _, line, issues = archive_case(document("billing", amount=3600), document("archive"))
    assert line.amount == "$3,600.00"
    assert any("only in the archive folder" in f for f in issues)


def test_archive_bill_does_not_support_a_ledger_entry():
    _, line, issues = archive_case(document("archive"), charge=900)
    assert line.amount == "$900.00"  # from the ledger
    assert any("no supporting bill" in f for f in issues)
    assert any("only in the archive folder" in f for f in issues)


@pytest.mark.parametrize("prints", [("same", "same"), (None, None), ("one", "two")])
def test_archive_copy_of_a_counted_bill_is_ignored(prints):
    kept, copy = prints
    _, line, issues = archive_case(document("billing", fingerprint=kept), document("archive", fingerprint=copy))
    assert line.amount == "$900.00"
    assert not any("archive" in f for f in issues)


def test_records_only_in_the_archive_are_still_missing():
    _, line, issues = archive_case(document("billing", start=None, end=None), document("archive", "record"))
    assert line.period == "Unknown"
    assert "Missing medical records" in issues
    assert any("Record found only in the archive folder" in f for f in issues)


def test_recent_visit_in_the_archive_still_raises_the_doubt():
    _, line, _ = archive_case(document("billing"), document("archive", start="2026-10-09", end="2026-10-09"))
    assert line.possibly_treating and "10/09/2026" in line.status_reason


def test_archive_folder_name_in_capitals_is_not_counted():
    assert archive_case(document("Archive"))[1].amount == "MISSING"


def test_archive_bill_without_an_amount():
    _, line, issues = archive_case(document("archive", amount=None))
    assert line.amount == "MISSING"
    assert any("only in the archive folder" in f and "no amount" in f for f in issues)


def test_archive_copy_never_replaces_the_copy_in_another_folder():
    _, line, issues = archive_case(document("archive", fingerprint="x"), document("other", fingerprint="x"))
    assert line.amount == "$900.00"
    assert not any("archive" in f for f in issues)
