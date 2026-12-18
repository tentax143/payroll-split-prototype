# Payroll Split Prototype

Reads a payroll document (CSV, Excel or PDF, from any provider), reads a bank
withdrawal, and produces the accounting **split** — the list of accounts and
amounts that the withdrawal breaks into — checked to the exact cent.

Built for the Bizeract internship assignment.

---

## How to run

```bash
# Python 3.10+
pip install -r requirements.txt
python app.py
# open http://127.0.0.1:5000
```

Then: upload a payroll file → review what was read → enter the employer taxes →
enter a bank withdrawal (amount + description) → see the split → download CSV/JSON.

Run the tests (they check every split reconciles to the cent):

```bash
python -m tests.test_core        # the brief's sample: all 3 splits exact
python -m tests.test_providers   # Gusto CSV, ADP XLSX, QuickBooks PDF
```

---

## Understanding — the payroll process in plain words

On payday a business doesn't just "pay salaries". The gross pay an employee earns
is split three ways before it leaves the company:

- **Net pay** — what actually lands in the employee's bank account.
- **Employee deductions** — money the company *holds back* from the employee
  (federal/state income tax, Social Security, Medicare, 401(k)). The company owes
  this to the government or the retirement plan *later*, so each one becomes a
  **liability** ("…Payable").
- **Employer taxes** — extra taxes the company pays *on top of* wages (its own
  share of Social Security and Medicare, plus FUTA/SUTA unemployment taxes).

The payroll provider then pulls the money from the company's bank in **separate
withdrawals** — usually one for net pay, one for all the taxes, and sometimes one
for the 401(k). Accounting has to break each withdrawal back into the right
accounts, and **each split must add up exactly to the bank amount**. That's the
golden rule: if it doesn't balance, something was read or mapped wrong.

Why the three splits look the way they do (using the brief's sample):

- **Net pay (7,374.95)** books the whole wage cost and sets up the liabilities:
  `Wages Expense = total gross (9,700)`, minus each employee withholding as a
  negative payable. The cash that leaves = gross − withholdings = net.
- **Tax (3,062.20)** *pays off* those employee tax liabilities **and** the
  employer's own taxes. So it = employee government taxes (fed + employee SS +
  employee Medicare + state = 2,000.05) + employer taxes (601.40 + 140.65 + 58.20
  + 261.90 = 1,062.15). SS and Medicare go to the same IRS liability, so the
  employee and employer halves are combined on one line each.
- **401(k) (325.00)** simply clears the `401(k) Payable` set up on payday.

---

## Approach

1. **Normalize, then reason.** Parsers turn any provider's file into one
   `PayrollRegister` (employees + employer taxes). All the accounting logic works
   on that normalized shape, so it behaves identically for Gusto, ADP, QuickBooks
   or a format it has never seen. Nothing is hard-coded to the sample numbers.
2. **Classify by amount, not wording.** The tool decides whether a withdrawal is
   net pay / tax / 401(k) by matching its amount to the register totals (the
   description is only a tie-breaker). This is exactly the golden rule used as a
   detector, so it doesn't depend on a provider using a particular phrase.
3. **Build the split from accounting rules**, then verify it sums to the bank
   amount before showing it.

## Accuracy — how the numbers are kept exactly right

Accuracy was the first design goal, because in accounting a split that's off by a
cent is simply wrong.

- **Decimal everywhere.** Every amount is a `Decimal`, parsed via `str()`, so the
  classic `0.1 + 0.2 = 0.30000000000000004` float error can never creep in.
- **Cross-check on read.** For every employee the tool checks
  `gross − deductions == net`. A mis-read or mis-mapped column breaks this and the
  row is shown in **red** — it is flagged, never silently "fixed".
- **Balance check on every split.** If the lines don't sum to the exact bank
  amount, the split is marked as not reconciling with a plain-language warning,
  instead of being presented as correct.
- **Flag, don't guess.** When a column can't be mapped or a number can't be read,
  it's reported in the mapping notes rather than filled with a guess.

## Decisions (and the trade-offs)

- **Rules over AI for the maths.** AI models are allowed and are great at reading
  messy documents, but they can hallucinate a digit — unacceptable when a cent
  matters. So the split logic and all reconciliation are deterministic Python.
  AI is kept as an *optional parsing aid* for messy PDFs, and anything it returns
  is pushed through the same Decimal + balance checks, so correctness never rests
  on the model being right.
- **pdfplumber for PDF tables** (deterministic table extraction) before any model.
- **A normalized schema + synonym mapper** instead of per-provider templates, so a
  new provider usually "just works" and, when it doesn't, fails loudly.

## Blockers & how I worked through them

- **Working out the tax split.** The brief only gives the net-pay split. I
  reverse-engineered the 3,062.20 tax withdrawal by testing the hypothesis
  "employee government taxes + all employer taxes" — it reconciled to the cent,
  which confirmed the model. (See `tests/test_core.py`.)
- **Provider column variety.** `Fed W/H`, `SS EE`, `Soc Sec`, `State W/H`, `401K`
  all mean standard fields. I used a synonym table + a fuzzy fallback, and made
  unmapped columns visible rather than guessed.
- **Employer taxes live elsewhere.** They're usually in a separate section, so the
  UI asks the user to supply/confirm them for the tax withdrawal.

## Next steps (with another week)

- Parse the employer-tax and bank-transaction tables straight from the document.
- Add the OCR / vision path for scanned or photographed payroll reports.
- Per-field confidence scores that highlight values a human should check.
- Export in a QuickBooks Online / Xero import format, or post to a QBO sandbox.
- Let the user correct an extracted number or re-map an account in the UI.

---

## The three sample splits (from the brief) — all reconcile exactly

**PAYPRO NET PAY  −7,374.95  → net pay**

| Account | Amount |
|---|--:|
| Wages Expense | 9,700.00 |
| Federal Income Tax Payable | −870.00 |
| Social Security Payable | −601.40 |
| Medicare Payable | −140.65 |
| State Income Tax Payable | −388.00 |
| 401(k) Payable | −325.00 |
| **Total** | **7,374.95** |

**PAYPRO TAX  −3,062.20  → taxes**

| Account | Amount |
|---|--:|
| Federal Income Tax Payable | 870.00 |
| Social Security Payable | 1,202.80 |
| Medicare Payable | 281.30 |
| State Income Tax Payable | 388.00 |
| Federal Unemployment (FUTA) Payable | 58.20 |
| State Unemployment (SUTA) Payable | 261.90 |
| **Total** | **3,062.20** |

**RETIRE401 CONTRIBUTION  −325.00  → 401(k)**

| Account | Amount |
|---|--:|
| 401(k) Payable | 325.00 |
| **Total** | **325.00** |

---

## Project layout

```
payroll_core.py     Decimal money, register model, validation, classify + split, balance check
parsers.py          CSV / XLSX / PDF -> normalized register, with a cross-provider column mapper
export.py           CSV / JSON export of a split
app.py              Flask app (upload -> extract -> split -> export)
templates/index.html  simple, non-technical-friendly UI
samples/            maple_street (brief) + Gusto/ADP/QuickBooks recreations + NOTES.md
tests/              test_core.py (splits exact), test_providers.py (3 providers x 3 formats)
```
