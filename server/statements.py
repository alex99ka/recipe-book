"""Bank and credit-card statement import, for pairing receipts against real
charges once a month.

Every Israeli bank and card issuer exports a different shape — different column
order, different header wording, a preamble of account details above the table,
sometimes debit and credit in two separate columns. Rather than hard-code one
bank's layout, this finds the header row and maps the columns by name, and
hands back what it guessed so the UI can show it and let the user correct it.
An import that guesses wrong should be visible and fixable, not silent.
"""
import csv
import hashlib
import io
import re
from typing import Optional

import db
from receipts import parse_amount, parse_date

# Header wordings seen on Israeli statements, plus the English equivalents for
# an export in English. Matched as substrings, lowercased.
DATE_HEADERS = ["תאריך עסקה", "תאריך העסקה", "תאריך חיוב", "תאריך רכישה",
                "תאריך", "מועד", "date"]
AMOUNT_HEADERS = ["סכום חיוב", "סכום העסקה", "סכום לחיוב", "סכום בשח",
                  "סכום ב₪", "סכום", "חובה", "חיוב", "debit", "amount",
                  "charge", "sum", "total"]
DESC_HEADERS = ["שם בית העסק", "בית העסק", "בית עסק", "שם העסק", "תיאור",
                "תאור", "פרטים", "description", "merchant", "business",
                "details", "name"]
# A credit column means money coming back (a refund); kept separate so a refund
# is stored as a negative charge rather than looking like another expense.
CREDIT_HEADERS = ["זכות", "credit", "החזר"]


def _decode(data: bytes) -> str:
    """Text out of a CSV export.

    Israeli banks still hand out Windows-1255 CSVs, and a UTF-8 one usually
    carries a BOM. Tried in order of likelihood; latin-1 never fails, so there
    is always a last resort rather than an exception on an odd export.
    """
    for encoding in ("utf-8-sig", "utf-8", "cp1255", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", "ignore")


def read_rows(filename: str, data: bytes) -> list[list[str]]:
    """Every cell of the upload as strings, CSV or XLSX."""
    if (filename or "").lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        rows = []
        for row in wb[wb.sheetnames[0]].iter_rows(values_only=True):
            rows.append(["" if c is None else str(c).strip() for c in row])
        wb.close()
        return rows
    text = _decode(data)
    # Sniff the delimiter: some exports are tab- or semicolon-separated.
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",\t;|")
    except csv.Error:
        dialect = csv.excel
    return [[(c or "").strip() for c in row]
            for row in csv.reader(io.StringIO(text), dialect)]


def _match(cell: str, candidates: list[str]) -> bool:
    cell = (cell or "").strip().lower().replace('"', "")
    return bool(cell) and any(c.lower() in cell for c in candidates)


def detect_columns(rows: list[list[str]]) -> dict:
    """Find the header row and which column is which.

    Returns {'header_row': int, 'date': int|None, 'amount': int|None,
    'description': int|None, 'credit': int|None}. Any of the three can come
    back None, which is the signal for the UI to ask rather than guess.
    """
    best: dict = {"header_row": -1, "date": None, "amount": None,
                  "description": None, "credit": None}
    best_score = 0
    # Only the top of the file: the header sits under at most a few lines of
    # account details, and a later row that happens to contain the word
    # "סכום" in a transaction description must not win.
    for i, row in enumerate(rows[:25]):
        found = {"date": None, "amount": None, "description": None, "credit": None}
        for j, cell in enumerate(row):
            for key, candidates in (("date", DATE_HEADERS),
                                    ("amount", AMOUNT_HEADERS),
                                    ("description", DESC_HEADERS),
                                    ("credit", CREDIT_HEADERS)):
                if found[key] is None and _match(cell, candidates):
                    found[key] = j
                    break
        score = sum(1 for k in ("date", "amount", "description") if found[k] is not None)
        if score > best_score:
            best_score, best = score, {"header_row": i, **found}
    # One lucky word is not a header row; two or more is.
    return best if best_score >= 2 else {"header_row": -1, "date": None,
                                         "amount": None, "description": None,
                                         "credit": None}


def fingerprint(charged_on, amount, description: str) -> str:
    """Stable identity for a statement line.

    Date, amount and description are all a statement gives us, and re-importing
    an overlapping export must not create a second copy of the same charge.
    """
    key = f"{charged_on or ''}|{amount if amount is not None else ''}|" \
          f"{re.sub(r'\s+', ' ', (description or '').strip())}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


