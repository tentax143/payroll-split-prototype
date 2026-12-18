"""
Proves the accounting engine on the Bizeract sample (Maple Street Bakery).

Run from the project root:   py -m tests.test_core
Every assertion checks EXACT Decimal equality - a cent of drift fails the test.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decimal import Decimal
from payroll_core import (
    PayrollRegister, EmployeeRow, EmployerTaxes, money,
    build_split, classify_bank_transaction,
)


def maple_street() -> PayrollRegister:
    reg = PayrollRegister(company="Maple Street Bakery LLC", pay_date="2026-12-18")
    reg.employees = [
        EmployeeRow("Priya Raman",    money(4000), money(400), money(248.00), money(58.00),  money(160), money(200), money(2934.00)),
        EmployeeRow("James Carter",   money(3200), money(280), money(198.40), money(46.40),  money(128), money(0),   money(2547.20)),
        EmployeeRow("Sofia Martinez", money(2500), money(190), money(155.00), money(36.25),  money(100), money(125), money(1893.75)),
    ]
    reg.employer_taxes = EmployerTaxes(
        social_security=money(601.40), medicare=money(140.65),
        futa=money(58.20), suta=money(261.90),
    )
    return reg


def check(label, got, want):
    ok = got == want
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}: got {got}, want {want}")
    assert ok, f"{label}: {got} != {want}"


def main():
    reg = maple_street()

    print("Register validation (should be clean):")
    problems = reg.validate()
    assert problems == [], f"unexpected validation problems: {problems}"
    print("  [PASS] gross - deductions == net for every employee")

    print("Column totals:")
    check("total gross", reg.total_gross(), money(9700.00))
    check("total net", reg.total_net(), money(7374.95))
    check("total 401k", reg.total_401k(), money(325.00))
    check("employee govt taxes", reg.total_employee_govt_taxes(), money(2000.05))
    check("tax remittance (emp+employer)", reg.total_tax_remittance(), money(3062.20))

    print("Bank transaction classification:")
    check("NET PAY -7374.95", classify_bank_transaction(reg, -7374.95, "PAYPRO NET PAY"), "net_pay")
    check("PAYPRO TAX -3062.20", classify_bank_transaction(reg, -3062.20, "PAYPRO TAX"), "tax")
    check("RETIRE401 -325.00", classify_bank_transaction(reg, -325.00, "RETIRE401 CONTRIBUTION"), "401k")

    print("Split 1 - NET PAY -7,374.95:")
    s1 = build_split(reg, -7374.95, "PAYPRO NET PAY")
    for l in s1.lines:
        print(f"    {l.account:<32} {l.amount:>10}")
    check("net-pay split sums to bank amount", s1.total(), money(7374.95))
    assert s1.balances() and not s1.warnings, s1.warnings

    print("Split 2 - TAX -3,062.20:")
    s2 = build_split(reg, -3062.20, "PAYPRO TAX")
    for l in s2.lines:
        print(f"    {l.account:<32} {l.amount:>10}")
    check("tax split sums to bank amount", s2.total(), money(3062.20))
    assert s2.balances() and not s2.warnings, s2.warnings

    print("Split 3 - 401(k) -325.00:")
    s3 = build_split(reg, -325.00, "RETIRE401 CONTRIBUTION")
    for l in s3.lines:
        print(f"    {l.account:<32} {l.amount:>10}")
    check("401k split sums to bank amount", s3.total(), money(325.00))
    assert s3.balances() and not s3.warnings, s3.warnings

    print("\nALL TESTS PASSED - every split reconciles to the cent.")


if __name__ == "__main__":
    main()
