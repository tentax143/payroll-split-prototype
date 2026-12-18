# Test documents - provenance & accuracy

All sample registers below were **recreated by hand** to look like each provider's
payroll register / journal, in that provider's typical column style and file format.
They are fictional companies with fictional people. I recreated them (rather than
using a real client's data) because real payroll reports contain personal data, and
the brief explicitly allows recreating realistic ones based on what the providers'
reports look like.

Each file deliberately uses **different column labels and different numbers** so the
parser is tested on layout variety, not one hard-coded format. The hidden-document
test Bizeract runs is the real generality check; these just prove the approach.

| File | Provider style | Format | Layout quirks tested | Accuracy on this doc |
|------|----------------|--------|----------------------|----------------------|
| `maple_street_register.csv` | (the brief's sample) | CSV | clean, canonical headers | exact - all 3 splits reconcile to the cent (see `tests/test_core.py`) |
| `gusto_northwind_coffee.csv` | Gusto | CSV | title row above headers; `(EE)` suffixes; `401(k) Deduction`; a `Total` row to ignore | exact - every row's gross-deductions==net; net-pay split reconciles |
| `adp_cedar_logistics.xlsx` | ADP | Excel | abbreviated headers (`Fed W/H`, `SS EE`, `Med EE`, `State W/H`, `401K`, `Net`); title row | exact - validation clean; net-pay split reconciles |
| `qb_harbor_dental.pdf` | QuickBooks Online | PDF | bordered table extracted with pdfplumber; `Soc Sec`, `Federal W/H`, `Retirement` headers; comma thousands | exact - table read correctly; validation clean; net-pay split reconciles |

How accuracy is guaranteed regardless of provider:
- Every amount is parsed as a `Decimal` (never a float), so no 1-cent rounding drift.
- The register is cross-checked per employee (`gross - deductions == net`). A mis-read
  column makes a row fail this check and show up red, instead of being trusted.
- Every split is verified to sum to the exact bank amount; if it doesn't, it is flagged,
  not posted.

Where it can still make mistakes (honest limitations):
- A PDF whose numbers are images (scanned/photographed) won't extract via pdfplumber -
  that's the "handle scanned docs" bonus, not yet built (would need OCR / a vision model).
- Very unusual column names outside the synonym list may not map; those columns show as
  missing in the mapping notes rather than being guessed.
- Employer taxes usually live in a separate section; the prototype asks the user to
  supply/confirm them for the combined tax withdrawal.
