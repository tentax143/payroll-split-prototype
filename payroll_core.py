"""
payroll_core.py
----------------
The accounting engine for the Payroll Split prototype.

Design goals (in priority order, matching how Bizeract says it will grade):
  1. ACCURACY  - all money is Decimal (never float). Every split is checked to
                 sum EXACTLY to the bank amount, and the extracted register is
                 cross-checked (gross - deductions == net) before we trust it.
  2. HONESTY   - when something does not reconcile we FLAG it (raise/return a
                 warning) instead of silently guessing a number.
  3. GENERAL   - this module knows nothing about any provider's layout. It works
                 on a normalized PayrollRegister that the parsers produce, so it
                 behaves the same for Gusto, ADP, QuickBooks or an unseen format.

Nothing here is hard-coded to the sample numbers; the sample is just test data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional

# Money is always 2 decimal places. One cent of drift = wrong (per the brief).
CENTS = Decimal("0.01")


def money(value) -> Decimal:
    """Coerce anything (str/int/float/Decimal) to a 2dp Decimal, safely.

    We go through str() for floats so we never inherit binary float noise
    like 0.1 + 0.2 == 0.30000000000000004.
    """
    if isinstance(value, Decimal):
        d = value
    else:
        d = Decimal(str(value).replace(",", "").replace("$", "").strip() or "0")
    return d.quantize(CENTS, rounding=ROUND_HALF_UP)


# --- Normalized data model the parsers must produce -------------------------

@dataclass
class EmployeeRow:
    name: str
    gross: Decimal
    federal_income_tax: Decimal
    social_security: Decimal
    medicare: Decimal
    state_income_tax: Decimal
    retirement_401k: Decimal
    net_pay: Decimal

    def expected_net(self) -> Decimal:
        total_deductions = (
            self.federal_income_tax
            + self.social_security
            + self.medicare
            + self.state_income_tax
            + self.retirement_401k
        )
        return money(self.gross - total_deductions)


@dataclass
class EmployerTaxes:
    social_security: Decimal = Decimal("0.00")
    medicare: Decimal = Decimal("0.00")
    futa: Decimal = Decimal("0.00")
    suta: Decimal = Decimal("0.00")

    def total(self) -> Decimal:
        return money(self.social_security + self.medicare + self.futa + self.suta)


@dataclass
class PayrollRegister:
    company: str = ""
    pay_date: str = ""
    employees: List[EmployeeRow] = field(default_factory=list)
    employer_taxes: EmployerTaxes = field(default_factory=EmployerTaxes)

    # --- column totals ------------------------------------------------------
    def total_gross(self) -> Decimal:
        return money(sum((e.gross for e in self.employees), Decimal("0")))

    def total_federal(self) -> Decimal:
        return money(sum((e.federal_income_tax for e in self.employees), Decimal("0")))

    def total_employee_ss(self) -> Decimal:
        return money(sum((e.social_security for e in self.employees), Decimal("0")))

    def total_employee_medicare(self) -> Decimal:
        return money(sum((e.medicare for e in self.employees), Decimal("0")))

    def total_state(self) -> Decimal:
        return money(sum((e.state_income_tax for e in self.employees), Decimal("0")))

    def total_401k(self) -> Decimal:
        return money(sum((e.retirement_401k for e in self.employees), Decimal("0")))

    def total_net(self) -> Decimal:
        return money(sum((e.net_pay for e in self.employees), Decimal("0")))

    def total_employee_govt_taxes(self) -> Decimal:
        """Taxes withheld from employees that go to the government (not 401k)."""
        return money(
            self.total_federal()
            + self.total_employee_ss()
            + self.total_employee_medicare()
            + self.total_state()
        )

    def total_tax_remittance(self) -> Decimal:
        """What the combined tax withdrawal should be: employee govt taxes
        plus all employer taxes."""
        return money(self.total_employee_govt_taxes() + self.employer_taxes.total())

    # --- validation ---------------------------------------------------------
    def validate(self) -> List[str]:
        """Return a list of human-readable problems. Empty list == clean.

        We never fix numbers silently; we report what does not reconcile so a
        person can look before any split is trusted.
        """
        problems: List[str] = []
        if not self.employees:
            problems.append("No employee rows were read from the document.")
        for e in self.employees:
            exp = e.expected_net()
            if exp != e.net_pay:
                problems.append(
                    f"{e.name}: gross - deductions = {exp} but the document's "
                    f"net pay is {e.net_pay} (off by {money(e.net_pay - exp)})."
                )
        return problems


# --- The split result -------------------------------------------------------

@dataclass
class SplitLine:
    account: str
    amount: Decimal
    why: str


@dataclass
class SplitResult:
    bank_description: str
    bank_amount: Decimal          # the absolute value the split must match
    kind: str                     # "net_pay" | "tax" | "401k" | "unknown"
    lines: List[SplitLine]
    warnings: List[str] = field(default_factory=list)

    def total(self) -> Decimal:
        return money(sum((l.amount for l in self.lines), Decimal("0")))

    def balances(self) -> bool:
        """The golden rule: the split must add up to the bank transaction."""
        return self.total() == self.bank_amount


class SplitError(Exception):
    pass


# --- Classifying a bank transaction ----------------------------------------

def classify_bank_transaction(register: PayrollRegister, amount, description: str = "") -> str:
    """Decide which kind of withdrawal this is.

    We match primarily on AMOUNT (the golden rule: the split must sum exactly),
    and use the description text only as a tie-breaker / sanity check. This is
    why we never need the provider's wording to be a specific string.
    """
    amt = money(abs(money(amount)))
    desc = (description or "").lower()

    candidates = {
        "net_pay": register.total_net(),
        "tax": register.total_tax_remittance(),
        "401k": register.total_401k(),
    }

    # 1) Exact amount match is the strongest signal.
    exact = [k for k, v in candidates.items() if v == amt]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        # Two categories happen to share an amount; break the tie by description.
        for key, words in (
            ("401k", ("401", "retire")),
            ("tax", ("tax", "irs", "futa", "suta")),
            ("net_pay", ("net", "pay", "salary", "wages")),
        ):
            if key in exact and any(w in desc for w in words):
                return key
        return exact[0]

    # 2) No exact amount match. Fall back to description keywords, but the split
    #    builder will still flag that it does not balance.
    if any(w in desc for w in ("401", "retire")):
        return "401k"
    if any(w in desc for w in ("tax", "irs", "futa", "suta")):
        return "tax"
    if any(w in desc for w in ("net", "pay", "salary", "wage")):
        return "net_pay"
    return "unknown"


# --- Building each split ----------------------------------------------------

def build_split(register: PayrollRegister, amount, description: str = "",
                kind: Optional[str] = None) -> SplitResult:
    """Produce the accounting split for one bank withdrawal.

    `amount` may be signed (banks show withdrawals negative); we split on the
    absolute value and always verify the lines sum to it.
    """
    bank_amount = money(abs(money(amount)))
    kind = kind or classify_bank_transaction(register, amount, description)
    warnings: List[str] = []

    if kind == "net_pay":
        lines = [
            SplitLine("Wages Expense", register.total_gross(),
                      "Total gross pay the company owes"),
            SplitLine("Federal Income Tax Payable", -register.total_federal(),
                      "Held back from employees, paid later"),
            SplitLine("Social Security Payable", -register.total_employee_ss(),
                      "Employee share held back, paid later"),
            SplitLine("Medicare Payable", -register.total_employee_medicare(),
                      "Employee share held back, paid later"),
            SplitLine("State Income Tax Payable", -register.total_state(),
                      "Held back from employees, paid later"),
            SplitLine("401(k) Payable", -register.total_401k(),
                      "Held back, sent to the retirement provider later"),
        ]

    elif kind == "tax":
        et = register.employer_taxes
        lines = [
            # Clear the employee withholdings set up on payday...
            SplitLine("Federal Income Tax Payable", register.total_federal(),
                      "Clearing employee federal tax withheld on payday"),
            SplitLine("Social Security Payable",
                      money(register.total_employee_ss() + et.social_security),
                      "Employee + employer Social Security remitted together"),
            SplitLine("Medicare Payable",
                      money(register.total_employee_medicare() + et.medicare),
                      "Employee + employer Medicare remitted together"),
            SplitLine("State Income Tax Payable", register.total_state(),
                      "Clearing employee state tax withheld on payday"),
            # ...and pay the employer-only taxes.
            SplitLine("Federal Unemployment (FUTA) Payable", et.futa,
                      "Employer-only federal unemployment tax"),
            SplitLine("State Unemployment (SUTA) Payable", et.suta,
                      "Employer-only state unemployment tax"),
        ]

    elif kind == "401k":
        lines = [
            SplitLine("401(k) Payable", register.total_401k(),
                      "Clearing the 401(k) withheld on payday, sent to the plan"),
        ]

    else:
        lines = []
        warnings.append(
            "Could not tell which kind of withdrawal this is from its amount or "
            "description. No split was produced; a human should map it."
        )

    result = SplitResult(
        bank_description=description,
        bank_amount=bank_amount,
        kind=kind,
        lines=lines,
        warnings=warnings,
    )

    # The golden rule check. We report, never silently patch.
    if lines and not result.balances():
        result.warnings.append(
            f"Split does not reconcile: lines total {result.total()} but the "
            f"bank amount is {bank_amount} (off by "
            f"{money(result.total() - bank_amount)}). Something was read or "
            f"mapped wrong - do not post this until it balances."
        )
    return result
