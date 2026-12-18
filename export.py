"""
export.py
---------
Export a SplitResult as CSV or JSON. Money is written as a plain 2dp string so
nothing is lost to float formatting on the way out.
"""
from __future__ import annotations

import csv
import io
import json

from payroll_core import SplitResult


def split_to_csv(result: SplitResult) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Account", "Amount (USD)", "Why"])
    for line in result.lines:
        w.writerow([line.account, f"{line.amount:.2f}", line.why])
    w.writerow(["TOTAL", f"{result.total():.2f}",
                "Matches bank withdrawal" if result.balances()
                else "DOES NOT MATCH - review"])
    return buf.getvalue()


def split_to_json(result: SplitResult) -> str:
    payload = {
        "bank_description": result.bank_description,
        "bank_amount": f"{result.bank_amount:.2f}",
        "withdrawal_kind": result.kind,
        "balances": result.balances(),
        "total": f"{result.total():.2f}",
        "lines": [
            {"account": l.account, "amount": f"{l.amount:.2f}", "why": l.why}
            for l in result.lines
        ],
        "warnings": result.warnings,
    }
    return json.dumps(payload, indent=2)
