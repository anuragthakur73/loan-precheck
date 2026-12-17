# Salary-slip readers compared

Written by `python -m eval.slips --write` from the recordings; do not edit. Synthetic slips only: these figures say nothing about real ones.

## Held-out slips: 18, three layouts drawn after the rules and the prompt were frozen

| | Model reader | OCR reader |
|---|---|---|
| Engine and version | not run yet | tesseract 5.3.4, ocr-v1 |
| Runs | not run yet | 1 |
| **Values right** | not run yet | **38/90 = 42.2%** |
| Wrong or made up | not run yet | 0 |
| Left blank | not run yet | 52 |
| Right: employer | not run yet | 6/18 |
| Right: pay month | not run yet | 6/18 |
| Right: net pay | not run yet | 14/18 |
| Right: gross pay | not run yet | 9/18 |
| Right: date of joining | not run yet | 3/18 |
| Right: clean images | not run yet | 53.3% |
| Right: fax images | not run yet | 36.7% |
| Right: shade images | not run yet | 20.0% |
| **If the officer accepted everything: sets with a wrong figure in the file** | not run yet | **0 of 6** |
| Sets he would have to type something in | not run yet | 6 |
| Cost a slip (USD) | not run yet | 0 |
| Median time a slip | not run yet | 0.2 s |
| Does the image leave the machine? | not run yet | no |

**Why OCR leaves blanks (one run):** of 52 blanks, Tesseract had read the value in 39, and the rules did not know its label or did not trust it. In the other 13 it could not read the value.

## Main slips: 30, the ones the OCR rules were written on

| | Model reader | OCR reader |
|---|---|---|
| Engine and version | claude-haiku-5-5, slip-v1 | tesseract 5.3.4, ocr-v1 |
| Runs | 3 | 1 |
| **Values right** | **450/450 = 100.0%** | **143/150 = 95.3%** |
| Wrong or made up | 0 | 0 |
| Left blank | 0 | 7 |
| Right: employer | 90/90 | 30/30 |
| Right: pay month | 90/90 | 30/30 |
| Right: net pay | 90/90 | 30/30 |
| Right: gross pay | 90/90 | 29/30 |
| Right: date of joining | 90/90 | 24/30 |
| Right: clean images | 100.0% | 96.7% |
| Right: dim images | 100.0% | 100.0% |
| Right: scan images | 100.0% | 91.1% |
| **If the officer accepted everything: sets with a wrong figure in the file** | **0 of 30** | **0 of 10** |
| Sets he would have to type something in | 0 | 2 |
| Cost a slip (USD) | 0.00025 | 0 |
| Median time a slip | 1.1 s | 0.3 s |
| Does the image leave the machine? | yes, name and PAN included | no |

**Why OCR leaves blanks (one run):** of 7 blanks, Tesseract had read the value in 7, and the rules did not know its label or did not trust it. In the other 0 it could not read the value.

**Both together (first runs):** they agree on 143 of 150 values; 0 of those are wrong. On the other 7 they differ or are blank.
