"""Score the e-filing renamer against an answer key.

    python evals/efiling/run_eval.py

Reads cases.csv (the answer key) and clients.csv, then writes results.md and results.svg.
This checks the naming rules in Python. It does not test how well an AI model reads a PDF.
"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from legal_workflows.efiling.renamer import HIGH, LOW, MEDIUM, rename_document

HERE = Path(__file__).parent
RATINGS = [HIGH, MEDIUM, LOW]
CRASHED = "CRASHED"


@dataclass
class Score:
    case: dict
    rating: str
    client: str
    filename: str

    @property
    def right(self) -> bool:
        """The right client, and the right filename when the key gives one.

        A blank expected_client means only a person can tell, so naming anyone is a wrong guess.
        """
        if self.rating == CRASHED or self.client != self.case["expected_client"]:
            return False
        return self.case["expected_filename"] in ("", self.filename)


def read_csv(name: str) -> list[dict]:
    with open(HERE / name, newline="", encoding="utf-8-sig") as f:  # -sig: Excel marks UTF-8 files this way
        return list(csv.DictReader(f))


def score(case: dict, clients: list[dict]) -> Score:
    document = {
        "original_filename": f"case_{case['id']}.pdf",
        "received": case["received"],
        "caption": {
            "plaintiffs": [p.strip() for p in case["plaintiffs"].split(";") if p.strip()],
            "cause_number": case["cause_number"],
            "court": case["court"],
            "description": case["description"],
            "legible": case["legible"] == "yes",
        },
    }
    try:
        result = rename_document(document, clients)
    except Exception as exc:  # A crash is a result to report, not a reason to stop the eval.
        return Score(case, CRASHED, "", f"{type(exc).__name__}")
    return Score(case, result.confidence, result.client, result.new_filename)


def run() -> list[Score]:
    clients = read_csv("clients.csv")
    return [score(case, clients) for case in read_csv("cases.csv")]


def shared_names(scores: list[Score]) -> list[str]:
    counts = Counter(s.filename for s in scores if s.rating != CRASHED and s.client)
    return [name for name, count in counts.items() if count > 1]


def report(scores: list[Score]) -> str:
    def of(rows):
        return f"{sum(s.right for s in rows)} of {len(rows)}"

    review = [s for s in scores if s.case["expected_confidence"] != HIGH]
    clear = [s for s in scores if s.case["expected_confidence"] == HIGH]
    flagged = sum(s.rating in (MEDIUM, LOW) for s in review)
    lines = [
        "# E-filing renamer: eval results", "",
        "Made by `python evals/efiling/run_eval.py`. Do not edit by hand.", "",
        f"**{of(scores)} cases right.** These are {len(scores)} made-up filings chosen to be difficult, so this",
        "is not how often the tool is right in daily use.", "",
        "![Right and wrong results for each confidence rating](results.svg)", "",
        "## Does the confidence rating mean what it says?", "",
        "| The tool said | Right |", "|---|---|",
        *(f"| {r} | {of([s for s in scores if s.rating == r])} |" for r in RATINGS), "",
        f"- Cases that needed a person: **{flagged} of {len(review)}** were flagged MEDIUM or LOW.",
        f"- Clear cases: **{sum(s.rating == HIGH for s in clear)} of {len(clear)}** were rated HIGH. "
        "The rest were sent to a person for no reason.",
        f"- Crashes: **{sum(s.rating == CRASHED for s in scores)}**. One crash stops the whole batch.",
        f"- Filenames given to more than one document: **{len(shared_names(scores))}**"
        + "".join(f" (`{name}`)" for name in shared_names(scores)) + ".", "",
        "## By type of case", "", "| Group | Right |", "|---|---|",
        *(f"| {g} | {of([s for s in scores if s.case['group'] == g])} |"
          for g in dict.fromkeys(s.case["group"] for s in scores)), "",
        "## Every wrong result", "",
        "| Case | What it tests | The tool said | It should be |", "|---|---|---|---|",
    ]
    for s in scores:
        if not s.right:
            want = s.case["expected_filename"] or (
                "no client named; ask a person" if not s.case["expected_client"] else "flagged for a person")
            lines.append(f"| {s.case['id']} | {s.case['tests']} | {s.rating}: `{s.filename}` "
                         f"| {s.case['expected_confidence']}: {want} |")
    return "\n".join(lines) + "\n"


def chart(scores: list[Score]) -> str:
    """One bar per rating, split into right and wrong. The width of a bar is the number of cases."""
    left, unit, bar, gap = 90, 17, 24, 50
    ink, muted, right_fill, wrong_fill = "#191919", "#666666", "#257de0", "#f47230"
    parts = []
    for i, rating in enumerate(RATINGS):
        rows = [s for s in scores if s.rating == rating]
        good = sum(s.right for s in rows)
        bad = len(rows) - good
        y = 92 + i * gap
        split = left + good * unit
        parts.append(f'<text x="{left - 12}" y="{y + 17}" text-anchor="end" font-weight="600" fill="{ink}">{rating}</text>')
        if good:
            parts.append(f'<rect x="{left}" y="{y}" width="{good * unit - 2}" height="{bar}" fill="{right_fill}"/>')
        if bad:
            parts.append(f'<rect x="{split}" y="{y}" width="{bad * unit}" height="{bar}" fill="{wrong_fill}"/>')
        parts.append(f'<text x="{left + len(rows) * unit + 10}" y="{y + 17}" fill="{ink}">{good} right, {bad} wrong</text>')
    crashed = sum(s.rating == CRASHED for s in scores)
    note = f"{len(scores)} made-up filings, chosen to be difficult." + (f" {crashed} crashed and got no rating." if crashed else "")
    return "\n".join([
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 270" width="640" height="270" role="img" '
        'aria-labelledby="t" font-family="system-ui, sans-serif" font-size="14">',
        '<title id="t">Right and wrong results for each confidence rating</title>',
        '<rect width="640" height="270" fill="#ffffff"/>',
        f'<text x="20" y="32" font-size="17" font-weight="600" fill="{ink}">Is the renamer right when it says it is sure?</text>',
        f'<rect x="20" y="50" width="12" height="12" fill="{right_fill}"/><text x="38" y="61" fill="{muted}">Right</text>',
        f'<rect x="92" y="50" width="12" height="12" fill="{wrong_fill}"/><text x="110" y="61" fill="{muted}">Wrong</text>',
        *parts,
        f'<text x="20" y="252" font-size="13" fill="{muted}">{note}</text>',
        "</svg>"]) + "\n"


def main() -> None:
    scores = run()
    (HERE / "results.md").write_text(report(scores), encoding="utf-8")
    (HERE / "results.svg").write_text(chart(scores), encoding="utf-8")
    print(report(scores))


if __name__ == "__main__":
    main()
