"""Household receipts (קבלות): storage, search, warranty tracking and the
monthly pairing of receipts against statement lines.

Deliberately a sibling of the recipe code rather than part of it — it shares
the database, the styling and the Pi, and nothing else. Every field except the
file itself is optional: the point of the feature is that a receipt lands in
the house with one upload and gets tidied up later, if at all.

Amounts come back from psycopg as Decimal, which is what we want for money —
they are never turned into floats on the way through.
"""
import hashlib
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Optional

import db

# The three the user named, plus the ones a household actually accumulates.
# Seeded once; more can be added at any time from the UI. These are marked
# `builtin` only so the UI knows not to offer to delete them out from under
# existing receipts.
DEFAULT_CATEGORIES = [
    "מוצרי חשמל",
    "לבית",
    "רכב",
    "ריהוט",
    "מזון",
    "בריאות",
    "ביגוד",
    "תקשורת ואינטרנט",
    "פנאי",
    "אחר",
]

# A warranty runs a year unless told otherwise — the common case here, and an
# editable default beats an empty required field.
DEFAULT_WARRANTY_MONTHS = 12


def seed_categories():
    """Insert the built-in categories if they aren't there yet. Idempotent."""
    with db.get_conn() as conn:
        for i, name in enumerate(DEFAULT_CATEGORIES):
            conn.execute(
                "INSERT INTO receipt_categories (name, sort_order, builtin) "
                "VALUES (%s, %s, TRUE) ON CONFLICT (name) DO NOTHING",
                (name, i),
            )


def list_categories() -> list[dict]:
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT name, builtin FROM receipt_categories ORDER BY sort_order, name"
        ).fetchall()


def add_category(name: str) -> bool:
    """Add a user-defined category. False if blank or already present."""
    name = (name or "").strip()
    if not name:
        return False
    with db.get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO receipt_categories (name, sort_order, builtin) "
            "VALUES (%s, 500, FALSE) ON CONFLICT (name) DO NOTHING",
            (name,),
        )
        return cur.rowcount > 0


def delete_category(name: str) -> int:
    """Remove a user-added category.

    Receipts already filed under it keep the text — deleting a label must never
    silently recategorise history — so the count of affected receipts comes
    back for the UI to mention.
    """
    with db.get_conn() as conn:
        n = conn.execute(
            "SELECT count(*) AS n FROM receipts WHERE category = %s", (name,)
        ).fetchone()["n"]
        conn.execute(
            "DELETE FROM receipt_categories WHERE name = %s AND NOT builtin", (name,)
        )
        return n


# --------------------------------------------------------------- parsing input

def parse_amount(raw) -> Optional[Decimal]:
    """A money value out of whatever the form or the model produced.

    Accepts '1,299.90', '₪1299.9', '1299', a Decimal, or None. Returns None
    rather than raising: an unparseable price should leave the field empty for
    the user to fix, not reject the whole upload.
    """
    if raw is None or isinstance(raw, Decimal):
        return raw
    s = re.sub(r"[^\d.,\-]", "", str(raw)).strip()
    if not s:
        return None
    # A comma is a thousands separator far more often than a decimal point
    # here, but handle '1299,90' too when there is no dot at all.
    if "," in s and "." not in s and len(s.split(",")[-1]) == 2:
        s = s.replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def parse_date(raw) -> Optional[date]:
    """A date out of an ISO string, a dd/mm/yyyy string, or a date."""
    if raw is None or isinstance(raw, date):
        return raw
    s = str(raw).strip()
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        pass
    # Israeli receipts and statements write dd/mm/yy or dd.mm.yyyy.
    m = re.match(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})$", s)
    if m:
        d, mo, y = (int(x) for x in m.groups())
        if y < 100:
            y += 2000
        try:
            return date(y, mo, d)
        except ValueError:
            return None
    return None


