"""
parsers.py
----------
Turn a real-world payroll document (CSV / XLSX / PDF) into the normalized
PayrollRegister that payroll_core understands.

Why it's built this way
-----------------------
Every provider (Gusto, ADP, Paychex, QuickBooks, Rippling, ...) labels its
columns differently ("Fed Tax", "Federal W/H", "FITW", "Federal Income Tax").
Instead of hard-coding one layout, we:

  1. Read the document into rows of {header -> value}.
  2. Map each header to a canonical field using a synonym table + fuzzy match.
  3. Build EmployeeRow objects, coercing money with Decimal (never float).
  4. Hand off to payroll_core, which VALIDATES (gross - deductions == net) and
     flags anything that does not reconcile - so a mis-read column is caught,
     not trusted.

The optional LLM path (llm_extract) is a *fallback* for messy PDFs where table
extraction fails. It is never the primary source of truth: whatever it returns
is pushed through the exact same Decimal + validation pipeline, so the accuracy
guarantee does not depend on the model being right - the arithmetic check is.
"""

from __future__ import annotations

import csv
import io
import os
import re
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional, Tuple

from payroll_core import (
    PayrollRegister, EmployeeRow, EmployerTaxes, money,
)

# --- canonical field  ->  header synonyms (all lowercased, non-alnum stripped)
SYNONYMS: Dict[str, List[str]] = {
    "name": ["employee", "employeename", "name", "worker", "staff"],
    "gross": ["grosspay", "gross", "grossearnings", "grosswages", "totalearnings", "earnings"],
    "federal_income_tax": ["federalincometax", "fedtax", "fitw", "federalwh", "fedwithholding",
                           "federalwithholding", "fedincometax", "fit", "fedwh", "fedwt"],
    "social_security": ["socialsecurity", "ss", "ssemployee", "oasdi", "ficass",
                        "socialsecurityemployee", "ssee", "socsec", "socsecee", "ssemp"],
    "medicare": ["medicare", "medicareemployee", "ficamed", "medee", "medemp"],
    "state_income_tax": ["stateincometax", "statetax", "sitw", "statewh", "statewithholding",
                        "sit", "stateincomewithholding", "stwh", "stwt"],
    "retirement_401k": ["401k", "401kemployee", "retirement", "retirement401k", "fourohonek",
                       "401kdeduction", "retirementcontribution", "roth401k", "401kee"],
    "net_pay": ["netpay", "net", "takehome", "netamount", "netcheck", "netwages"],
}

EMPLOYER_SYNONYMS: Dict[str, List[str]] = {
    "social_security": ["employersocialsecurity", "ersocialsecurity", "employerss", "ss",
                       "socialsecurity", "oasdiemployer"],
    "medicare": ["employermedicare", "ermedicare", "medicare", "medicareemployer"],
    "futa": ["federalunemployment", "futa", "futatax", "federalunemploymenttax"],
    "suta": ["stateunemployment", "suta", "sutatax", "stateunemploymenttax", "sui"],
}


def _norm(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (h or "").lower())


def _to_money_or_none(v) -> Optional[Decimal]:
    if v is None:
        return None
    s = str(v).strip()
    if s == "" or s in {"-", "--"}:
        return None
    # ($123.45) accounting-negative, and stray currency/commas
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()").replace("$", "").replace(",", "").strip()
    try:
        d = Decimal(s)
    except (InvalidOperation, ValueError):
        return None
    if neg:
        d = -d
    return money(d)


def _match_field(header: str, table: Dict[str, List[str]]) -> Optional[str]:
    n = _norm(header)
    if not n:
        return None
    for field, syns in table.items():
        if n in syns:
            return field
    # looser: header normalized contains a synonym or vice-versa
    for field, syns in table.items():
        for s in syns:
            if len(s) >= 4 and (s in n or n in s):
                return field
    return None


def _is_total_row(name: str) -> bool:
    return _norm(name) in {"total", "totals", "grandtotal", "sum"}