def parse_lines(rows: list[list[str]], mapping: dict) -> list[dict]:
    """Turn mapped rows into statement lines, skipping anything unusable.

    A row needs at least a date or an amount to be a charge; totals rows,
    blank separators and the footer all fail that and drop out.
    """
    date_col = mapping.get("date")
    amount_col = mapping.get("amount")
    desc_col = mapping.get("description")
    credit_col = mapping.get("credit")
    start = (mapping.get("header_row") or -1) + 1

    def cell(row, index):
        if index is None or index >= len(row):
            return ""
        return row[index]

    lines = []
    for row in rows[start:]:
        if not any((c or "").strip() for c in row):
            continue
        charged_on = parse_date(cell(row, date_col))
        amount = parse_amount(cell(row, amount_col))
        if amount is None and credit_col is not None:
            credit = parse_amount(cell(row, credit_col))
            # A refund is the same event with the opposite sign, not an expense.
            amount = -credit if credit is not None else None
        description = re.sub(r"\s+", " ", cell(row, desc_col) or "").strip()
        # Both a date and an amount are required, which is what keeps the
        # non-charges out: a 'סה"כ' totals row carries an amount but no date, a
        # section heading carries neither, and the account details above the
        # table carry no parseable amount. Every real charge has both.
        if charged_on is None or amount is None:
            continue
        lines.append({"charged_on": charged_on, "amount": amount,
                      "description": description,
                      "fingerprint": fingerprint(charged_on, amount, description)})
    return lines


def import_statement(label: str, filename: str, lines: list[dict]) -> dict:
    """Store parsed lines. Returns counts of what was added and skipped.

    Skipped means already present by fingerprint — the expected outcome for the
    overlap between two consecutive exports, so it is reported as information
    rather than an error.
    """
    if not lines:
        return {"statement_id": None, "added": 0, "skipped": 0}
    with db.get_conn() as conn:
        statement_id = conn.execute(
            "INSERT INTO statements (label, filename) VALUES (%s, %s) RETURNING id",
            (label or "", filename or ""),
        ).fetchone()["id"]
        added = 0
        for line in lines:
            cur = conn.execute(
                "INSERT INTO statement_lines (statement_id, charged_on, amount, "
                "description, fingerprint) VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (fingerprint) DO NOTHING",
                (statement_id, line["charged_on"], line["amount"],
                 line["description"], line["fingerprint"]),
            )
            added += cur.rowcount
        # An import that was entirely overlap leaves no lines of its own; don't
        # keep an empty statement row cluttering the list.
        if added == 0:
            conn.execute("DELETE FROM statements WHERE id = %s", (statement_id,))
            statement_id = None
    return {"statement_id": statement_id, "added": added,
            "skipped": len(lines) - added}


def list_statements() -> list[dict]:
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT s.*, "
            "       (SELECT count(*) FROM statement_lines l "
            "        WHERE l.statement_id = s.id) AS line_count "
            "FROM statements s ORDER BY s.imported_at DESC"
        ).fetchall()


def delete_statement(statement_id: int):
    """Drop an import and its lines. Receipts paired to those lines survive and
    simply become unpaired (ON DELETE SET NULL) — a bad import must never take
    receipts with it."""
    with db.get_conn() as conn:
        conn.execute("DELETE FROM statements WHERE id = %s", (statement_id,))


def get_line(line_id: int) -> Optional[dict]:
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT * FROM statement_lines WHERE id = %s", (line_id,)
        ).fetchone()


def month_summary(month: str) -> dict:
    """Charged total against receipted total for one month, and how much of the
    month is still unaccounted for."""
    with db.get_conn() as conn:
        charged = conn.execute(
            "SELECT COALESCE(sum(amount), 0) AS total, count(*) AS n "
            "FROM statement_lines WHERE to_char(charged_on, 'YYYY-MM') = %s",
            (month,)
        ).fetchone()
        paired = conn.execute(
            "SELECT COALESCE(sum(sl.amount), 0) AS total, count(*) AS n "
            "FROM statement_lines sl JOIN receipts r ON r.statement_line_id = sl.id "
            "WHERE to_char(sl.charged_on, 'YYYY-MM') = %s", (month,)
        ).fetchone()
    return {"charged_total": charged["total"], "charged_count": charged["n"],
            "paired_total": paired["total"], "paired_count": paired["n"],
            "unpaired_count": charged["n"] - paired["n"]}
