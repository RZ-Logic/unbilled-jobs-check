"""Write report.html: one self-contained page, no scripts, every value escaped."""

from __future__ import annotations

from html import escape

from . import __version__, words
from .files import totals
from .rules import HOLDING, JobResult, Review

STYLE = """
:root { color-scheme: light dark;
  --page:#f6f7f8; --card:#ffffff; --ink:#191919; --soft:#5f6368; --line:#e3e5e8;
  --ready:#257de0; --check_first:#f47230; --waiting:#00b894; --in_draft:#f2a600; --billed:#c2c7cd; }
@media (prefers-color-scheme: dark) { :root {
  --page:#0f1112; --card:#191919; --ink:#efefef; --soft:#a5a9ae; --line:#303336;
  --ready:#338ced; --check_first:#e76624; --waiting:#00a888; --in_draft:#d28e05; --billed:#5b6167; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--page); color:var(--ink);
  font:16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width:1080px; margin:0 auto; padding:32px 20px 64px; }
h1 { font-size:28px; line-height:1.2; margin:0 0 4px; }
h2 { font-size:19px; margin:0 0 4px; } h3 { font-size:15px; margin:20px 0 0; }
p { margin:0 0 12px; } .soft { color:var(--soft); } .small { font-size:14px; }
section { background:var(--card); border:1px solid var(--line); border-radius:12px;
  padding:20px; margin-top:20px; }
.figures { display:grid; grid-template-columns:repeat(auto-fit,minmax(165px,1fr)); gap:16px; }
.figure b { display:block; font-size:24px; line-height:1.25; font-weight:650; }
.figure.main { grid-column:1/-1; } .figure.main b { font-size:48px; line-height:1.1; }
.bar { display:flex; gap:2px; height:28px; margin:24px 0 12px; }
.bar div { border-radius:4px; min-width:4px; overflow:hidden; white-space:nowrap;
  font-size:13px; line-height:28px; padding-left:8px; color:#0b0b0b; }
.bar div.tiny { padding:0; } .bar .ready { color:#fff; }
@media (prefers-color-scheme: dark) { .bar .billed { color:#fff; } }
.ready { background:var(--ready); } .check_first { background:var(--check_first); }
.waiting { background:var(--waiting); } .in_draft { background:var(--in_draft); }
.billed { background:var(--billed); }
.legend { display:flex; flex-wrap:wrap; gap:6px 22px; padding:0; margin:0; list-style:none; font-size:14px; }
.warning { margin:0 0 18px; padding:10px 14px; border-left:4px solid var(--check_first);
  background:var(--page); font-size:15px; }
.legend i { display:inline-block; width:11px; height:11px; border-radius:3px; margin-right:7px; }
table { width:100%; border-collapse:collapse; font-size:15px; margin-top:12px; }
th { text-align:left; font-weight:600; font-size:13px; color:var(--soft); }
th, td { padding:8px 14px 8px 0; border-top:1px solid var(--line); vertical-align:top; }
thead th { border-top:0; }
.n { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
td ul { margin:0; padding-left:18px; } tfoot td { font-weight:650; }
.wide { overflow-x:auto; } td { overflow-wrap:break-word; } .keep { white-space:nowrap; }
summary { cursor:pointer; font-weight:600; font-size:19px; }
a { color:inherit; }
@media (max-width: 680px) {
  main { padding:20px 12px 48px; } section { padding:16px; }
  .figure.main b { font-size:38px; }
  table, tbody, tfoot, tr, td { display:block; } thead { display:none; }
  tr { border-top:1px solid var(--line); padding:10px 0; }
  td { border:0; padding:1px 0; } td.n { text-align:left; } td:empty { display:none; }
  td:first-child { font-weight:600; }
  td + td[data-label]::before { content:attr(data-label) ": "; color:var(--soft); font-size:13px; }
}
@media print { body { background:#fff; } section { break-inside:avoid; } }
"""


def report_html(review: Review, currency: str) -> str:
    return _Page(review, currency).html()


