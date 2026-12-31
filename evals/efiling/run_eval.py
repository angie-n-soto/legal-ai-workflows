"""Score the e-filing renamer against an answer key.

    python evals/efiling/run_eval.py

Reads the answer keys and clients.csv, then writes results.md and results.svg.
cases.csv is the main set. fresh_cases.csv was written before the first round of fixes and not used
to make them, so it shows whether a fix works on names it was not built for.
This checks the naming rules in Python. It does not test how well an AI model reads a PDF.
"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from legal_workflows.efiling.renamer import HIGH, LOW, MEDIUM, rename_all, rename_document

HERE = Path(__file__).parent
RATINGS = [HIGH, MEDIUM, LOW]
CRASHED = "CRASHED"


@dataclass
class Score:
    case: dict
    rating: str
    client: str
    filename: str
    reasons: list[str] = field(default_factory=list)

    @property
    def right(self) -> bool:
        """The right client, and the right filename when the key gives one.

        HIGH tells people they need not check, so HIGH on a case that needs a person is wrong.
        A blank expected_client means only a person can tell, so naming anyone is a wrong guess.
        """
        if self.rating == HIGH and self.case["expected_confidence"] != HIGH:
            return False
        if self.rating == CRASHED or self.client != self.case["expected_client"]:
            return False
        return self.case["expected_filename"] in ("", self.filename)

    @property
    def wrong_client(self) -> bool:
        return self.client not in ("", self.case["expected_client"])


def read_csv(name: str) -> list[dict]:
    with open(HERE / name, newline="", encoding="utf-8-sig") as f:  # -sig: Excel marks UTF-8 files this way
        return list(csv.DictReader(f))


def to_document(case: dict) -> dict:
    return {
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


def score(cases: list[dict], clients: list[dict]) -> list[Score]:
    """Rename every case as one batch. A case that crashes on its own is set aside first."""
    documents, crashes = [], {}
    for case in cases:
        document = to_document(case)
        try:
            rename_document(document, clients)
            documents.append(document)
        except Exception as exc:  # A crash is a result to report, not a reason to stop the eval.
            crashes[case["id"]] = Score(case, CRASHED, "", type(exc).__name__)
    results = {r.original_filename: r for r in rename_all(documents, clients)}
    scores = []
    for case in cases:
        r = results.get(f"case_{case['id']}.pdf")
        scores.append(Score(case, r.confidence, r.client, r.new_filename, r.reasons) if r else crashes[case["id"]])
    return scores


def run(name: str = "cases.csv") -> list[Score]:
    return score(read_csv(name), read_csv("clients.csv"))


def shared_names(scores: list[Score]) -> list[str]:
    counts = Counter(s.filename for s in scores if s.rating != CRASHED and s.client)
    return [name for name, count in counts.items() if count > 1]


def of(rows: list[Score]) -> str:
    return f"{sum(s.right for s in rows)} of {len(rows)}"


def wrong_results(scores: list[Score]) -> list[str]:
    if all(s.right for s in scores):
        return ["None."]
    lines = ["| Case | What it tests | The tool said | It should be |", "|---|---|---|---|"]
    for s in scores:
        if not s.right:
            want = s.case["expected_filename"] or (
                "no client named; ask a person" if not s.case["expected_client"] else "flagged for a person")
            if s.rating == HIGH and s.case["expected_confidence"] != HIGH and s.filename == want:
                want = "same name, but flagged for a person"
            lines.append(f"| {s.case['id']} | {s.case['tests']} | {s.rating}: `{s.filename}` "
                         f"| {s.case['expected_confidence']}: {want} |")
    return lines


def report(scores: list[Score], fresh: list[Score]) -> str:

    review = [s for s in scores if s.case["expected_confidence"] != HIGH]
    clear = [s for s in scores if s.case["expected_confidence"] == HIGH]
    flags = [s for s in scores if s.rating in (MEDIUM, LOW)]
    flagged = sum(s in flags for s in review)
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
        f"- Filed under the wrong client if nobody checks: **{sum(s.wrong_client for s in scores)}**.",
        f"- Flags that give a reason: **{sum(bool(s.reasons) for s in flags)} of {len(flags)}**. "
        "Read them below; this does not check that the reason is a good one.",
        f"- Crashes: **{sum(s.rating == CRASHED for s in scores)}**. One crash stops the whole batch.",
        f"- Filenames given to more than one document: **{len(shared_names(scores))}**"
        + "".join(f" (`{name}`)" for name in shared_names(scores)) + ".", "",
        "## By type of case", "", "| Group | Right |", "|---|---|",
        *(f"| {g} | {of([s for s in scores if s.case['group'] == g])} |"
          for g in dict.fromkeys(s.case["group"] for s in scores)), "",
        "## Every wrong result", "", *wrong_results(scores), "",
        "## Fresh cases", "",
        f"**{of(fresh)} right**, and HIGH was right {of([s for s in fresh if s.rating == HIGH])} times. These were "
        "written before the first round of", "fixes and not used to make them.", "", *wrong_results(fresh),
    ]
    lines += ["", "## Reasons the tool gave", "", "| Case | What it tests | Rating | Reason |", "|---|---|---|---|",
              *(f"| {s.case['id']} | {s.case['tests']} | {s.rating} | {'; '.join(s.reasons)} |" for s in flags)]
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
    scores, fresh = run(), run("fresh_cases.csv")
    (HERE / "results.md").write_text(report(scores, fresh), encoding="utf-8")
    (HERE / "results.svg").write_text(chart(scores), encoding="utf-8")
    print(report(scores, fresh))


if __name__ == "__main__":
    main()
