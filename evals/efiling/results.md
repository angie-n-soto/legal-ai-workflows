# E-filing renamer: eval results

Made by `python evals/efiling/run_eval.py`. Do not edit by hand.

**42 of 42 cases right.** These are 42 made-up filings chosen to be difficult, so this
is not how often the tool is right in daily use.

![Right and wrong results for each confidence rating](results.svg)

## Does the confidence rating mean what it says?

| The tool said | Right |
|---|---|
| HIGH | 24 of 24 |
| MEDIUM | 9 of 9 |
| LOW | 9 of 9 |

- Cases that needed a person: **18 of 18** were flagged MEDIUM or LOW.
- Clear cases: **24 of 24** were rated HIGH. The rest were sent to a person for no reason.
- Filed under the wrong client if nobody checks: **0**.
- Flags that give a reason: **18 of 18**. Read them below; this does not check that the reason is a good one.
- Crashes: **0**. One crash stops the whole batch.
- Filenames given to more than one document: **0**.

## By type of case

| Group | Right |
|---|---|
| Everyday | 11 of 11 |
| Accents | 6 of 6 |
| Other name shapes | 8 of 8 |
| Needs a person | 10 of 10 |
| Missing details | 4 of 4 |
| Duplicates and versions | 3 of 3 |

## Every wrong result

None.

## Fresh cases

**18 of 18 right**, and HIGH was right 7 of 7 times. These were written before the first round of
fixes and not used to make them.

None.

## Reasons the tool gave

| Case | What it tests | Rating | Reason |
|---|---|---|---|
| 23 | Middle initial not in the client list | MEDIUM | Caption name 'Maria L. Rivera' only partly matches client Maria Rivera |
| 24 | Jr. in caption; could be a relative | MEDIUM | Caption name 'Robert Hall Jr.' only partly matches client Robert Hall |
| 25 | Two plaintiffs, client listed first | LOW | Multiple plaintiffs (2); confirm which one is our client |
| 26 | Two plaintiffs, client listed second | LOW | Multiple plaintiffs (2); confirm which one is our client |
| 27 | Two plaintiffs, both are clients | LOW | Multiple plaintiffs (2); confirm which one is our client; More than one plaintiff matches a firm client: Carlos Perez, Luis Perez |
| 28 | Last name only, two clients share it | LOW | Caption name 'Perez' could be more than one client: Carlos Perez, Luis Perez |
| 29 | Not a client | LOW | 'Pat Stranger' is not in the client list |
| 30 | Different person with a client's last name | LOW | 'Sofia Rivera' is not in the client list (same last name as Maria Rivera) |
| 31 | Misspelled last name | LOW | 'Maria Rivrea' is not in the client list |
| 32 | Nothing readable | LOW | Caption is unclear or no plaintiff could be read; Missing from caption: cause number, court, description |
| 33 | Unclear caption, name still readable | LOW | Caption is unclear or no plaintiff could be read |
| 34 | First initial only | MEDIUM | Caption name 'M. Rivera' only partly matches client Maria Rivera |
| 35 | No court | MEDIUM | Missing from caption: court |
| 36 | No cause number | MEDIUM | Missing from caption: cause number |
| 37 | No description | MEDIUM | Missing from caption: description |
| 38 | No received date | MEDIUM | Missing received date |
| 40 | Same filing received again; keep one copy | MEDIUM | Looks like a second copy of case_39.pdf; keep only one |
| 42 | Two clients, one is Jr.; caption leaves it out | MEDIUM | The client list also has Thomas Reed Jr.; confirm which one 'Thomas Reed' is |