class _Page:
    def __init__(self, review: Review, currency: str):
        self.review = review
        self.currency = currency
        self.totals = totals(review)

    def money(self, cents: int | None) -> str:
        return escape(words.money(cents, self.currency))

    def html(self) -> str:
        review = self.review
        parts = [
            self.top(),
            self.ready(),
            self.check_first(),
            self.in_draft(),
            self.waiting(),
            self.above_price(),
            self.other_questions(),
            self.loose_customers(),
            self.problems(),
            self.controls(),
            self.every_job(),
        ]
        title = f"Finished jobs still to bill, {review.as_of.isoformat()}"
        return (
            '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            '<meta http-equiv="Content-Security-Policy" '
            "content=\"default-src 'none'; style-src 'unsafe-inline'\">\n"
            f"<title>{escape(title)}</title>\n<style>{STYLE}</style>\n</head>\n<body>\n<main>\n"
            + "\n".join(part for part in parts if part)
            + f'\n<p class="soft small" style="margin-top:20px">Made by unbilled-jobs-check {__version__}. '
            "This is a list for a person to review, not an instruction to send a bill.</p>\n"
            "</main>\n</body>\n</html>\n"
        )

    # Building blocks

    def section(self, title: str, lead: str, body: str) -> str:
        return f'<section>\n<h2>{escape(title)}</h2>\n<p class="soft">{escape(lead)}</p>\n{body}\n</section>'

    def table(self, heads: list, rows: list, foot: list | None = None) -> str:
        """heads: (label, kind), where kind is "n" for amounts. Cells arrive already escaped."""

        def cells(row: list) -> str:
            return "".join(
                f'<td class="{kind}" data-label="{escape(label)}">{cell}</td>' if cell else "<td></td>"
                for (label, kind), cell in zip(heads, row)
            )

        head = "".join(f'<th class="{kind}">{escape(label)}</th>' for label, kind in heads)
        body = "\n".join(f"<tr>{cells(row)}</tr>" for row in rows)
        end = f"<tfoot><tr>{cells(foot)}</tr></tfoot>" if foot else ""
        return (
            f'<div class="wide"><table>\n<thead><tr>{head}</tr></thead>\n'
            f"<tbody>\n{body}\n</tbody>\n{end}</table></div>"
        )

    def reasons(self, job: JobResult, codes: list, later: bool = False) -> str:
        found = [f"<b>{escape(words.later_invoices(job))}</b>"] if later and words.later_invoices(job) else []
        for code in codes:
            text = escape(words.REASONS[code])
            if job.reasons[code]:
                text += f' <span class="soft">({escape(words.numbers(job.reasons[code]))})</span>'
            found.append(text)
        if len(found) < 2:
            return "".join(found)
        return "<ul>" + "".join(f"<li>{text}</li>" for text in found) + "</ul>"

    def jobs_table(self, jobs: list, column: str, label: str, codes: str) -> str:
        """codes: which reasons to print, "holding", "notes" or "all".

        With "holding" a job also shows the notes that change what it may still owe and that no other table shows.
        """
        jobs = sorted(jobs, key=lambda job: -getattr(job, column))
        rows = []
        for job in jobs:
            also = ("IN_DRAFT", "LOOSE_CREDIT") if codes == "holding" and not job.in_draft else ()
            listed = [
                code
                for code in job.reasons
                if codes == "all" or (code in HOLDING) == (codes == "holding") or code in also
            ]
            rows.append(
                [
                    escape(words.job_name(job.firm, job.job)),
                    escape(job.customer),
                    job.finished.isoformat(),
                    self.money(job.should_be_billed),
                    self.money(job.net_posted) if job.net_posted else "",
                    self.money(getattr(job, column)),
                    self.reasons(job, listed, later=True),
                ]
            )
        heads = [("Job", ""), ("Customer", ""), ("Finished", "keep"), ("Should be billed", "n")]
        heads += [("Posted so far", "n"), (label, "n"), ("Why" if codes != "notes" else "Notes", "")]
        foot = ["Total", "", "", "", "", self.money(sum(getattr(job, column) for job in jobs)), ""]
        return self.table(heads, rows, foot if len(jobs) > 1 else None)

    def with_amount(self, column: str) -> list:
        return [job for job in self.review.jobs if getattr(job, column)]

    # Sections

    def top(self) -> str:
        review, total = self.review, self.totals
        due = total["should_be_billed"]
        figures = [self.figure("ready", "main")]
        figures += [self.figure(name) for name in ("check_first", "waiting", "in_draft")]
        above = len(self.with_amount("billed_above_price"))
        figures.append(
            f'<div class="figure"><span class="soft">Billed above price</span>'
            f'<b>{self.money(total["billed_above_price"])}</b>'
            f'<span class="soft small">{words.count(above, "job")}, a separate amount</span></div>'
        )
        bar, legend = [], []
        for name, label in words.BUCKETS.items():
            share = 100 * total[name] / due if due else 0
            amount = self.money(total[name])
            if total[name]:
                wide = share >= 9
                bar.append(
                    f'<div class="{name}{"" if wide else " tiny"}" style="flex-grow:{total[name]}; flex-basis:0" '
                    f'title="{label}: {amount} ({share:.0f}%)">{f"{share:.0f}%" if wide else ""}</div>'
                )
            legend.append(f'<li><i class="{name}"></i>{label} <span class="soft">{amount}</span></li>')
        finished = words.count(total["finished_jobs"], "finished job")
        warnings = "".join(f'<p class="warning">{escape(text)}</p>\n' for text in words.warnings(review))
        dates = f" Dates are read like this: {escape(review.dates_read_as)}." if review.dates_read_as else ""
        return (
            f"<h1>Finished jobs still to bill</h1>\n"
            f'<p class="soft">Position at the end of {review.as_of.isoformat()}. {finished}, '
            f"{self.money(due)} that should be billed, before tax.{dates}</p>\n"
            f'<section>\n{warnings}<div class="figures">{"".join(figures)}</div>\n'
            f'<div class="bar" role="img" aria-label="Where the money is. The amounts are in the list below.">'
            f'{"".join(bar)}</div>\n<ul class="legend">{"".join(legend)}</ul>\n</section>'
        )

    def figure(self, name: str, extra: str = "") -> str:
        jobs = words.count(len(self.with_amount(name)), "job")
        return (
            f'<div class="figure {extra}"><span class="soft">{words.BUCKETS[name]}</span>'
            f'<b>{self.money(self.totals[name])}</b><span class="soft small">{jobs}</span></div>'
        )

    def ready(self) -> str:
        jobs = self.with_amount("ready")
        if not jobs:
            return self.section("Ready to bill", "No job has an amount ready to bill.", "")
        lead = "Finished, not billed, and no rule holds them back. Read the notes before you send a bill."
        fresh = [job for job in jobs if not job.billed and not job.in_draft]
        rest = [job for job in jobs if job.billed or job.in_draft]
        if not fresh or not rest:
            return self.section("Ready to bill", lead, self.jobs_table(jobs, "ready", "Ready to bill", "notes"))
        body = (
            f"<h3>Nothing billed yet</h3>\n{self.jobs_table(fresh, 'ready', 'Ready to bill', 'notes')}\n"
            f"<h3>What is left after an invoice or a draft</h3>\n"
            f"{self.jobs_table(rest, 'ready', 'Ready to bill', 'notes')}"
        )
        return self.section("Ready to bill", lead, body)

    def check_first(self) -> str:
        jobs = self.with_amount("check_first")
        lead = "Not billed yet, and a question needs an answer before anyone sends a bill."
        return jobs and self.section(
            "Check first", lead, self.jobs_table(jobs, "check_first", "Open amount", "holding")
        )

    def in_draft(self) -> str:
        jobs = self.with_amount("in_draft")
        lead = "An invoice exists but is not posted, so this is not billed yet."
        return jobs and self.section("In draft", lead, self.jobs_table(jobs, "in_draft", "In draft", "all"))

    def waiting(self) -> str:
        jobs = self.with_amount("waiting")
        days = words.count(self.review.grace_days, "day")
        lead = f"Finished fewer than {days} before the cut-off. No action yet."
        return jobs and self.section("Waiting", lead, self.jobs_table(jobs, "waiting", "Waiting", "notes"))

    def above_price(self) -> str:
        jobs = [job for job in self.review.jobs if job.billed_above_price or job.draft_above_price]
        if not jobs:
            return ""
        rows = [
            [
                escape(words.job_name(job.firm, job.job)),
                escape(job.customer),
                self.money(job.should_be_billed),
                self.money(job.net_posted),
                self.money(job.billed_above_price) if job.billed_above_price else "",
                self.money(job.draft_above_price) if job.draft_above_price else "",
                self.reasons(job, [c for c in job.reasons if c in ABOVE]),
            ]
            for job in sorted(jobs, key=lambda job: -(job.billed_above_price + job.draft_above_price))
        ]
        heads = [("Job", ""), ("Customer", ""), ("Should be billed", "n"), ("Posted so far", "n")]
        heads += [("Above price", "n"), ("Draft above price", "n"), ("Why", "")]
        lead = "More is billed, or would be once the draft is posted, than the price."
        return self.section("Billed above price", lead, self.table(heads, rows))

    def other_questions(self) -> str:
        """Jobs with nothing left open that still raise a question."""
        rows = []
        for job in self.review.jobs:
            codes = [c for c in job.reasons if c in HOLDING or c in ("ZERO_PRICE", "LOOSE_CREDIT")]
            if "IN_DRAFT" in job.reasons and not job.draft_above_price:
                codes.append("IN_DRAFT")  # a draft credit, for example: it changes what is billed
            if codes and not job.open and not job.in_draft:
                name = escape(words.job_name(job.firm, job.job))
                rows.append([name, escape(job.customer), self.money(job.billed), self.reasons(job, codes)])
        lead = "Nothing is left open on these jobs, but something about them needs a look."
        heads = [("Job", ""), ("Customer", ""), ("Billed", "n"), ("Why", "")]
        return rows and self.section("Other questions", lead, self.table(heads, rows))

    def loose_customers(self) -> str:
        rows = [
            [
                escape(words.job_name(customer.firm, customer.customer)),
                self.money(customer.open),
                self.money(customer.could_cover),
                self.money(customer.at_least),
            ]
            for customer in self.review.customers
        ]
        heads = [("Customer", ""), ("Open on finished jobs", "n"), ("Could be settled by it", "n")]
        heads += [("At least this much is unbilled", "n")]
        lead = (
            "Some money on invoices or credits may settle what looks open on these customers' jobs, "
            "but the files do not say which job. Even if all of it does, the last column is still unbilled."
        )
        return rows and self.section("How much is certain", lead, self.table(heads, rows))

    def problems(self) -> str:
        rows = [
            [
                f"{problem.file}, row {problem.row}",
                "counted" if problem.used else "not used",
                escape(words.PROBLEMS[problem.code])
                + (f' <span class="soft">({escape(problem.text)})</span>' if problem.text else ""),
                escape(problem.invoice),
                escape(words.job_name(problem.firm, problem.job)) if problem.job else "",
                escape(problem.customer),
                "" if problem.amount is None else self.money(problem.amount),
            ]
            for problem in self.review.problems
            if problem.code != "INVOICE_HAS_PROBLEM"
        ]
        heads = [("Row", "keep"), ("Money", "keep"), ("Why", ""), ("Invoice", ""), ("Job", ""), ("Customer", "")]
        heads += [("Amount", "n")]
        lead = (
            "Rows that could not be used, and counted rows that need a look. "
            "A row that could not be used may be the bill for a job listed above."
        )
        body = self.table(heads, rows)
        held = len(self.review.problems) - len(rows)
        if held:
            lines = words.count(held, "good line")
            body += f'<p class="soft small">{lines} on invoices held back above: see problems.csv.</p>'
        return rows and self.section("Rows to look at", lead, body)

    def controls(self) -> str:
        money = self.review.invoice_money
        rows = [[label, self.money(money[key])] for key, label in words.MONEY.items()]
        foot = ["Invoice money read from the file", self.money(money["read"])]
        body = self.table([("Invoice money", ""), ("Amount", "n")], rows, foot)
        if money["unreadable_rows"]:
            text = words.count(money["unreadable_rows"], "invoice row")
            body += f'<p class="soft small">{text} had no total that could be read, so it is not in this sum.</p>'
        labels = ("read", "used", "duplicates", "problems", "after_cut_off")
        rows = [[name] + [str(found[key]) for key in labels] for name, found in self.review.rows.items()]
        heads = [("File", ""), ("Rows read", "n"), ("Used", "n"), ("Duplicates dropped", "n")]
        heads += [("Problems", "n"), ("After the cut-off", "n")]
        body += self.table(heads, rows)
        if self.review.checks_not_run:
            items = "".join(f"<li>{escape(text)}</li>" for text in self.review.checks_not_run)
            body += f"<h2 style='margin-top:20px'>Not checked and not read</h2><ul>{items}</ul>"
        body += (
            f'<p class="small">{words.count(self.review.unfinished_jobs, "listed job")} not finished at the cut-off '
            "and not reviewed. Invoice states, prices, purchase orders and sign-offs are as exported.</p>"
        )
        lead = (
            "Every invoice dollar and every row read is counted in exactly one place. "
            "That does not show that each is on the right job."
        )
        return self.section("Control totals", lead, body)

    def every_job(self) -> str:
        columns = ("should_be_billed", "billed", "in_draft", "waiting", "check_first", "ready", "billed_above_price")
        rows = [
            [escape(words.job_name(job.firm, job.job)), escape(job.customer)]
            + [self.money(getattr(job, name)) if getattr(job, name) else "" for name in columns]
            for job in self.review.jobs
        ]
        heads = [("Job", ""), ("Customer", ""), ("Should be billed", "n"), ("Billed", "n"), ("In draft", "n")]
        heads += [("Waiting", "n"), ("Check first", "n"), ("Ready", "n"), ("Above price", "n")]
        foot = ["Total", ""] + [self.money(self.totals[name]) for name in columns]
        return (
            f"<section><details><summary>Every finished job ({len(rows)})</summary>\n"
            f"{self.table(heads, rows, foot)}\n</details></section>"
        )


ABOVE = ("BILLED_ABOVE_PRICE", "NO_CHARGE_BILLED", "DRAFT_ABOVE_PRICE")
