"""Name e-filed documents as [YYYYMMDD] [CLIENT LAST] [CLIENT FIRST] [DESCRIPTION].

In the original workflow the model read each PDF's caption. This module starts from caption
fields that have already been extracted and applies the naming and confidence rules as code,
so they are deterministic and testable.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

from ..common import to_date

HIGH, MEDIUM, LOW = "HIGH", "MEDIUM", "LOW"
_CONFIDENCE_ORDER = {LOW: 0, MEDIUM: 1, HIGH: 2}
_SUFFIXES = {"JR", "SR", "II", "III", "IV"}
# Legal wording around a name: "Estate of Maria Rivera", "Maria Rivera, Individually and as Next Friend of A.R."
_ROLE_WORDING = re.compile(r"^(THE )?ESTATE OF | (INDIVIDUALLY|AS NEXT FRIEND|AS REPRESENTATIVE|ON BEHALF OF)\b.*$")
# Letters that have no accent to remove, so they need a plain spelling of their own.
_PLAIN_LETTERS = str.maketrans({"đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "ø": "o", "Ø": "O", "ł": "l", "Ł": "L",
                                "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "þ": "th", "Þ": "Th", "ı": "i"})


@dataclass
class RenameResult:
    original_filename: str
    cause_number: str
    new_filename: str
    confidence: str
    plaintiffs: list[str]
    defendants: list[str]
    court: str
    client: str
    description: str
    reasons: list[str] = field(default_factory=list)


def date_code(received: date) -> str:
    """October 8, 2026 -> 20261008. No dashes; month and day keep their leading zeros."""
    return f"{received:%Y%m%d}"


def plain_letters(text: str) -> str:
    """Muñoz -> Munoz. Splits each letter from its accent, then drops the accent."""
    split = unicodedata.normalize("NFKD", text.translate(_PLAIN_LETTERS))
    return "".join(ch for ch in split if not unicodedata.combining(ch))


def clean_part(text: str) -> str:
    """ALL CAPS, single spaces, no accents, punctuation or special characters."""
    text = re.sub(r"['\u2018\u2019`]", "", plain_letters(text)).upper()
    return " ".join(re.sub(r"[^A-Z0-9 ]", " ", text).split())


def has_unwritable_letters(text: str) -> bool:
    """True for letters a filename would lose, such as Chinese or Cyrillic ones."""
    return any(ch.isalpha() and not ch.isascii() for ch in plain_letters(text).upper())


def _split_suffix(name: str) -> tuple[list[str], str]:
    """'Robert Hall Jr.' -> (['ROBERT', 'HALL'], 'JR')"""
    words = clean_part(name).split()
    return (words[:-1], words[-1]) if len(words) > 1 and words[-1] in _SUFFIXES else (words, "")


def _full_name(client: dict) -> str:
    return f"{client['first_name']} {client['last_name']}"


def _partly_matches(words: list[str], client: dict) -> bool:
    """The whole last name matches and the first name could: 'M. Rivera', 'Maria L. Rivera', 'Rivera'."""
    last = _split_suffix(client["last_name"])[0]
    first = clean_part(client["first_name"]).split()
    if not last or words[-len(last):] != last:
        return False
    pairs = zip(words[:-len(last)], first)
    return all(a == b or (1 in (len(a), len(b)) and a[0] == b[0]) for a, b in pairs)


def _match_one(plaintiff: str, clients: list[dict]) -> tuple[list[dict], str, str]:
    """Clients this caption name could be, how well it matches ("full", "partial", "none"), and why."""
    cleaned = clean_part(plaintiff)
    name = _ROLE_WORDING.sub("", cleaned)
    words, suffix = _split_suffix(name)
    if not words:
        return [], "none", "No plaintiff name could be read"

    same_name = [c for c in clients if _split_suffix(_full_name(c))[0] == words]
    exact = [c for c in same_name if _split_suffix(_full_name(c))[1] == suffix]
    if exact and name == cleaned:
        others = [c for c in same_name if c not in exact]
        if others and not suffix:
            return exact, "partial", (f"The client list also has {_full_name(others[0])}; "
                                      f"confirm which one '{plaintiff}' is")
        if len(exact) > 1:
            return exact[:1], "partial", f"The client list has {len(exact)} entries for {_full_name(exact[0])}"
        return exact, "full", ""
    possible = same_name or [c for c in clients if _partly_matches(words, c)]
    names = ", ".join(_full_name(c) for c in possible)
    if len(possible) == 1:
        return possible, "partial", f"Caption name '{plaintiff}' only partly matches client {names}"
    if possible:
        return possible, "none", f"Caption name '{plaintiff}' could be more than one client: {names}"

    similar = [_full_name(c) for c in clients if _split_suffix(c["last_name"])[0] == words[-1:]]
    hint = f" (same last name as {', '.join(similar)})" if similar else ""
    return [], "none", f"'{plaintiff}' is not in the client list{hint}"


def identify_client(plaintiffs: list[str], clients: list[dict]) -> tuple[dict | None, str, list[str]]:
    """Match caption plaintiffs against the firm's client list.

    Returns (client, match_level, reasons). match_level is "full", "partial" or "none".
    Names a client only when exactly one fits.
    """
    matches = [_match_one(p, clients) for p in plaintiffs]
    for level in ("full", "partial"):
        found = {_full_name(m[0][0]): m for m in matches if m[1] == level}
        if len(found) == 1:
            clients_found, _, reason = next(iter(found.values()))
            return clients_found[0], level, [reason] if reason else []
        if found:
            names = ", ".join(found)
            return None, "none", [f"More than one plaintiff matches a firm client: {names}"]
    return None, "none", [m[2] for m in matches]


def rename_document(doc: dict, clients: list[dict]) -> RenameResult:
    caption = doc.get("caption") or {}
    plaintiffs = list(caption.get("plaintiffs") or [])
    defendants = list(caption.get("defendants") or [])
    cause = caption.get("cause_number") or ""
    court = caption.get("court") or ""
    description = clean_part(caption.get("description") or "")

    reasons: list[str] = []
    confidence = HIGH

    raw_date = doc.get("received")
    try:
        received = to_date(raw_date)
        date_problem = "" if received else "Missing received date"
    except ValueError:
        received = None
        date_problem = f"Received date '{raw_date}' is not a date in YYYY-MM-DD form"

    if not caption.get("legible", True) or not plaintiffs:
        confidence = LOW
        reasons.append("Caption is unclear or no plaintiff could be read")

    if len(plaintiffs) > 1:
        confidence = LOW
        reasons.append(f"Multiple plaintiffs ({len(plaintiffs)}); confirm which one is our client")

    client, match, match_reasons = identify_client(plaintiffs, clients) if plaintiffs else (None, "none", [])
    reasons += match_reasons
    if match == "none":
        confidence = LOW
    elif match == "partial" and confidence == HIGH:
        confidence = MEDIUM

    missing = [label for label, value in (("cause number", cause), ("court", court), ("description", description)) if not value]
    if missing:
        reasons.append("Missing from caption: " + ", ".join(missing))
        if confidence == HIGH:
            confidence = MEDIUM

    if date_problem:
        reasons.append(date_problem)
    unwritable = has_unwritable_letters((caption.get("description") or "") + (_full_name(client) if client else ""))
    if unwritable:
        reasons.append("Some letters cannot be written in a filename; type the name by hand")
    if (date_problem or unwritable) and confidence == HIGH:
        confidence = MEDIUM

    client_part = clean_part(f"{client['last_name']} {client['first_name']}") if client else "UNKNOWN CLIENT"
    new_name = " ".join((date_code(received) if received else "UNKNOWN DATE", client_part or "UNKNOWN CLIENT",
                         description or "UNKNOWN DOCUMENT"))

    return RenameResult(
        original_filename=doc["original_filename"],
        cause_number=cause,
        new_filename=new_name,
        confidence=confidence,
        plaintiffs=plaintiffs,
        defendants=defendants,
        court=court,
        client=_full_name(client) if client else "",
        description=description,
        reasons=reasons,
    )


def flag_shared_names(results: list[RenameResult]) -> None:
    """Keep the first file's name and mark later ones, so no file overwrites another."""
    seen: dict[str, list[RenameResult]] = {}
    for r in results:
        earlier = seen.setdefault(r.new_filename, [])
        if earlier:
            first = earlier[0]
            if r.cause_number and clean_part(r.cause_number) == clean_part(first.cause_number):
                reason = f"Looks like a second copy of {first.original_filename}; keep only one"
            else:
                reason = f"Same name as {first.original_filename}; add what makes this one different"
            r.reasons.append(reason)
            r.new_filename += f" DUPLICATE NAME {len(earlier) + 1}"
            if r.confidence == HIGH:
                r.confidence = MEDIUM
        earlier.append(r)


def rename_all(documents: list[dict], clients: list[dict]) -> list[RenameResult]:
    """Rename every document, LOW and MEDIUM first so they get reviewed."""
    results = [rename_document(d, clients) for d in documents]
    flag_shared_names(results)
    return sorted(results, key=lambda r: _CONFIDENCE_ORDER[r.confidence])


def to_markdown(results: list[RenameResult]) -> str:
    lines = [
        "| Original filename | Cause number | New filename | Confidence |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {r.original_filename} | {r.cause_number or '(missing)'} | {r.new_filename} | {r.confidence} |"
        for r in results
    ]
    notes = [r for r in results if r.reasons]
    if notes:
        lines += ["", "**Why some rows need review**", ""]
        lines += [f"- `{r.original_filename}` ({r.confidence}): " + "; ".join(r.reasons) for r in notes]
    return "\n".join(lines) + "\n"