def default_warranty_until(purchased_on: Optional[date],
                           months: int = DEFAULT_WARRANTY_MONTHS) -> Optional[date]:
    """Purchase date plus a warranty period, without pulling in dateutil.

    Clamps into the month when the day doesn't exist there — 31 January plus a
    month is 28 February, not an exception.
    """
    if not purchased_on:
        return None
    y, m = purchased_on.year, purchased_on.month + months
    y, m = y + (m - 1) // 12, (m - 1) % 12 + 1
    day = purchased_on.day
    while day > 1:
        try:
            return date(y, m, day)
        except ValueError:
            day -= 1
    return date(y, m, 1)


# -------------------------------------------------------------------- receipts

def create_receipt(vendor="", category="", amount=None, purchased_on=None,
                   is_warranty=False, warranty_until=None, notes="") -> int:
    with db.get_conn() as conn:
        return conn.execute(
            "INSERT INTO receipts (vendor, category, amount, purchased_on, "
            "is_warranty, warranty_until, notes) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (vendor or "", category or "", parse_amount(amount),
             parse_date(purchased_on), bool(is_warranty),
             parse_date(warranty_until), notes or ""),
        ).fetchone()["id"]


def update_receipt(receipt_id: int, **fields):
    """Update only the columns passed in.

    Unknown keys are ignored rather than trusted into SQL — the column names
    are interpolated into the statement, so the allow-list is what keeps that
    safe.
    """
    allowed = {"vendor", "vendor_aliases", "category", "amount", "purchased_on",
               "is_warranty", "warranty_until", "notes", "extracted_text",
               "statement_line_id"}
    coerce = {"amount": parse_amount, "purchased_on": parse_date,
              "warranty_until": parse_date}
    sets, values = [], []
    for key, value in fields.items():
        if key not in allowed:
            continue
        sets.append(f"{key} = %s")
        values.append(coerce.get(key, lambda v: v)(value))
    if not sets:
        return
    sets.append("updated_at = now()")
    with db.get_conn() as conn:
        conn.execute(f"UPDATE receipts SET {', '.join(sets)} WHERE id = %s",
                     (*values, receipt_id))


def get_receipt(receipt_id: int) -> Optional[dict]:
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT r.*, sl.description AS line_description, "
            "       sl.charged_on AS line_charged_on, sl.amount AS line_amount "
            "FROM receipts r "
            "LEFT JOIN statement_lines sl ON sl.id = r.statement_line_id "
            "WHERE r.id = %s", (receipt_id,)
        ).fetchone()
        if not row:
            return None
        row["files"] = conn.execute(
            "SELECT id, filename, media_type, size_bytes, uploaded_at "
            "FROM receipt_files WHERE receipt_id = %s ORDER BY id", (receipt_id,)
        ).fetchall()
        return row


def delete_receipt(receipt_id: int):
    """Delete a receipt; its files go with it via ON DELETE CASCADE."""
    with db.get_conn() as conn:
        conn.execute("DELETE FROM receipts WHERE id = %s", (receipt_id,))


def search_receipts(q="", category="", month="", warranty_only=False,
                    unpaired_only=False, limit=500) -> list[dict]:
    """Receipts matching every filter given, newest purchase first.

    Search is a set of ANDed ILIKE terms over vendor, category, notes and the
    text extracted from the files — plain substring matching rather than
    Postgres full-text, because Postgres ships no Hebrew stemmer to gain from
    and a household's few hundred receipts make the index irrelevant. It does
    mean a search for 'מקרר' finds the word inside a scanned receipt's body,
    which is the case that matters.
    """
    where, params = [], []
    for term in (q or "").split():
        # vendor_aliases carries the other-language name, and the paired
        # charge's description is the merchant's own billing name — between
        # them, 'איקאה' finds a receipt that only ever says "IKEA".
        where.append("(r.vendor || ' ' || r.vendor_aliases || ' ' || r.category "
                     "|| ' ' || r.notes || ' ' || r.extracted_text || ' ' "
                     "|| COALESCE(sl.description, '')) ILIKE %s")
        params.append(f"%{term}%")
    if category:
        where.append("r.category = %s")
        params.append(category)
    if month:
        # 'YYYY-MM', compared as text so a missing purchased_on simply drops out
        where.append("to_char(r.purchased_on, 'YYYY-MM') = %s")
        params.append(month)
    if warranty_only:
        where.append("r.is_warranty")
    if unpaired_only:
        where.append("r.statement_line_id IS NULL")
    sql = (
        "SELECT r.*, "
        "       (SELECT count(*) FROM receipt_files f WHERE f.receipt_id = r.id) "
        "         AS file_count, "
        "       sl.description AS line_description "
        "FROM receipts r "
        "LEFT JOIN statement_lines sl ON sl.id = r.statement_line_id "
        + ("WHERE " + " AND ".join(where) + " " if where else "")
        + "ORDER BY r.purchased_on DESC NULLS LAST, r.id DESC LIMIT %s"
    )
    with db.get_conn() as conn:
        return conn.execute(sql, (*params, limit)).fetchall()


