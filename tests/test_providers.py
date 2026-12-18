"""
Proves the parser generalizes across providers and file formats.
Each sample uses DIFFERENT column labels and DIFFERENT numbers, so passing this
shows nothing is hard-coded to one layout.

Run from project root:   py -m tests.test_providers
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from decimal import Decimal
from parsers import parse_file
from payroll_core import build_split, money

SAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")

CASES = [
    ("gusto_northwind_coffee.csv", "Gusto / CSV",   money("6948.20")),
    ("adp_cedar_logistics.xlsx",   "ADP / XLSX",    money("6868.25")),
    ("qb_harbor_dental.pdf",       "QuickBooks / PDF", money("5550.55")),
]


def main():
    for fname, label, expected_net in CASES:
        reg, notes = parse_file(os.path.join(SAMPLES, fname))
        problems = reg.validate()
        assert problems == [], f"{label}: validation problems {problems}"
        assert reg.total_net() == expected_net, \
            f"{label}: net {reg.total_net()} != expected {expected_net}"
        split = build_split(reg, -reg.total_net(), "NET PAY")
        assert split.balances(), f"{label}: net-pay split does not balance"
        print(f"  [PASS] {label}: {len(reg.employees)} employees, net {reg.total_net()}, "
              f"validation clean, net-pay split reconciles.")
    print("\nALL PROVIDER TESTS PASSED - parser handled 3 providers x 3 formats.")


if __name__ == "__main__":
    main()
