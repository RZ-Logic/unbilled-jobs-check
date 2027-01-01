"""Loader for the second version of the rules.

The rules themselves are in rules.sql, next to this file. This module reads the
CSV files into memory, runs the SQL and hands back the result tables as a dict.
It reads the default layout from FILES.md only, not a mapping file.
"""

import csv
import re
import sqlite3
import unicodedata
from datetime import date
from pathlib import Path

RULES = Path(__file__).with_name("rules.sql")

REQUIRED = {
    "jobs": ("job", "customer", "finished", "price"),
    "invoices": ("invoice", "customer", "date", "status", "total"),
    "lines": ("invoice", "type", "amount"),
}
OPTIONAL = {
    "jobs": ("firm", "recorded", "kind", "po_required", "po_on_file", "signed_off"),
    "invoices": ("job", "firm", "recorded", "tax"),
    "lines": ("job", "line", "firm"),
}

AMOUNT = re.compile(r"(-?)([0-9]{1,12})(?:\.([0-9]{1,2}))?")
DATE = re.compile(r"([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})")
# A time that may follow a date, in the forms FILES.md lists: one space or T, then 14:30,
# 14:30:05 or 14:30:05.120, then am or pm, then a time zone.
TIME = re.compile(
    r"[ T](?:[01]?[0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9](?:\.[0-9]+)?)?"
    r"(?: ?[AaPp][Mm])?"
    r"(?: ?(?:Z|[+-][0-9]{2}(?::?[0-9]{2})?|[A-Z]{3,4}))?"
)
PART = re.compile(r"[\s,;/&+]+")
YES = {"yes", "y", "true", "1"}
NO = {"no", "n", "false", "0"}


# Functions that read one cell. None stands for "cannot be read".

def read_cents(text):
    match = AMOUNT.fullmatch(text or "")
    if not match:
        return None
    sign, units, decimals = match.groups()
    cents = int(units) * 100 + int((decimals or "").ljust(2, "0"))
    return -cents if sign else cents


def read_day(text):
    match = DATE.fullmatch(text or "")
    if not match:
        return None
    try:
        return date(*map(int, match.groups())).isoformat()
    except ValueError:
        return None


def read_date(text):
    match = DATE.match(text or "")
    if match and TIME.fullmatch(text, match.end()):
        text = match.group()
    return read_day(text)


def read_yes_no(text):
    word = (text or "").lower()
    return 1 if word in YES else 0 if word in NO else None


def read_name(text):
    return " ".join((text or "").split()).casefold()


def short_form(text):
    # Section 1: ß is SS in capitals, so it has to be ss in small letters as well.
    text = re.sub(r"\.00?\Z", "", (text or "").lower().replace("ß", "ss"))
    text = "".join(c for c in text if c.isalpha() or c.isdecimal())
    return re.sub(r"(?<!\d)0+(?=\d)", "", text)


def short_forms(text):
    return " ".join(filter(None, map(short_form, [text, *PART.split(text or "")])))


# Reading the files.

def read_file(path):
    with open(path, encoding="utf-8-sig", newline="") as handle:
        try:
            return [
                [unicodedata.normalize("NFC", cell).strip() for cell in row]
                for row in csv.reader(handle, strict=True)
            ]
        except csv.Error as error:
            raise ValueError(f"{path.name} is not proper CSV: {error}") from None


def read_heading(text, known):
    """The name from FILES.md, whatever the capitals, spaces and underscores."""
    plain = re.sub(r"[\s_]", "", text).lower()
    return next((name for name in known if name.replace("_", "") == plain), text)


def load(data_dir):
    """Return {file: rows} with the header first, after checking the columns."""
    folder = Path(data_dir)
    tables = {}
    for name in ("jobs", "invoices", "lines"):
        path = folder / f"{name}.csv"
        if path.is_file():
            rows = read_file(path)
            known = REQUIRED[name] + OPTIONAL[name]
            rows[:1] = [[read_heading(text, known) for text in row] for row in rows[:1]]
            tables[name] = rows
        elif name != "lines":
            raise ValueError(f"{name}.csv is missing")

    firm_used = any(rows and "firm" in rows[0] for rows in tables.values())
    for name, rows in tables.items():
        header = rows[0] if rows else []
        required = list(REQUIRED[name])
        if name == "invoices" and "lines" not in tables:
            required.append("job")
        if firm_used:
            required.append("firm")
        for column in required:
            if column not in header:
                raise ValueError(f"{name}.csv has no column {column}")
        for column in REQUIRED[name] + OPTIONAL[name]:
            if header.count(column) > 1:
                raise ValueError(f"{name}.csv has the column {column} more than once")
    return tables


def open_database(tables, as_of, grace_days):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    for function in (read_cents, read_date, read_yes_no, read_name, short_form, short_forms):
        db.create_function(function.__name__, 1, function, deterministic=True)
    db.executescript(
        """
        CREATE TABLE setting (as_of TEXT, grace_days INTEGER);
        CREATE TABLE heading (file TEXT, col INTEGER, name TEXT, PRIMARY KEY (file, col));
        CREATE TABLE cell (file TEXT, row_no INTEGER, col INTEGER, value TEXT,
                           PRIMARY KEY (file, row_no, col));
        """
    )
    db.execute("INSERT INTO setting VALUES (?, ?)", (as_of, grace_days))
    for name, rows in tables.items():
        db.executemany(
            "INSERT INTO heading VALUES (?, ?, ?)",
            ((name, col, text) for col, text in enumerate(rows[0])),
        )
        db.executemany(
            "INSERT INTO cell VALUES (?, ?, ?, ?)",
            (
                (name, row_no, col, text)
                for row_no, row in enumerate(rows[1:], start=2)
                for col, text in enumerate(row)
            ),
        )
    return db


def run(data_dir, as_of, grace_days=3):
    """Apply the rules to the files in data_dir. All money is in whole cents.

    The keys of jobs are (firm, job) and the keys of customers are (firm, customer key).
    """
    cut_off = read_day(as_of)
    if cut_off is None:
        raise ValueError(f"as_of is not a date: {as_of!r}")
    db = open_database(load(data_dir), cut_off, grace_days)
    try:
        db.executescript(RULES.read_text(encoding="utf-8"))

        failed = [row["what"] for row in db.execute("SELECT what FROM out_control_failure")]
        if failed:
            raise RuntimeError("control totals do not agree: " + ", ".join(failed))

        jobs = {}
        for row in db.execute("SELECT * FROM out_jobs ORDER BY firm, job"):
            values = dict(row)
            key = (values.pop("firm"), values.pop("job"))
            jobs[key] = {**values, "reasons": []}
        for row in db.execute("SELECT * FROM out_reasons ORDER BY firm, job, code"):
            jobs[row["firm"], row["job"]]["reasons"].append(row["code"])

        customers = {
            (row["firm"], row["customer_key"]): {
                "open": row["open_amount"],
                "could_cover": row["could_cover"],
                "at_least": row["at_least"],
            }
            for row in db.execute("SELECT * FROM out_customers ORDER BY firm, customer_key")
        }

        rows = {}
        for row in db.execute("SELECT * FROM out_rows"):
            values = dict(row)
            rows[values.pop("file")] = values

        return {
            "jobs": jobs,
            "customers": customers,
            "invoice_money": dict(db.execute("SELECT * FROM out_invoice_money").fetchone()),
            "rows": rows,
            "not_used": {
                f"{row['file']}|{row['row_no']}": row["result"]
                for row in db.execute("SELECT * FROM out_not_used ORDER BY file, row_no")
            },
        }
    finally:
        db.close()
