"""The content of review.csv, problems.csv and result.json."""

from __future__ import annotations

import csv
import io
import json
import re

from . import __version__, words
from .rules import HOLDING, Review

AMOUNTS = (
    "should_be_billed",
    "net_posted",
    "billed",
    "in_draft",
    "waiting",
    "check_first",
    "ready",
    "billed_above_price",
    "draft_above_price",
)


def safe_cell(text: str) -> str:
    """Stop a spreadsheet from running text that came from the input as a formula.

    Some spreadsheets split a line at semicolons or tabs, so the text after those is guarded too.
    """
    return re.sub(r"(^|[;\t\r\n])(\s*)(?=[-=+@\uff0d\uff1d\uff0b\uff20])", r"\1'\2", text)


def _table(heads: tuple, rows: list) -> str:
    out = io.StringIO()
    csv.writer(out).writerows([heads, *rows])
    return "\ufeff" + out.getvalue()  # the mark tells Excel that this is UTF-8


def review_csv(review: Review) -> str:
    heads = ("firm", "job", "customer", "finished", "days_since_finished", "kind", "price") + AMOUNTS
    heads += ("holding_reasons", "notes", "in_words", "invoices", "invoiced_later")
    rows = [
        [safe_cell(job.firm), safe_cell(job.job), safe_cell(job.customer)]
        + [job.finished.isoformat(), job.days, "no_charge" if job.no_charge else "billable"]
        + [words.plain(job.price)]
        + [words.plain(getattr(job, name)) for name in AMOUNTS]
        + [" ".join(code for code in job.reasons if code in HOLDING)]
        + [" ".join(code for code in job.reasons if code not in HOLDING)]
        + [" ".join(words.REASONS[code] for code in job.reasons)]
        + [safe_cell("; ".join(f"{number} ({state})" for number, state in job.invoices))]
        + [safe_cell("; ".join(job.invoiced_later))]
        for job in review.jobs
    ]
    return _table(heads, rows)


def problems_csv(review: Review) -> str:
    heads = ("file", "row", "used", "code", "reason", "detail", "firm", "invoice", "job", "customer", "amount")
    rows = [
        [problem.file, problem.row, "yes" if problem.used else "no", problem.code]
        + [words.PROBLEMS[problem.code], safe_cell(problem.text), safe_cell(problem.firm)]
        + [safe_cell(problem.invoice), safe_cell(problem.job), safe_cell(problem.customer)]
        + [words.plain(problem.amount)]
        for problem in review.problems
    ]
    return _table(heads, rows)


def as_dict(review: Review, currency: str) -> dict:
    return {
        "tool": f"unbilled-jobs-check {__version__}",
        "as_of": review.as_of.isoformat(),
        "grace_days": review.grace_days,
        "currency": currency,
        "amounts_in": "cents",
        "warnings": words.warnings(review),
        "checks_not_run": review.checks_not_run,
        "totals": totals(review),
        "jobs": [
            {
                "firm": job.firm,
                "job": job.job,
                "customer": job.customer,
                "finished": job.finished.isoformat(),
                "days_since_finished": job.days,
                "kind": "no_charge" if job.no_charge else "billable",
                "price": job.price,
                **{name: getattr(job, name) for name in AMOUNTS},
                "reasons": [
                    {"code": code, "holds": code in HOLDING, "invoices": invoices}
                    for code, invoices in job.reasons.items()
                ],
                "invoices": [{"invoice": number, "state": state} for number, state in job.invoices],
                "invoiced_later": job.invoiced_later,
            }
            for job in review.jobs
        ],
        "customers_with_loose_invoices": [vars(customer) for customer in review.customers],
        "invoiced_later_without_job": [
            {"firm": firm, "customer": customer, "invoice": invoice}
            for firm, customer, invoice in review.later_without_job
        ],
        "problems": [vars(problem) for problem in review.problems],
        "control_totals": {"invoice_money": review.invoice_money, "rows": review.rows},
    }


def totals(review: Review) -> dict:
    found = {
        "finished_jobs": len(review.jobs),
        "unfinished_jobs": review.unfinished_jobs,
        "unusable_job_rows": review.rows["jobs"]["problems"],
    }
    found.update({name: sum(getattr(job, name) for job in review.jobs) for name in AMOUNTS})
    return found


def result_json(review: Review, currency: str) -> str:
    return json.dumps(as_dict(review, currency), indent=2, ensure_ascii=False) + "\n"
