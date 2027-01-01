"""Small helpers: write CSV files to a temporary folder and run the tool on them."""

import csv
import tempfile
from datetime import date
from pathlib import Path

from unbilled_jobs.reader import load
from unbilled_jobs.rules import review

ROOT = Path(__file__).resolve().parent.parent
BUCKETS = ("billed", "in_draft", "waiting", "check_first", "ready")
CUT_OFF = date(2026, 12, 16)

JOB = {"job": "1", "customer": "Gem", "finished": "2026-12-01", "recorded": "2026-12-01", "price": "1000.00"}
JOB |= {"kind": "billable", "po_required": "no", "po_on_file": "no", "signed_off": "yes"}
INVOICE = {"invoice": "900", "customer": "Gem", "date": "2026-12-05", "recorded": "2026-12-05"}
INVOICE |= {"status": "posted", "job": "1"}


def write(folder, name, rows):
    """rows: dicts with the same keys, or ready-made lists with the header first."""
    if rows and isinstance(rows[0], dict):
        columns = list(rows[0])
        rows = [columns] + [[row[column] for column in columns] for row in rows]
    with open(Path(folder) / name, "w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows(rows)


def job(number="1", **changes):
    return {**JOB, "job": number, **changes}


def invoice(number, *lines, total=None, **changes):
    """lines: (type, amount) or (type, amount, job). The total is their sum unless given."""
    cents = sum(round(float(line[1]) * 100) for line in lines)
    header = {**INVOICE, "invoice": number, **changes, "total": f"{cents / 100:.2f}" if total is None else total}
    made = [
        {"invoice": number, "line": str(index), "job": line[2] if len(line) > 2 else "", "type": line[0]}
        | {"amount": line[1]}
        for index, line in enumerate(lines, start=1)
    ]
    return header, made


def run(jobs, invoices, as_of=CUT_OFF, grace_days=3, extra_lines=(), lines_file=True):
    """invoices: results of invoice(). Returns the review."""
    with tempfile.TemporaryDirectory() as folder:
        write(folder, "jobs.csv", jobs)
        headers = [header for header, _ in invoices] or [list(INVOICE) + ["total"]]
        write(folder, "invoices.csv", headers)
        lines = [line for _, made in invoices for line in made] + list(extra_lines)
        if lines_file:
            write(folder, "lines.csv", lines or [["invoice", "line", "job", "type", "amount"]])
        return review(load(folder), as_of, grace_days)


def only(found):
    """The single finished job of a run."""
    (result,) = found.jobs
    return result


def split(result):
    return {name: getattr(result, name) / 100 for name in BUCKETS if getattr(result, name)}


def codes(found, used=False):
    return sorted(problem.code for problem in found.problems if problem.used == used)
