# E-filing renamer: eval results

Made by `python evals/efiling/run_eval.py`. Do not edit by hand.

**26 of 40 cases right.** These are 40 made-up filings chosen to be difficult, so this
is not how often the tool is right in daily use.

![Right and wrong results for each confidence rating](results.svg)

## Does the confidence rating mean what it says?

| The tool said | Right |
|---|---|
| HIGH | 14 of 18 |
| MEDIUM | 5 of 7 |
| LOW | 7 of 14 |

- Cases that needed a person: **15 of 16** were flagged MEDIUM or LOW.
- Clear cases: **18 of 24** were rated HIGH. The rest were sent to a person for no reason.
- Crashes: **1**. One crash stops the whole batch.
- Filenames given to more than one document: **1** (`20261007 JOHNSON DEREK MOTION`).

## By type of case

| Group | Right |
|---|---|
| Everyday | 11 of 11 |
| Accents | 0 of 6 |
| Other name shapes | 2 of 7 |
| Needs a person | 8 of 10 |
| Missing details | 3 of 4 |
| Same name twice | 2 of 2 |

## Every wrong result

| Case | What it tests | The tool said | It should be |
|---|---|---|---|
| 12 | Accents in caption and client list | HIGH: `20260415 MU OZ JOS ORIGINAL PETITION` | HIGH: 20260415 MUNOZ JOSE ORIGINAL PETITION |
| 13 | Court left the accents out | LOW: `20260416 UNKNOWN CLIENT NOTICE OF HEARING` | HIGH: 20260416 MUNOZ JOSE NOTICE OF HEARING |
| 14 | Accent in first name only | HIGH: `20260702 WALKER ZO MOTION TO COMPEL` | HIGH: 20260702 WALKER ZOE MOTION TO COMPEL |
| 15 | Court left the accent out | MEDIUM: `20260703 WALKER ZO ORDER ON MOTION TO COMPEL` | HIGH: 20260703 WALKER ZOE ORDER ON MOTION TO COMPEL |
| 16 | Accents plus a hyphenated last name | HIGH: `20261109 GARC A L PEZ ANA ORIGINAL PETITION` | HIGH: 20261109 GARCIA LOPEZ ANA ORIGINAL PETITION |
| 17 | Accent in the description | HIGH: `20261110 RIVERA MARIA AFFIDAVIT OF DR PE A` | HIGH: 20261110 RIVERA MARIA AFFIDAVIT OF DR PENA |
| 18 | Three-word last name | LOW: `20260504 UNKNOWN CLIENT ORIGINAL PETITION` | HIGH: 20260504 DE LA CRUZ JUAN ORIGINAL PETITION |
| 19 | Three-word last name in all caps | LOW: `20260506 UNKNOWN CLIENT NOTICE OF HEARING` | HIGH: 20260506 DE LA CRUZ JUAN NOTICE OF HEARING |
| 20 | Two-word last name | LOW: `20260803 UNKNOWN CLIENT JURY DEMAND` | HIGH: 20260803 VAN HORN ANDREA JURY DEMAND |
| 22 | Curly apostrophe in the caption | LOW: `20260318 UNKNOWN CLIENT NOTICE OF HEARING` | HIGH: 20260318 OBRIEN SHAUNA NOTICE OF HEARING |
| 24 | Jr. in caption; could be a relative | LOW: `20261022 UNKNOWN CLIENT MOTION FOR CONTINUANCE` | MEDIUM: 20261022 HALL ROBERT MOTION FOR CONTINUANCE |
| 27 | Two plaintiffs, both are clients | LOW: `20261016 PEREZ CARLOS ORIGINAL PETITION` | LOW: no client named; ask a person |
| 30 | Different person with a client's last name | MEDIUM: `20261023 RIVERA MARIA ORIGINAL PETITION` | LOW: no client named; ask a person |
| 38 | No received date | CRASHED: `TypeError` | MEDIUM: flagged for a person |
