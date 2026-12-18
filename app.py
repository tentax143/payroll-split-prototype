"""
app.py - Flask UI for the Payroll Split prototype.

Flow for a non-technical user:
  1. Upload a payroll document (CSV / XLSX / PDF).
  2. We show exactly what was extracted, with validation warnings in plain words.
  3. Enter the employer taxes (they usually live in a separate table) if needed.
  4. Enter/choose a bank withdrawal (amount + description).
  5. See the split - colour-coded on whether it balances to the cent.
  6. Download the result as CSV or JSON.

Run:   py app.py     then open http://127.0.0.1:5000
"""
from __future__ import annotations

import os
import tempfile
import traceback
from decimal import Decimal

from flask import Flask, request, render_template, jsonify, Response

from payroll_core import PayrollRegister, EmployerTaxes, build_split, money
from parsers import parse_file
from export import split_to_csv, split_to_json

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB upload cap


def _register_to_dict(reg: PayrollRegister):
    return {
        "company": reg.company,
        "pay_date": reg.pay_date,
        "employees": [
            {
                "name": e.name,
                "gross": f"{e.gross:.2f}",
                "federal_income_tax": f"{e.federal_income_tax:.2f}",
                "social_security": f"{e.social_security:.2f}",
                "medicare": f"{e.medicare:.2f}",
                "state_income_tax": f"{e.state_income_tax:.2f}",
                "retirement_401k": f"{e.retirement_401k:.2f}",
                "net_pay": f"{e.net_pay:.2f}",
                "expected_net": f"{e.expected_net():.2f}",
                "net_ok": e.expected_net() == e.net_pay,
            }
            for e in reg.employees
        ],
        "totals": {
            "gross": f"{reg.total_gross():.2f}",
            "net": f"{reg.total_net():.2f}",
            "federal": f"{reg.total_federal():.2f}",
            "employee_ss": f"{reg.total_employee_ss():.2f}",
            "employee_medicare": f"{reg.total_employee_medicare():.2f}",
            "state": f"{reg.total_state():.2f}",
            "retirement_401k": f"{reg.total_401k():.2f}",
            "employee_govt_taxes": f"{reg.total_employee_govt_taxes():.2f}",
        },
        "validation": reg.validate(),
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/extract", methods=["POST"])
def extract():
    """Parse an uploaded payroll document into a register (no split yet)."""
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "Please choose a payroll file to upload."}), 400
    suffix = os.path.splitext(f.filename)[1].lower()
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    try:
        f.save(tmp.name)
        tmp.close()
        reg, notes = parse_file(tmp.name)
        out = _register_to_dict(reg)
        out["mapping_notes"] = notes
        out["filename"] = f.filename
        return jsonify(out)
    except Exception as e:
        return jsonify({"error": str(e), "detail": traceback.format_exc()}), 400
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


def _register_from_payload(data) -> PayrollRegister:
    from payroll_core import EmployeeRow
    reg = PayrollRegister(company=data.get("company", ""), pay_date=data.get("pay_date", ""))
    for e in data.get("employees", []):
        reg.employees.append(EmployeeRow(
            name=e.get("name", ""),
            gross=money(e.get("gross", 0)),
            federal_income_tax=money(e.get("federal_income_tax", 0)),
            social_security=money(e.get("social_security", 0)),
            medicare=money(e.get("medicare", 0)),
            state_income_tax=money(e.get("state_income_tax", 0)),
            retirement_401k=money(e.get("retirement_401k", 0)),
            net_pay=money(e.get("net_pay", 0)),
        ))
    et = data.get("employer_taxes", {})
    reg.employer_taxes = EmployerTaxes(
        social_security=money(et.get("social_security", 0)),
        medicare=money(et.get("medicare", 0)),
        futa=money(et.get("futa", 0)),
        suta=money(et.get("suta", 0)),
    )
    return reg


@app.route("/split", methods=["POST"])
def split():
    """Build the split for one bank transaction from a (possibly edited) register."""
    data = request.get_json(force=True)
    try:
        reg = _register_from_payload(data)
        amount = data.get("bank_amount")
        desc = data.get("bank_description", "")
        result = build_split(reg, amount, desc)
        return jsonify({
            "kind": result.kind,
            "bank_amount": f"{result.bank_amount:.2f}",
            "total": f"{result.total():.2f}",
            "balances": result.balances(),
            "lines": [
                {"account": l.account, "amount": f"{l.amount:.2f}", "why": l.why}
                for l in result.lines
            ],
            "warnings": result.warnings,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/export/<fmt>", methods=["POST"])
def export(fmt):
    data = request.get_json(force=True)
    reg = _register_from_payload(data)
    result = build_split(reg, data.get("bank_amount"), data.get("bank_description", ""))
    if fmt == "csv":
        return Response(split_to_csv(result), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=split.csv"})
    if fmt == "json":
        return Response(split_to_json(result), mimetype="application/json",
                        headers={"Content-Disposition": "attachment; filename=split.json"})
    return jsonify({"error": "format must be csv or json"}), 400


if __name__ == "__main__":
    app.run(debug=True, port=5000)