def count_receipts() -> int:
    with db.get_conn() as conn:
        return conn.execute("SELECT count(*) AS n FROM receipts").fetchone()["n"]


def months_with_receipts() -> list[str]:
    """Every 'YYYY-MM' holding at least one receipt, newest first."""
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT to_char(purchased_on, 'YYYY-MM') AS m FROM receipts "
            "WHERE purchased_on IS NOT NULL ORDER BY m DESC"
        ).fetchall()
    return [r["m"] for r in rows]


def monthly_totals(month: str) -> list[dict]:
    """Sum per category for one 'YYYY-MM', largest first."""
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT COALESCE(NULLIF(category, ''), 'ללא קטגוריה') AS category, "
            "       count(*) AS n, COALESCE(sum(amount), 0) AS total "
            "FROM receipts WHERE to_char(purchased_on, 'YYYY-MM') = %s "
            "GROUP BY 1 ORDER BY total DESC", (month,)
        ).fetchall()


# -------------------------------------------------------------------- warranty

def warranty_expiring(within_days=60) -> list[dict]:
    """Warranties that have lapsed or are about to, soonest first.

    Both sides matter: one that expired last week is exactly what you want to
    be told, so expired ones are included rather than filtered out.
    """
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT id, vendor, category, warranty_until, "
            "       (warranty_until - CURRENT_DATE) AS days_left "
            "FROM receipts WHERE is_warranty AND warranty_until IS NOT NULL "
            "  AND warranty_until <= CURRENT_DATE + %s "
            "ORDER BY warranty_until", (timedelta(days=within_days),)
        ).fetchall()


def warranty_active() -> list[dict]:
    """Every in-force warranty, soonest to expire first — the list you want
    when something breaks and you wonder whether it is still covered."""
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT id, vendor, category, amount, purchased_on, warranty_until, "
            "       (warranty_until - CURRENT_DATE) AS days_left "
            "FROM receipts WHERE is_warranty AND warranty_until IS NOT NULL "
            "  AND warranty_until >= CURRENT_DATE ORDER BY warranty_until"
        ).fetchall()


# ----------------------------------------------------------------------- files

def add_file(receipt_id: int, filename: str, media_type: str, data: bytes) -> int:
    with db.get_conn() as conn:
        return conn.execute(
            "INSERT INTO receipt_files (receipt_id, filename, media_type, "
            "size_bytes, sha256, data) VALUES (%s, %s, %s, %s, %s, %s) "
            "RETURNING id",
            (receipt_id, filename or "", media_type or "",
             len(data), hashlib.sha256(data).hexdigest(), data),
        ).fetchone()["id"]


def get_file(file_id: int) -> Optional[dict]:
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT * FROM receipt_files WHERE id = %s", (file_id,)
        ).fetchone()


def delete_file(file_id: int):
    with db.get_conn() as conn:
        conn.execute("DELETE FROM receipt_files WHERE id = %s", (file_id,))


# ------------------------------------------------------------------ duplicates

