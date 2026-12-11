# loan-precheck: example officer reports

What a branch officer sees before submitting a loan file: what is pending, every policy check with its rule version and RBI paragraph, the deviations and who approves them, and options re-checked through the same checks. Demo Bank is fictional and every file is synthetic. Each report is rebuilt from its golden file in CI, so it shows what the code prints today.

**[Try it in your browser](https://anuragthakur73.github.io/loan-precheck/demo/)**: pick one of these files, change its figures and re-check it.

| Report | Product | Status | The file |
|---|---|---|---|
| [F01](F01.md) · [HTML](F01.html) | Home loan | Eligible | Salaried, everything in order |
| [F04](F04.md) · [HTML](F04.html) | Home loan | Eligible – Deviation Approval Required | Credit score 690: a deviation, with its approver |
| [F12](F12.md) · [HTML](F12.html) | Home loan | Not Eligible | Tenure 31 years fails (not deviable), with two deviations; the option: 30 years |
| [F13](F13.md) · [HTML](F13.html) | Home loan | Query – Pending Documents | Self-employed, valuation report missing |
| [F08](F08.md) · [HTML](F08.html) | Car loan | Not Eligible | Car loan of Rs 11.5 lakh against a limit of Rs 10.8 lakh; the option: Rs 10.8 lakh |
| [F17](F17.md) · [HTML](F17.html) | Home loan | Not Eligible | Officer's notes: the buyer will run a clinic from the flat (read by the model) |
| [F19](F19.md) · [HTML](F19.html) | Home loan | Query – Officer to Confirm | Officer's notes: part may be let to a shop, not decided - the officer confirms |
| [F36](F36.md) · [HTML](F36.html) | Home loan | Not Eligible | FOIR 70.1% with two existing loans: three options, each re-checked |
| [F39](F39.md) · [HTML](F39.html) | Loan against property | Not Eligible | Loan against property: LTV 72.7% against 65%; the option: a lower loan |

Code, tests and results: [github.com/anuragthakur73/loan-precheck](https://github.com/anuragthakur73/loan-precheck)