def register_from_rows(headers: List[str], rows: List[List],
                       company: str = "", pay_date: str = "") -> Tuple[PayrollRegister, List[str]]:
    """Core mapper shared by every format. Returns (register, mapping_notes)."""
    colmap: Dict[int, str] = {}
    for i, h in enumerate(headers):
        f = _match_field(h, SYNONYMS)
        if f and f not in colmap.values():
            colmap[i] = f

    notes = [f"Mapped column '{headers[i]}' -> {f}" for i, f in colmap.items()]
    required = {"gross", "federal_income_tax", "social_security", "medicare",
                "state_income_tax", "retirement_401k", "net_pay"}
    missing = required - set(colmap.values())
    if missing:
        notes.append("WARNING: could not find columns for: " + ", ".join(sorted(missing)))

    reg = PayrollRegister(company=company, pay_date=pay_date)
    for row in rows:
        vals: Dict[str, Optional[Decimal]] = {}
        name = ""
        for i, field in colmap.items():
            if i >= len(row):
                continue
            if field == "name":
                name = str(row[i]).strip()
            else:
                vals[field] = _to_money_or_none(row[i])
        # Find a name even if the name column wasn't mapped: first text cell.
        if not name:
            for i, cell in enumerate(row):
                if i not in colmap and cell and not _to_money_or_none(cell):
                    name = str(cell).strip()
                    break
        if _is_total_row(name):
            continue
        if all(vals.get(k) is None for k in required if k != "name"):
            continue  # blank / non-data row
        reg.employees.append(EmployeeRow(
            name=name or "(unnamed)",
            gross=vals.get("gross") or money(0),
            federal_income_tax=vals.get("federal_income_tax") or money(0),
            social_security=vals.get("social_security") or money(0),
            medicare=vals.get("medicare") or money(0),
            state_income_tax=vals.get("state_income_tax") or money(0),
            retirement_401k=vals.get("retirement_401k") or money(0),
            net_pay=vals.get("net_pay") or money(0),
        ))
    return reg, notes


# --- CSV --------------------------------------------------------------------

def parse_csv(text: str, **meta) -> Tuple[PayrollRegister, List[str]]:
    reader = list(csv.reader(io.StringIO(text)))
    reader = [r for r in reader if any(str(c).strip() for c in r)]
    if not reader:
        raise ValueError("CSV appears to be empty.")
    # Pick the header row: the first row that maps >=3 known fields.
    header_idx = 0
    for idx, row in enumerate(reader[:5]):
        mapped = sum(1 for h in row if _match_field(h, SYNONYMS))
        if mapped >= 3:
            header_idx = idx
            break
    headers = reader[header_idx]
    rows = reader[header_idx + 1:]
    return register_from_rows(headers, rows, **meta)


# --- XLSX -------------------------------------------------------------------

def parse_xlsx(path: str, **meta) -> Tuple[PayrollRegister, List[str]]:
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb.active
    grid = [[c.value for c in row] for row in ws.iter_rows()]
    grid = [r for r in grid if any(str(c).strip() for c in r if c is not None)]
    if not grid:
        raise ValueError("Spreadsheet appears to be empty.")
    header_idx = 0
    for idx, row in enumerate(grid[:6]):
        mapped = sum(1 for h in row if h and _match_field(str(h), SYNONYMS))
        if mapped >= 3:
            header_idx = idx
            break
    headers = [str(h) if h is not None else "" for h in grid[header_idx]]
    rows = grid[header_idx + 1:]
    return register_from_rows(headers, rows, **meta)


# --- PDF --------------------------------------------------------------------

def parse_pdf(path: str, **meta) -> Tuple[PayrollRegister, List[str]]:
    """Extract the employee table from a PDF using pdfplumber's table finder.
    Deterministic first; raises if no usable table is found so the caller can
    decide whether to try the LLM fallback."""
    import pdfplumber
    best = None
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables() or []:
                table = [r for r in table if any((c or "").strip() for c in r)]
                if not table:
                    continue
                header = table[0]
                mapped = sum(1 for h in header if _match_field(str(h or ""), SYNONYMS))
                if best is None or mapped > best[0]:
                    best = (mapped, header, table[1:])
    if not best or best[0] < 3:
        raise ValueError(
            "Could not find a clear payroll table in this PDF. "
            "Try the LLM-assisted parser, or export the report as CSV/Excel."
        )
    _, header, rows = best
    headers = [str(h or "") for h in header]
    return register_from_rows(headers, rows, **meta)


# --- dispatch ---------------------------------------------------------------

def parse_file(path: str, **meta) -> Tuple[PayrollRegister, List[str]]:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".csv":
        with open(path, encoding="utf-8-sig") as fh:
            return parse_csv(fh.read(), **meta)
    if ext in (".xlsx", ".xlsm"):
        return parse_xlsx(path, **meta)
    if ext == ".pdf":
        return parse_pdf(path, **meta)
    raise ValueError(f"Unsupported file type: {ext}. Use CSV, XLSX or PDF.")