def find_duplicates(data: bytes = b"", vendor="", amount=None,
                    purchased_on=None, exclude_id=None) -> list[dict]:
    """Receipts suggesting this one is already filed.

    Two separate signals, because they catch different mistakes. An identical
    file hash means the same photo was uploaded twice — certain. A matching
    vendor and amount within a few days is the same purchase shot twice, or the
    invoice and the card slip both scanned; likely, not certain, so the UI
    warns rather than blocks.
    """
    hits: dict[int, dict] = {}
    with db.get_conn() as conn:
        if data:
            for row in conn.execute(
                "SELECT DISTINCT r.id, r.vendor, r.amount, r.purchased_on "
                "FROM receipt_files f JOIN receipts r ON r.id = f.receipt_id "
                "WHERE f.sha256 = %s", (hashlib.sha256(data).hexdigest(),)
            ).fetchall():
                hits[row["id"]] = {**row, "reason": "אותו קובץ בדיוק"}
        amount, purchased_on = parse_amount(amount), parse_date(purchased_on)
        if (vendor or "").strip() and amount is not None:
            for row in conn.execute(
                "SELECT id, vendor, amount, purchased_on FROM receipts "
                "WHERE vendor ILIKE %s AND amount = %s "
                "  AND (purchased_on IS NULL OR %s::date IS NULL "
                "       OR abs(purchased_on - %s::date) <= 3)",
                (f"%{vendor.strip()}%", amount, purchased_on, purchased_on)
            ).fetchall():
                hits.setdefault(row["id"], {**row, "reason": "אותו ספק וסכום"})
    hits.pop(exclude_id, None)
    return list(hits.values())


# --------------------------------------------------------------------- pairing

def pair(receipt_id: int, statement_line_id: Optional[int]):
    """Attach a receipt to a statement line, or detach it when passed None."""
    update_receipt(receipt_id, statement_line_id=statement_line_id)


def suggest_matches(receipt: dict, limit=6) -> list[dict]:
    """Statement lines that plausibly correspond to this receipt.

    Ranked by how close the amount and the date are, because those are the two
    things a receipt and a statement line genuinely share. The description on a
    card statement is the merchant's billing name and often looks nothing like
    the shop's own name on the receipt, so it is shown for the user to judge
    rather than scored.
    """
    amount, when = receipt.get("amount"), receipt.get("purchased_on")
    if amount is None and not when:
        return []
    with db.get_conn() as conn:
        return conn.execute(
            # The casts are load-bearing: a receipt can have an amount and no
            # date (or the reverse), and an untyped NULL parameter inside
            # COALESCE leaves Postgres unable to infer a type for it.
            "SELECT sl.*, "
            "       abs(COALESCE(sl.amount, 0) - COALESCE(%s::numeric, 0)) AS amount_gap, "
            "       abs(COALESCE(sl.charged_on - %s::date, 999)) AS day_gap "
            "FROM statement_lines sl "
            "WHERE NOT EXISTS (SELECT 1 FROM receipts r "
            "                  WHERE r.statement_line_id = sl.id AND r.id <> %s) "
            "ORDER BY amount_gap, day_gap LIMIT %s",
            (amount, when, receipt.get("id") or -1, limit)
        ).fetchall()


def unpaired_lines(month="") -> list[dict]:
    """Statement lines with no receipt attached.

    The other half of the monthly reconciliation, and the more interesting
    half: a charge with no receipt is either one you have not uploaded or one
    worth questioning.
    """
    where = ["NOT EXISTS (SELECT 1 FROM receipts r "
             "WHERE r.statement_line_id = sl.id)"]
    params: list = []
    if month:
        where.append("to_char(sl.charged_on, 'YYYY-MM') = %s")
        params.append(month)
    with db.get_conn() as conn:
        return conn.execute(
            "SELECT sl.* FROM statement_lines sl WHERE " + " AND ".join(where) +
            " ORDER BY sl.charged_on DESC NULLS LAST, sl.id DESC", tuple(params)
        ).fetchall()
