"""Reconcile treatment status, ledger entries and the document store for one case.

Produces the provider table (Provider, Treatment Period, Total Charge Amount, Total) and a
short list of red flags, each tied to its source. Nothing is invented: unknown dates and
amounts stay blank and are flagged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from ..common import fmt_money, money_or_none, provider_key, to_date

MEDICAL_EXPENSE = "medical expense"
PRIMARY_BILLING, PRIMARY_RECORDS, INTAKE, ARCHIVE = "billing", "records", "intake", "archive"

# Wording in a treatment note that suggests care is not over.
APPOINTMENT_PATTERNS = [r"\bfollow[- ]?up\b", r"\bscheduled\b", r"\bnext visit\b", r"\bappointment\b", r"\bappt\b"]
PLAN_PATTERNS = [
    r"\breferr(ed|al)\b", r"\bcontinu(e|es|ing)\b", r"\brecommend", r"\bplan(ned)?\b", r"\bongoing\b",
    r"(\bnot|n't)\b[^.;,]{0,25}\b(discharged|mmi|completed?|released)\b",  # "not yet discharged"
]
ONGOING_PATTERNS = APPOINTMENT_PATTERNS + PLAN_PATTERNS
# Only these end a whole course of care. "Session 4 completed" is just one finished visit.
DISCHARGE_PATTERNS = [
    r"\bdischarged\b", r"\bmmi\b", r"(?<!records )\breleased\b(?! to)",  # not "records released to attorney"
    r"\bcompleted (all |the |her |his |their )?(course of )?(treatment|care)\b",
    r"\b(treatment|care) (is |was |has been )?completed?\b",
]
FINISHED_PATTERNS = DISCHARGE_PATTERNS + [r"\bcompleted\b", r"\bno further\b"]
FINISHED_STATUSES = {"completed", "discharged", "released", "done", "finished"}
RECENT_VISIT_DAYS = 45

_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
# A date soon after an appointment word: "Follow-up scheduled 10/22", "Next visit: Nov 15, 2026".
_APPOINTMENT_WORD = re.compile("|".join(APPOINTMENT_PATTERNS), re.I)
_NEARBY_DATE = re.compile(
    r"[^.;\d]{0,30}?(?:"
    r"(?P<iso>\d{4}-\d{2}-\d{2})"
    r"|(?P<month>\d{1,2})/(?P<day>\d{1,2})(?:/(?P<year>\d{4}|\d{2}))?"
    r"|\b(?P<name>" + "|".join(_MONTHS) + r")[a-z]*\.? (?P<name_day>\d{1,2})(?:st|nd|rd|th)?(?:,? (?P<name_year>\d{4}))?"
    r")\b", re.I)


@dataclass
class RedFlag:
    provider: str
    issue: str
    source: str


@dataclass
class ProviderLine:
    provider: str
    period_start: date | None = None
    period_end: date | None = None
    total: Decimal | None = None
    not_final: bool = False
    possibly_treating: bool = False
    status_reason: str = ""

    @property
    def period(self) -> str:
        if not self.period_start:
            return "Unknown"
        if self.period_end and self.period_end != self.period_start:
            return f"{self.period_start:%m/%d/%Y} - {self.period_end:%m/%d/%Y}"
        return f"{self.period_start:%m/%d/%Y}"

    @property
    def amount(self) -> str:
        if self.total is None:
            return "MISSING"
        return fmt_money(self.total) + (" NOT FINAL" if self.not_final else "")


@dataclass
class AuditReport:
    case_name: str
    as_of: date
    lines: list[ProviderLine]
    flags: list[RedFlag] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        return sum((l.total for l in self.lines if l.total is not None), Decimal("0.00"))

    @property
    def total_amount(self) -> str:
        if self.lines and all(l.total is None for l in self.lines):
            return "MISSING"
        return fmt_money(self.total) + ("" if self.total_is_final else " NOT FINAL")

    @property
    def total_is_final(self) -> bool:
        return all(l.total is not None and not l.not_final for l in self.lines)


def _matches(patterns: list[str], text: str | None) -> bool:
    return any(re.search(p, text or "", re.I) for p in patterns)


def _note_day(note: dict) -> date | None:
    try:
        return to_date(note.get("date"))
    except ValueError:  # an unreadable date is treated like a missing one
        return None


def _appointments(note: dict, as_of: date) -> list[date]:
    """Appointment dates written in a note. Without a year, it is the first such date after the note."""
    text, written, found = note.get("text") or "", _note_day(note) or as_of, []
    for word in _APPOINTMENT_WORD.finditer(text):
        match = _NEARBY_DATE.match(text, word.end())
        if not match:
            continue
        try:
            if match["iso"]:
                found.append(date.fromisoformat(match["iso"]))
                continue
            month = int(match["month"]) if match["month"] else _MONTHS.index(match["name"].lower()) + 1
            day, year = int(match["day"] or match["name_day"]), match["year"] or match["name_year"]
            if year:
                found.append(date(int(year) + (2000 if len(year) == 2 else 0), month, day))
            else:  # "Next visit 1/12" written in October means next January
                when = date(written.year, month, day)
                found.append(when if when >= written else date(written.year + 1, month, day))
        except ValueError:  # not a real date, such as 13/45
            continue
    return found


def treatment_status(provider: str, notes: list[dict], cms_status: str | None,
                     last_service: date | None, as_of: date) -> tuple[bool, str]:
    """Return (possibly_still_treating, reason). Doubt counts as still treating.

    Every sign of ongoing care is checked before any wording that sounds finished. An older
    sign stops counting only when a later note from this provider closes it.
    """
    key = provider_key(provider)
    mine = sorted((n for n in notes if provider_key(n.get("provider")) == key),
                  key=lambda n: _note_day(n) or date.min)
    ongoing = [n for n in mine if _matches(ONGOING_PATTERNS, n.get("text"))]
    finished = [n for n in mine if n not in ongoing and _matches(FINISHED_PATTERNS, n.get("text"))]
    discharged = [n for n in finished if _matches(DISCHARGE_PATTERNS, n.get("text"))]

    def closed(note: dict, by: list[dict]) -> bool:
        day = _note_day(note)
        return bool(day) and any((_note_day(n) or date.min) > day for n in by)

    for note in reversed(ongoing):
        for when in _appointments(note, as_of):
            if when >= as_of:
                return True, f"Appointment {when:%m/%d/%Y} in treatment note {note.get('date')}: \"{note['text']}\""
    for note in reversed(ongoing):
        # "MRI scheduled 3/20" is settled by "MRI completed"; an open treatment plan needs a discharge.
        one_visit = _appointments(note, as_of) and not _matches(PLAN_PATTERNS, note["text"])
        if not closed(note, finished if one_visit else discharged):
            return True, f"Treatment note {note.get('date')}: \"{note['text']}\""

    # A referral in another provider's note counts as a sign of care with this provider.
    for note in notes:
        text = note.get("text") or ""
        if (key and provider_key(note.get("provider")) != key and key in provider_key(text)
                and re.search(r"\breferr", text, re.I) and not closed(note, finished)):
            return True, f"Referred in {note.get('provider')} note {note.get('date')}: \"{text}\""

    if last_service and (as_of - last_service) <= timedelta(days=RECENT_VISIT_DAYS):
        return True, f"Last date of service {last_service:%m/%d/%Y} is within {RECENT_VISIT_DAYS} days"
    status = (cms_status or "").strip()
    status_finished = status.casefold() in FINISHED_STATUSES or (
        _matches(DISCHARGE_PATTERNS, status) and not _matches(ONGOING_PATTERNS, status))
    if status and not status_finished:
        return True, f"CMS treatment status: {status}"

    if mine and mine[-1] in finished:
        return False, f"Treatment note {mine[-1].get('date')}: \"{mine[-1]['text']}\""
    if status_finished:
        return False, f"CMS treatment status: {status}"
    return True, "No treatment note or status confirms treatment is finished"


def _unique_documents(documents: list[dict]) -> list[dict]:
    """Drop copies of the same file across folders, preferring the cleaned folders."""
    rank = {PRIMARY_BILLING: 0, PRIMARY_RECORDS: 0, INTAKE: 1}
    best: dict[str, dict] = {}
    for doc in sorted(documents, key=lambda d: 3 if _in_archive(d) else rank.get(d.get("folder"), 2)):
        best.setdefault(doc.get("fingerprint") or doc["doc_id"], doc)
    return list(best.values())


def _in_archive(doc: dict) -> bool:
    return str(doc.get("folder") or "").strip().casefold() == ARCHIVE


def _archive_flags(provider: str, archived: list[dict], counted: list[dict]) -> list[RedFlag]:
    """Point out archive documents with no counterpart in the other folders, in case one was misfiled."""
    def content(doc: dict) -> tuple:
        return (doc.get("kind"), money_or_none(doc.get("amount")), doc.get("service_from"), doc.get("service_to"))

    flags, known = [], {content(d) for d in counted}
    for doc in archived:
        if doc.get("kind") not in ("bill", "record") or content(doc) in known:
            continue
        what = "Record"
        if doc["kind"] == "bill":
            amount = money_or_none(doc.get("amount"))
            what = f"Bill ({'no amount' if amount is None else fmt_money(amount)})"
        flags.append(RedFlag(provider, f"{what} found only in the archive folder, so it is not counted; confirm "
                             f"whether it belongs in {PRIMARY_BILLING if doc['kind'] == 'bill' else PRIMARY_RECORDS}",
                             "archive folder"))
    return flags


def _known_sum(amounts: list[Decimal | None]) -> Decimal | None:
    """Add up the amounts that are there. None when there are none, so missing never becomes $0.00."""
    known = [a for a in amounts if a is not None]
    return sum(known) if known else None


def audit_case(claim: dict, contacts: list[dict], ledger: list[dict], notes: list[dict],
               documents: list[dict], as_of: date) -> AuditReport:
    flags: list[RedFlag] = []
    docs = _unique_documents(documents)

    providers: dict[str, str] = {}  # key -> display name, first seen
    for contact in contacts:
        if str(contact.get("role", "")).casefold() == "medical provider":
            providers.setdefault(provider_key(contact["name"]), contact["name"])
    medical = [e for e in ledger if str(e.get("entry_type", "")).casefold() == MEDICAL_EXPENSE]
    for source in medical:
        providers.setdefault(provider_key(source.get("payee")), source.get("payee"))
    for doc in docs:
        providers.setdefault(provider_key(doc.get("provider")), doc.get("provider"))

    status_by_key = {}
    for contact in contacts:
        for f in contact.get("ad_hoc_fields") or []:
            if f.get("label") == "Treatment Status" and f.get("value"):
                status_by_key[provider_key(contact["name"])] = f["value"]

    lines: list[ProviderLine] = []
    for key, name in providers.items():
        entries = [e for e in medical if provider_key(e.get("payee")) == key]
        mine = [d for d in docs if provider_key(d.get("provider")) == key]
        archived = [d for d in mine if _in_archive(d)]
        counted = [d for d in mine if not _in_archive(d)]
        bills = [d for d in counted if d.get("kind") == "bill"]
        records = [d for d in counted if d.get("kind") == "record"]
        flags += _archive_flags(name, archived, counted)
        line = ProviderLine(provider=name)

        # Inconsistent names for one provider across sources.
        spellings = {e.get("payee") for e in entries} | {d.get("provider") for d in bills + records}
        spellings |= {c["name"] for c in contacts if provider_key(c.get("name")) == key}
        if len(spellings - {None}) > 1:
            flags.append(RedFlag(name, "Provider name is spelled differently across sources: "
                                 + "; ".join(sorted(s for s in spellings if s)), "CMS contacts, ledger, documents"))

        # Duplicate ledger entries: same provider, date and charge.
        seen: dict[tuple, dict] = {}
        unique_entries = []
        for e in entries:
            charge = money_or_none(e.get("charge"))
            sig = (e.get("date"), charge)
            if sig in seen:
                flags.append(RedFlag(name, f"Possible duplicate ledger entry: #{e['ledger_id']} repeats "
                                     f"#{seen[sig]['ledger_id']} ({'no charge' if charge is None else fmt_money(charge)} "
                                     f"on {e.get('date')})",
                                     "CMS ledger"))
                continue
            seen[sig] = e
            unique_entries.append(e)

        # Treatment period from records first, then bills.
        dated = records or bills
        starts = [to_date(d.get("service_from")) for d in dated if d.get("service_from")]
        ends = [to_date(d.get("service_to")) for d in dated if d.get("service_to")]
        line.period_start = min(starts) if starts else None
        line.period_end = max(ends) if ends else None

        # The latest visit can be on a bill before its record arrives, or on a misfiled archive document.
        # Those are never counted as charges, but they are a reason to doubt that treatment is over.
        visits = [to_date(d["service_to"]) for d in mine if d.get("service_to")]
        line.possibly_treating, line.status_reason = treatment_status(
            name, notes, status_by_key.get(key), max(visits, default=None), as_of)
        if line.possibly_treating:
            flags.append(RedFlag(name, "May still be treating; verify and update treatment status. "
                                 + line.status_reason, "CMS treatment notes"))

        # Charges: the ledger is the figure used, the bill is the support for it.
        # A blank amount is missing, not zero: it is flagged and keeps the total from being final.
        charges = [money_or_none(e.get("charge")) for e in unique_entries]
        billed = [money_or_none(b.get("amount")) for b in bills]
        line.total, bill_total = _known_sum(charges), _known_sum(billed)
        for entry, charge in zip(unique_entries, charges):
            if charge is None:
                flags.append(RedFlag(name, f"Ledger entry #{entry['ledger_id']} has no charge amount", "CMS ledger"))
        for bill, amount in zip(bills, billed):
            if amount is None:
                flags.append(RedFlag(name, f"Bill has no amount ({bill['doc_id']})", f"{bill['folder']} folder"))
        amounts_missing = None in charges or None in billed

        if not unique_entries:
            where = (", ".join(sorted({b["folder"] for b in bills})) + " folder") if bills else "documents"
            flags.append(RedFlag(name, "No ledger entry for this provider"
                                 + (f"; bill for {fmt_money(bill_total)} found" if bill_total is not None else ""), where))
            line.total = bill_total
        elif not bills:
            flags.append(RedFlag(name, "Ledger entry has no supporting bill", "billing folder"))
        elif line.total is None:
            line.total = bill_total  # the bill is all there is; the missing charge is flagged above
        elif not amounts_missing and bill_total != line.total:
            flags.append(RedFlag(name, f"Ledger charge {fmt_money(line.total)} does not match bills "
                                 f"{fmt_money(bill_total)}", "CMS ledger vs billing folder"))

        if bills and all(b.get("folder") != PRIMARY_BILLING for b in bills):
            flags.append(RedFlag(name, "Bill is only in the intake folder, not in the cleaned billing folder",
                                 "intake folder"))
        if not records:
            flags.append(RedFlag(name, "Missing medical records", "records folder"))
        if not line.period_start:
            flags.append(RedFlag(name, "Treatment dates unknown", "records folder"))

        line.not_final = (line.possibly_treating or amounts_missing
                          or any(b.get("final") is False for b in bills))
        if line.total is None:
            flags.append(RedFlag(name, "No charge amount in the ledger or the bills", "ledger and billing folder"))
        lines.append(line)

    return AuditReport(case_name=claim.get("case_name", ""), as_of=as_of, lines=lines, flags=flags)


def to_markdown(report: AuditReport) -> str:
    out = [
        f"# Treatment Audit: {report.case_name}",
        f"_As of {report.as_of:%m/%d/%Y}. Synthetic demo data._",
        "",
        "| Provider | Treatment Period | Total Charge Amount |",
        "|---|---|---|",
    ]
    out += [f"| {l.provider} | {l.period} | {l.amount} |" for l in report.lines]
    out += [f"| **Total** | | **{report.total_amount}** |", "", "## Red Flags", ""]
    if not report.flags:
        out.append("None.")
    out += [f"- **{f.provider}**: {f.issue} _(Source: {f.source})_" for f in report.flags]
    return "\n".join(out) + "\n"


def custodian_list(contacts: list[dict], report: AuditReport) -> tuple[str, list[RedFlag]]:
    """Records custodian list in a repeating block format. Missing contact info is flagged, not guessed."""
    blocks, flags = [], []
    by_key = {provider_key(c["name"]): c for c in contacts}
    for line in report.lines:
        contact = by_key.get(provider_key(line.provider), {})
        block = ["Records Custodian for"]
        block += list(contact.get("practitioners") or [])
        block.append(contact.get("name") or line.provider)
        if contact.get("address"):
            block.append(contact["address"])
        else:
            flags.append(RedFlag(line.provider, "Missing address for records custodian", "CMS contact"))
        if contact.get("phone"):
            block.append(contact["phone"])
        block.append("(Plaintiff's healthcare provider)")
        blocks.append("\n".join(block))
    return "\n\n".join(blocks) + "\n", flags
