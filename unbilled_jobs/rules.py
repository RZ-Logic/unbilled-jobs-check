"""The rules from docs/RULES.md. Numbers in comments are rule numbers on that page.

No files are read or written here, and nothing is guessed: what the rules cannot
settle becomes a reason or a problem for a person to look at.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date

from .reader import LINE_TYPES, NO, YES, Data, Row, name_key

FILE_ORDER = ("jobs", "invoices", "lines")
HOLDING = {
    "PO_MISSING",
    "SIGNOFF_MISSING",
    "CREDITED",
    "DEPOSIT_NOT_FOUND",
    "VOID_NOT_REPLACED",
    "PROBLEM_INVOICE",
    "CUSTOMER_DIFFERS",
    "UNLINKED_INVOICE",
    "SIMILAR_NUMBER",
    "BILLED_ELSEWHERE",
}
MONEY_KEYS = (
    "finished_jobs",
    "unfinished_jobs",
    "unlisted_jobs",
    "no_job_number",
    "tax",
    "draft",
    "void",
    "problem",
    "duplicate",
    "after_cut_off",
)


class ControlError(Exception):
    """A control total does not agree, so the result must not be used."""


@dataclass
class Job:
    row: Row
    firm: str
    number: str
    customer: str
    finished: date | None
    no_charge: bool = False
    price: int | None = None

    @property
    def due(self) -> int:
        return 0 if self.no_charge else self.price

    @property
    def key(self) -> tuple:
        return self.firm, self.number

    @property
    def customer_key(self) -> tuple:
        return self.firm, name_key(self.customer)


@dataclass
class Line:
    row: Row
    job: str
    type: str
    amount: int | None


@dataclass
class Invoice:
    firm: str
    number: str
    rows: list
    lines: list = field(default_factory=list)
    state: str = ""  # posted, draft or void, after rule 2.4
    dated_later: bool = False
    held: bool = False
    total: int | None = None

    @property
    def job(self) -> str:
        return self.rows[0].get("job")

    @property
    def customer(self) -> str:
        return self.rows[0].get("customer")

    @property
    def customer_keys(self) -> set:
        return {(self.firm, name_key(row.get("customer"))) for row in self.rows if row.get("customer")}


@dataclass
class Problem:
    file: str
    row: int
    code: str
    used: bool
    firm: str
    invoice: str
    job: str
    customer: str
    amount: int | None
    text: str = ""


@dataclass
class JobResult:
    firm: str
    job: str
    customer: str
    finished: date
    days: int
    no_charge: bool
    price: int | None
    should_be_billed: int
    net_posted: int = 0
    billed: int = 0
    in_draft: int = 0
    waiting: int = 0
    check_first: int = 0
    ready: int = 0
    billed_above_price: int = 0
    draft_above_price: int = 0
    reasons: dict = field(default_factory=dict)  # code -> invoice numbers behind it
    invoices: list = field(default_factory=list)  # (number, state)
    invoiced_later: list = field(default_factory=list)  # invoice numbers recorded after the cut-off

    @property
    def open(self) -> int:
        return self.waiting + self.check_first + self.ready

    @property
    def to_bill(self) -> int:
        """Everything that is not billed yet: open or in draft."""
        return self.should_be_billed - self.billed


@dataclass
class CustomerResult:
    firm: str
    customer: str
    open: int
    could_cover: int | None
    at_least: int


@dataclass
class Review:
    as_of: date
    grace_days: int
    jobs: list
    customers: list
    problems: list
    invoice_money: dict
    rows: dict
    unfinished_jobs: int
    checks_not_run: list
    has_firms: bool
    tax_unknown: bool  # no lines and no tax column, so tax may be counted as billed work
    swallowed: list  # rows with a cell that looks like it holds other rows
    dates_read_as: str = ""  # an example, if the dates are not written year first
    later_without_job: list = field(default_factory=list)  # (firm, customer, invoice): the warning of rule 2.1


def short_form(text: str) -> str:
    """Two job numbers with the same short form are similar: a question, never a match (rule 1)."""
    text = re.sub(r"\.00?$", "", text.casefold())
    text = "".join(letter for letter in text if letter.isalnum())
    return re.sub(r"(?<![0-9])0+(?=[0-9])", "", text)


def review(data: Data, as_of: date, grace_days: int = 3) -> Review:
    return _Run(data, as_of, grace_days).result()


class _Run:
    def __init__(self, data: Data, as_of: date, grace_days: int):
        self.data = data
        self.as_of = as_of
        self.grace_days = grace_days
        self.formats = data.formats
        self.has_firms = "firm" in data.jobs.columns
        self.status = {}  # (file, row number) -> used, duplicate, problem or after_cut_off
        self.problems = []
        self.own_problem = set()  # rows with a problem that is not inherited
        self.jobs = {}  # usable jobs by key, finished or not
        self.invoices = []
        self.stray_lines = []  # lines with no invoice to belong to
        self.unreadable_rows = []  # wrong shape or blank firm: any cell may be the job number or the customer

    def result(self) -> Review:
        self.read_jobs()
        self.read_invoices()
        self.read_lines()
        for invoice in self.invoices:
            self.check_invoice(invoice)
        self.tie_money_to_jobs()
        self.find_what_problems_touch()
        results = {key: self.measure(job) for key, job in self.finished.items()}
        self.find_money_above_price(results)
        self.find_later_invoices(results)
        results = [self.place_open_amount(job, results[key]) for key, job in self.finished.items()]
        results.sort(key=lambda result: (name_key(result.firm), result.job))
        self.problems.sort(key=lambda p: (FILE_ORDER.index(p.file), p.row, p.code))
        return Review(
            as_of=self.as_of,
            grace_days=self.grace_days,
            jobs=results,
            customers=self.loose_customers(results),
            problems=self.problems,
            invoice_money=self.control_money(),
            rows=self.control_rows(),
            unfinished_jobs=len(self.jobs) - len(self.finished),
            checks_not_run=self.checks_not_run(),
            has_firms=self.has_firms,
            tax_unknown=self.data.lines is None and "tax" not in self.data.invoices.columns,
            swallowed=self.swallowed(),
            dates_read_as=self.date_example(),
            later_without_job=self.later_without_job(results),
        )

    # Rows: which count, which cannot be used (rules 2 and 3)

    def report(self, row: Row, code: str, text: str = "", used: bool = False, **known) -> None:
        amount_column = {"jobs": "price", "invoices": "total", "lines": "amount"}[row.file]
        amount = known.get("amount", self.formats.cents(row.get(amount_column)))
        self.problems.append(
            Problem(
                file=row.file,
                row=row.number,
                code=code,
                used=used,
                firm=row.get("firm"),
                invoice=row.get("invoice"),
                job=known.get("job", row.get("job")),
                customer=known.get("customer", row.get("customer")),
                amount=amount,
                text=text,
            )
        )
        if not used:
            self.status[row.file, row.number] = "duplicate" if code == "DUPLICATE_DROPPED" else "problem"

    def bad(self, row: Row, code: str, text: str = "") -> None:
        self.own_problem.add((row.file, row.number))
        self.report(row, code, text)

    def not_a_date(self, row: Row, column: str) -> None:
        like = self.formats.show(date(2026, 11, 23))
        self.bad(row, "BAD_DATE", f"{column}: {row.get(column) or 'blank'}, expected like {like}")

    def date_example(self) -> str:
        if self.formats.date_format.startswith("%Y"):
            return ""
        jobs = sorted(self.finished.values(), key=lambda job: job.finished.day > 12)  # where a mix-up can show
        job = jobs[0] if jobs else None
        return f"{job.row.get('finished')} is {job.finished.day} {job.finished:%B %Y}" if job else ""

    def swallowed(self) -> list:
        """A quote mark that is never closed hides the rows after it inside one cell, where no control total sees them."""
        return [
            f"{table.name} row {row.number}"
            for table in (self.data.jobs, self.data.invoices, self.data.lines)
            for row in (table.rows if table else ())
            if any(line.count(",") >= max(len(row.raw) - 2, 2) for cell in row.raw for line in cell.splitlines()[1:])
        ]

    def recorded_late(self, row: Row) -> bool:
        """Rules 2.1 and 2.2."""
        recorded = self.formats.date(row.get("recorded"))
        return recorded is not None and recorded > self.as_of

    def usable_shape(self, row: Row) -> bool:
        """Rules 3.1 and the firm part of 3.2."""
        if not row.good_shape:
            self.bad(row, "WRONG_CELL_COUNT", " | ".join(cell for cell in row.raw if cell))
        elif self.has_firms and not row.get("firm"):
            self.bad(row, "MISSING_ID", "firm is blank")
        else:
            return True
        self.unreadable_rows.append(row)
        return False

    def drop_duplicates(self, rows: list) -> list:
        """Rule 3.3. Returns the rows to go on with; conflicting rows are reported and stay."""
        if len(rows) == 1:
            return rows
        first, *others = rows
        if all(row.cells == first.cells for row in others):
            for row in others:
                self.report(row, "DUPLICATE_DROPPED", f"same as row {first.number}")
            return [first]
        for row in rows:
            same = first if row is not first else rows[1]
            self.bad(row, "CONFLICTING_DUPLICATE", f"{len(rows)} rows have this number, see also row {same.number}")
        return rows

    def read_jobs(self) -> None:
        groups = defaultdict(list)
        for row in self.data.jobs.rows:
            if row.good_shape and self.recorded_late(row):
                self.status["jobs", row.number] = "after_cut_off"
            elif not self.usable_shape(row):
                continue
            elif not row.get("job"):
                self.bad(row, "MISSING_ID", "job number is blank")
            else:
                groups[row.get("firm"), row.get("job")].append(row)
        for rows in groups.values():
            kept = self.drop_duplicates(rows)
            if len(kept) == 1:
                self.read_job(kept[0])
        self.finished = {
            key: job for key, job in self.jobs.items() if job.finished and job.finished <= self.as_of
        }
        self.by_short_form = defaultdict(list)
        for job in self.finished.values():
            self.by_short_form[job.firm, short_form(job.number)].append(job)

    def similar_jobs(self, firm: str, text: str) -> list:
        """Finished jobs whose number is similar to a number that is not listed (rule 1)."""
        if not text or (firm, text) in self.jobs:
            return []
        forms = {short_form(part) for part in [text, *re.split(r"[\s,;/&+]+", text)]} - {""}
        return [job for form in sorted(forms) for job in self.by_short_form.get((firm, form), ())]

    def read_job(self, row: Row) -> None:
        """Rule 3.4."""
        finished = self.formats.date(row.get("finished"))
        if not row.get("customer"):
            self.bad(row, "MISSING_CUSTOMER")
        if row.get("finished") and not finished:
            self.not_a_date(row, "finished")
        if "recorded" in row.cells and (row.get("finished") or row.get("recorded")):
            if not self.formats.date(row.get("recorded")):
                self.not_a_date(row, "recorded")
        job = Job(row, row.get("firm"), row.get("job"), row.get("customer"), finished)
        if finished and finished <= self.as_of:
            kind = row.get("kind").casefold()
            job.no_charge = kind == "no_charge"
            job.price = self.formats.cents(row.get("price"))
            if kind not in ("", "billable", "no_charge"):
                self.bad(row, "BAD_KIND", f"kind: {row.get('kind')}")
            elif not job.no_charge and (job.price is None or job.price < 0):
                self.bad(row, "BAD_AMOUNT", f"price: {row.get('price') or 'blank'}")
        if ("jobs", row.number) not in self.own_problem:
            self.status["jobs", row.number] = "used"
            self.jobs[job.key] = job

    def read_invoices(self) -> None:
        groups = defaultdict(list)
        self.late_invoices = set()
        for row in self.data.invoices.rows:
            key = row.get("firm"), row.get("invoice")
            if row.good_shape and self.recorded_late(row):
                self.status["invoices", row.number] = "after_cut_off"
                self.late_invoices.add(key)
            elif not self.usable_shape(row):
                continue
            elif not row.get("invoice"):
                self.bad(row, "MISSING_ID", "invoice number is blank")
                self.invoices.append(Invoice(row.get("firm"), "", [row], held=True))
            else:
                groups[key].append(row)
        self.by_number = {}
        for (firm, number), rows in groups.items():
            invoice = Invoice(firm, number, self.drop_duplicates(rows))
            self.by_number[firm, number] = invoice
            self.invoices.append(invoice)
            if len(invoice.rows) == 1:
                self.read_invoice(invoice)
            else:
                invoice.held = True

    def read_invoice(self, invoice: Invoice) -> None:
        """Rules 2.4 and 3.5."""
        row = invoice.rows[0]
        if not row.get("customer"):
            self.bad(row, "MISSING_CUSTOMER")
        dated = self.formats.date(row.get("date"))
        if not dated:
            self.not_a_date(row, "date")
        if "recorded" in row.cells and not self.formats.date(row.get("recorded")):
            self.not_a_date(row, "recorded")
        invoice.state = row.get("status").casefold()
        if invoice.state not in ("posted", "draft", "void"):
            self.bad(row, "BAD_STATUS", f"status: {row.get('status') or 'blank'}")
        invoice.total = self.formats.cents(row.get("total"))
        if invoice.state != "void":
            if invoice.total is None:
                self.bad(row, "BAD_AMOUNT", f"total: {row.get('total') or 'blank'}")
            if self.data.lines is None and "tax" in row.cells and self.formats.cents(row.get("tax")) is None:
                self.bad(row, "BAD_AMOUNT", f"tax: {row.get('tax') or 'blank'}")
        invoice.held = ("invoices", row.number) in self.own_problem
        if invoice.state == "posted" and dated and dated > self.as_of:
            invoice.state, invoice.dated_later = "draft", True

    def read_lines(self) -> None:
        if self.data.lines is None:
            self.one_line_per_invoice()
            return
        groups = defaultdict(list)
        for row in self.data.lines.rows:
            key = row.get("firm"), row.get("invoice")
            if not self.usable_shape(row):
                continue
            if not row.get("invoice"):
                self.bad(row, "MISSING_ID", "invoice number is blank")
                self.stray_lines.append(self.read_line(row, check=False))
            elif key not in self.by_number and key in self.late_invoices:
                self.status["lines", row.number] = "after_cut_off"
            else:
                groups[key].append(row)
        for key, rows in groups.items():
            invoice = self.by_number.get(key)
            if invoice and invoice.state == "void" and not invoice.held:  # rule 3.8
                for row in rows:
                    self.status["lines", row.number] = "used"
                    invoice.lines.append(self.read_line(row, check=False))
                continue
            numbered = defaultdict(list)
            for row in rows:
                numbered[row.get("line") or row.number].append(row)
            for same_number in numbered.values():
                for row in self.drop_duplicates(same_number):
                    line = self.read_line(row, check=True)
                    if invoice:
                        invoice.lines.append(line)
                    else:
                        self.bad(row, "NO_INVOICE", f"invoice {row.get('invoice')} is not in the invoices file")
                        self.stray_lines.append(line)

    def read_line(self, row: Row, check: bool) -> Line:
        """Rule 3.6."""
        line = Line(row, row.get("job"), row.get("type").casefold(), self.formats.cents(row.get("amount")))
        if check:
            if line.type not in LINE_TYPES:
                self.bad(row, "BAD_TYPE", f"type: {row.get('type') or 'blank'}")
            if line.amount is None:
                self.bad(row, "BAD_AMOUNT", f"amount: {row.get('amount') or 'blank'}")
            elif line.type in ("work", "deposit") and line.amount < 0:
                self.bad(row, "BAD_SIGN", f"{line.type} below zero")
            elif line.type in ("deposit_applied", "credit") and line.amount > 0:
                self.bad(row, "BAD_SIGN", f"{line.type} above zero")
        return line

    def one_line_per_invoice(self) -> None:
        """Rule 4.3."""
        for invoice in self.invoices:
            row = invoice.rows[0]
            if invoice.held or invoice.state == "void":
                continue
            tax = self.formats.cents(row.get("tax")) if "tax" in row.cells else 0
            amount = invoice.total - tax
            invoice.lines = [
                Line(row, "", "credit" if amount < 0 else "work", amount),
                Line(row, "", "tax", tax),
            ]

    def add_tax_from_row(self, invoice: Invoice) -> None:
        """Rule 3.7: lines that leave out exactly the tax that the invoice row shows."""
        row = invoice.rows[0]
        tax, total = self.formats.cents(row.get("tax")), self.formats.cents(row.get("total"))
        amounts = [line.amount for line in invoice.lines]
        if not amounts or len(invoice.rows) > 1 or None in (tax, total, *amounts):
            return
        if tax and sum(amounts) + tax == total and not any(line.type == "tax" for line in invoice.lines):
            invoice.lines.append(Line(row, "", "tax", tax))

    def check_invoice(self, invoice: Invoice) -> None:
        """Rule 3.7: an invoice is used whole or not at all."""
        if self.data.lines:
            self.add_tax_from_row(invoice)
        broken = [line for line in invoice.lines if (line.row.file, line.row.number) in self.own_problem]
        header = invoice.rows[0]
        if not invoice.held and broken:
            invoice.held = True
            rows = ", ".join(str(line.row.number) for line in broken)
            self.report(header, "LINE_HAS_PROBLEM", f"see lines file, row {rows}")
        elif not invoice.held and invoice.state != "void":
            others = {line.job for line in invoice.lines if line.type != "tax" and line.job}
            if invoice.job and others - {invoice.job}:
                invoice.held = True
                named = ", ".join(sorted(others - {invoice.job}))
                self.report(header, "JOB_CONFLICT", f"invoice says job {invoice.job}, a line says {named}")
            added = sum(line.amount for line in invoice.lines)
            tax = self.formats.cents(header.get("tax"))
            tax_in_lines = sum(line.amount for line in invoice.lines if line.type == "tax")
            if added != invoice.total:
                invoice.held = True
                self.report(header, "NOT_TIED", f"lines add up to {added / 100:.2f}")
            elif tax is not None and tax != tax_in_lines:
                invoice.held = True
                self.report(header, "TAX_DIFFERS", f"tax column {tax / 100:.2f}, tax lines {tax_in_lines / 100:.2f}")
        if not invoice.held:
            self.status["invoices", header.number] = "used"
        for line in invoice.lines:
            if line.row.file != "lines" or line in broken:
                continue
            if invoice.held:
                self.report(line.row, "INVOICE_HAS_PROBLEM", f"invoice {invoice.number} is held back")
            else:
                self.status["lines", line.row.number] = "used"

    # Money: which job it belongs to (rule 4)

    def tie_money_to_jobs(self) -> None:
        self.posted = Counter()
        self.draft = Counter()
        self.deposits = Counter()
        self.money = Counter()
        self.always = defaultdict(lambda: defaultdict(set))  # job key -> code -> invoice numbers
        self.if_open = defaultdict(lambda: defaultdict(set))  # customer key -> code -> invoice numbers
        self.credited = defaultdict(set)
        self.credits = Counter()  # job key -> cents given back
        self.similar = defaultdict(set)  # job key -> invoice numbers
        self.loose_credits = defaultdict(set)  # customer key -> invoice numbers
        self.voided = defaultdict(set)
        self.drafted = defaultdict(set)
        self.dated_later = defaultdict(set)
        self.named_by = defaultdict(set)  # job key -> (invoice number, state)
        self.could_cover = Counter()  # customer key -> cents (rule 7.2)
        self.unknown_cover = set()
        self.customers = {job.customer_key for job in self.jobs.values()}
        for invoice in self.invoices:
            if invoice.held:
                continue
            if invoice.state == "void":
                for job in {line.job or invoice.job for line in invoice.lines} | {invoice.job}:
                    self.voided[invoice.firm, job].add(invoice.number)
                    self.named_by[invoice.firm, job].add((invoice.number, "void"))
                continue
            for line in invoice.lines:
                self.place_line(invoice, line)

    def place_line(self, invoice: Invoice, line: Line) -> None:
        posted = invoice.state == "posted"
        if line.type == "tax":  # rule 4.2
            self.money["tax"] += line.amount if posted else 0
            return
        number = line.job or invoice.job  # rule 4.1
        key = invoice.firm, number
        job = self.jobs.get(key)
        made_out_to = invoice.firm, name_key(invoice.customer)
        if not number:
            place, code, note = "no_job_number", "UNLINKED_INVOICE", "NO_JOB_NUMBER"
        elif job is None:
            place, code, note = "unlisted_jobs", "UNLISTED_JOB", "JOB_NOT_LISTED"
        else:
            place = "finished_jobs" if key in self.finished else "unfinished_jobs"
            differs = job.customer_key != made_out_to
            code, note = ("CUSTOMER_DIFFERS", "CUSTOMER_DIFFERS") if differs else (None, None)
            state = "dated later" if invoice.dated_later else invoice.state
            self.named_by[key].add((invoice.number, state))
            self.add_to_job(key, invoice, line)
        if posted:
            self.money[place] += line.amount
        if not code or not line.amount:
            return
        if job:
            self.always[key][code].add(invoice.number)
        self.if_open[made_out_to][code].add(invoice.number)
        if not job and line.amount < 0:
            self.loose_credits[made_out_to].add(invoice.number)
        covers = {made_out_to}
        if code == "UNLISTED_JOB":
            for other in self.similar_jobs(invoice.firm, number):
                self.similar[other.key].add(invoice.number)
                covers.add(other.customer_key)
        for customer in covers:
            self.could_cover[customer] += max(line.amount, 0)
        text = f"job {number} belongs to {job.customer}" if job else ""
        if not job and made_out_to not in self.customers:
            text = "this customer has no job in the jobs file"
        elif not job and line.amount < 0:
            text = "a credit, so one of this customer's jobs may be billed less than shown"
        self.report(
            line.row, note, text, used=True, job=number, customer=invoice.customer, amount=line.amount
        )

    def add_to_job(self, key: tuple, invoice: Invoice, line: Line) -> None:
        (self.posted if invoice.state == "posted" else self.draft)[key] += line.amount
        if line.type in ("deposit", "deposit_applied"):
            self.deposits[key] += line.amount
        if line.type == "credit" and line.amount:
            self.credited[key].add(invoice.number)
            self.credits[key] -= line.amount
        if invoice.state == "draft" and line.amount:
            self.drafted[key].add(invoice.number)
            if invoice.dated_later:
                self.dated_later[key].add(invoice.number)

    # Problems: which jobs they can touch, and how much they could cover (rules 6.2 and 7.2)

    def find_what_problems_touch(self) -> None:
        self.unusable = defaultdict(Counter)  # job key -> invoice number or row -> cents it shows for the job
        for invoice in self.invoices:
            if invoice.held:
                self.touch_by_invoice(invoice)
        for line in self.stray_lines:
            label = line.row.get("invoice") or f"lines row {line.row.number}"
            touched = self.jobs_named(line.row.get("firm"), line.job) if line.type != "tax" else []
            for job in touched:
                self.always[job.key]["PROBLEM_INVOICE"].add(label)
                self.named_by[job.key].add((label, "not used"))
            if touched:
                self.unusable[line.row.get("firm"), line.job][label] += max(line.amount or 0, 0)
            self.add_cover({job.customer_key for job in touched}, [[line.amount]])
        self.find_too_much_for_one_job()
        for row in self.unreadable_rows:
            if row.file == "jobs":
                continue
            names = {name_key(text) for text in row.texts}
            for job in self.finished.values():
                if job.number in row.texts:
                    self.always[job.key]["PROBLEM_INVOICE"].add(f"{row.file} row {row.number}")
                elif name_key(job.customer) in names:
                    self.if_open[job.customer_key]["PROBLEM_INVOICE"].add(f"{row.file} row {row.number}")
                else:
                    continue
                self.unknown_cover.add(job.customer_key)

    def jobs_named(self, firm: str, number: str) -> list:
        """The finished job with this number, or the similar ones if the number is not listed."""
        job = self.finished.get((firm, number))
        return [job] if job else self.similar_jobs(firm, number)

    def find_too_much_for_one_job(self) -> None:
        """Unusable rows with more money than the job has room for may be the bill for another job."""
        for key, shown in self.unusable.items():
            job = self.finished.get(key)
            if not job:
                continue
            unusable = sum(shown.values())
            if unusable and self.posted[key] + max(self.draft[key], 0) + unusable > job.due:
                labels = (label for label, amount in shown.items() if amount)
                self.if_open[job.customer_key]["PROBLEM_INVOICE"].update(labels)

    def shown_for_jobs(self, invoice: Invoice) -> Counter:
        """Job number -> cents that a held-back invoice shows for it, never below zero."""
        shown = Counter()
        if len(invoice.rows) > 1:
            return shown
        if self.data.lines is None:
            total, tax = (self.formats.cents(invoice.rows[0].get(column)) for column in ("total", "tax"))
            shown[invoice.job] = (total or 0) - (tax or 0 if total is not None else 0)
        for line in invoice.lines:
            if line.type != "tax":
                shown[line.job or invoice.job] += line.amount or 0
        return +shown

    def touch_by_invoice(self, invoice: Invoice) -> None:
        header_jobs = {row.get("job") for row in invoice.rows}
        lines = [line for line in invoice.lines if line.type != "tax"]
        named = header_jobs | {line.job for line in lines}
        no_number = not any(named) or (not any(header_jobs) and any(not line.job for line in lines))
        totals = [self.formats.cents(row.get("total")) for row in invoice.rows]
        amounts = [line.amount for line in invoice.lines]
        adds_up = None not in totals + amounts and len(totals) == 1
        adds_up = adds_up and (self.data.lines is None or sum(amounts) == totals[0])
        customers = set(invoice.customer_keys)
        label = invoice.number or f"invoices row {invoice.rows[0].number}"
        for number in named - {""}:
            for job in self.jobs_named(invoice.firm, number):
                self.always[job.key]["PROBLEM_INVOICE"].add(label)
                self.named_by[job.key].add((label, "not used"))
                customers.add(job.customer_key)
        made_out_to = invoice.customer_keys or customers
        owners = {self.jobs[invoice.firm, number].customer_key for number in named if (invoice.firm, number) in self.jobs}
        for customer in customers:
            if not adds_up or (customer in made_out_to and (no_number or owners - {customer})):
                self.if_open[customer]["PROBLEM_INVOICE"].add(label)
        for number, amount in self.shown_for_jobs(invoice).items():
            self.unusable[invoice.firm, number][label] += amount
        self.add_cover(customers, [[self.most_work(row) for row in invoice.rows], amounts])

    def most_work(self, row: Row) -> int | None:
        """Rule 7.2: the total of an invoice row, or more if its tax is below zero. None if that is unknown."""
        total, tax = self.formats.cents(row.get("total")), self.formats.cents(row.get("tax"))
        if tax is None and self.data.lines is None and "tax" in row.cells:
            return None
        return total if total is None else total - min(tax or 0, 0)

    def add_cover(self, customers: set, groups: list) -> None:
        if any(amount is None for group in groups for amount in group):
            self.unknown_cover |= customers
            return
        largest = max(sum(max(amount, 0) for amount in group) for group in groups)
        for customer in customers:
            self.could_cover[customer] += largest

    # Jobs: five buckets and every reason (rules 5 and 6)

    def measure(self, job: Job) -> JobResult:
        key, due = job.key, job.due
        net_posted, net_draft = self.posted[key], self.draft[key]
        billed = min(max(net_posted, 0), due)  # 5.1
        in_draft = min(max(net_draft, 0), due - billed)  # 5.2
        above = max(net_posted - due, 0)  # 5.4
        return JobResult(
            firm=job.firm,
            job=job.number,
            customer=job.customer,
            finished=job.finished,
            days=(self.as_of - job.finished).days,
            no_charge=job.no_charge,
            price=job.price,
            should_be_billed=due,
            net_posted=net_posted,
            billed=billed,
            in_draft=in_draft,
            billed_above_price=above,
            draft_above_price=max(net_posted + net_draft - due - above, 0),  # 5.5
            invoices=sorted(self.named_by[key]),
        )

    def find_money_above_price(self, results: dict) -> None:
        """Billing too much on one job may be the bill for another (rules 6 and 7.2)."""
        for key, job in self.finished.items():
            above = results[key].billed_above_price + results[key].draft_above_price
            if above:
                self.if_open[job.customer_key]["BILLED_ELSEWHERE"].add(f"job {job.number}")
                self.could_cover[job.customer_key] += above

    def find_later_invoices(self, results: dict) -> None:
        """Rule 2.1: a remark, so that a job invoiced since the cut-off is not billed twice."""
        lines = defaultdict(list)  # firm and invoice number -> lines that are not tax
        for row in self.data.lines.rows if self.data.lines else ():
            if row.get("invoice") and row.get("type").casefold() != "tax":
                lines[row.get("firm"), row.get("invoice")].append(row)
        self.late_without_job = []  # (firm, customer, invoice)
        for row in self.data.invoices.rows:
            if self.status["invoices", row.number] != "after_cut_off" or row.get("status").casefold() == "void":
                continue
            firm, label = row.get("firm"), row.get("invoice") or f"invoices row {row.number}"
            its_lines = lines[firm, row.get("invoice")]
            late_lines = [line for line in its_lines if self.status["lines", line.number] == "after_cut_off"]
            for number in {row.get("job"), *(line.get("job") for line in late_lines)}:
                for job in self.jobs_named(firm, number):
                    later = results[job.key].invoiced_later
                    if label not in later:
                        later.append(label)
            no_job = [line for line in its_lines if not line.get("job") and self.formats.cents(line.get("amount")) != 0]
            if not row.get("job") and (no_job or not its_lines) and self.formats.cents(row.get("total")) != 0:
                self.late_without_job.append((firm, row.get("customer"), label))
        for result in results.values():
            result.invoiced_later.sort()

    def later_without_job(self, results: list) -> list:
        """The late invoices of rule 2.1 that name no job, if their customer has a job left to bill."""
        waiting = {(result.firm, name_key(result.customer)) for result in results if result.to_bill}
        return sorted({late for late in self.late_without_job if (late[0], name_key(late[1])) in waiting})

    def place_open_amount(self, job: Job, result: JobResult) -> JobResult:
        due = result.should_be_billed
        open_amount = due - result.billed - result.in_draft  # 5.3
        reasons = self.holding_reasons(job, due - result.billed, open_amount)
        if "CREDITED" in reasons:
            self.could_cover[job.customer_key] += self.credits[job.key]
        if "DEPOSIT_NOT_FOUND" in reasons:
            self.could_cover[job.customer_key] -= self.deposits[job.key]
        if open_amount and reasons:
            result.check_first = open_amount
        elif open_amount and result.days < self.grace_days:
            result.waiting = open_amount
        else:
            result.ready = open_amount
        reasons.update(self.notes(job, result))
        result.reasons = {code: sorted(invoices) for code, invoices in sorted(reasons.items())}
        parts = (result.billed, result.in_draft, result.waiting, result.check_first, result.ready)
        if sum(parts) != due or min(parts) < 0:
            raise ControlError(f"Job {job.number}: the five amounts do not add back to the price.")
        return result

    def holding_reasons(self, job: Job, left_to_post: int, open_amount: int) -> dict:
        key = job.key
        reasons = {code: set(invoices) for code, invoices in self.always[key].items()}
        if left_to_post:
            if not job.no_charge:
                if self.po_check and not (self.says(job, "po_required", NO) or self.says(job, "po_on_file", YES)):
                    reasons["PO_MISSING"] = set()
                if self.signoff_check and not self.says(job, "signed_off", YES):
                    reasons["SIGNOFF_MISSING"] = set()
            if self.credited[key]:
                reasons["CREDITED"] = self.credited[key]
            if self.deposits[key] < 0:
                reasons["DEPOSIT_NOT_FOUND"] = set()
        if open_amount:
            if self.similar[key]:
                reasons["SIMILAR_NUMBER"] = self.similar[key]
            if self.voided[key]:
                reasons["VOID_NOT_REPLACED"] = self.voided[key]
            for code, invoices in self.if_open[job.customer_key].items():
                if code in HOLDING:
                    reasons.setdefault(code, set()).update(invoices)
        return reasons

    def notes(self, job: Job, result: JobResult) -> dict:
        key = job.key
        unlisted = self.if_open[job.customer_key].get("UNLISTED_JOB", set())
        loose = self.loose_credits[job.customer_key]
        found = {
            "UNLISTED_JOB": (result.open and unlisted, unlisted),
            "LOOSE_CREDIT": (result.billed and loose, loose),
            "PART_BILLED": (0 < result.billed < result.should_be_billed, set()),
            "IN_DRAFT": (self.drafted[key], self.drafted[key]),
            "DATED_LATER": (self.dated_later[key], self.dated_later[key]),
            "BILLED_ABOVE_PRICE": (result.billed_above_price and not job.no_charge, set()),
            "NO_CHARGE_BILLED": (result.billed_above_price and job.no_charge, set()),
            "DRAFT_ABOVE_PRICE": (result.draft_above_price, set()),
            "ZERO_PRICE": (not job.no_charge and job.price == 0, set()),
            "WAITING": (result.waiting, set()),
        }
        return {code: invoices for code, (true, invoices) in found.items() if true}

    def says(self, job: Job, column: str, words: set) -> bool:
        return job.row.get(column).casefold() in words

    @property
    def po_check(self) -> bool:
        return {"po_required", "po_on_file"} <= self.data.jobs.columns

    @property
    def signoff_check(self) -> bool:
        return "signed_off" in self.data.jobs.columns

    def checks_not_run(self) -> list:
        columns = self.data.jobs.columns, self.data.invoices.columns
        found = []
        if not self.po_check:
            found.append("Purchase orders: the jobs file does not have both po_required and po_on_file.")
        if not self.signoff_check:
            found.append("Sign-off: the jobs file has no signed_off column.")
        if "kind" not in columns[0]:
            found.append("No-charge jobs: the jobs file has no kind column, so every job counts as billable.")
        if "recorded" not in columns[0] or "recorded" not in columns[1]:
            found.append("Late entries: without recorded dates in both files, late entries cannot be told apart.")
        if self.data.lines and "job" not in self.data.lines.columns:
            found.append("Job numbers on lines: the lines file has no job column, so lines take the invoice's job.")
        if self.data.lines is None:
            found.append("Invoice lines: there is no lines file, so each invoice counts as one line for its job.")
            found.append("Deposits: without a lines file, a deposit that was taken off an invoice cannot be seen.")
            if "tax" not in columns[1]:
                found.append("Sales tax: there is no tax column, so invoice totals were taken as before tax.")
        for table in (self.data.jobs, self.data.invoices, self.data.lines):
            if table and table.not_read:
                found.append(f"Columns of the {table.name} file that were not read: {', '.join(table.not_read)}.")
        return found

    # Customers with loose invoices (rule 7)

    def loose_customers(self, results: list) -> list:
        open_amounts, names = Counter(), {}
        for result in results:
            key = result.firm, name_key(result.customer)
            open_amounts[key] += result.open
            names.setdefault(key, result.customer)
        found = []
        for key, amount in sorted(open_amounts.items(), key=lambda item: (name_key(item[0][0]), item[0][1])):
            unknown = key in self.unknown_cover
            cover = None if unknown else self.could_cover[key]
            if amount and (unknown or cover):
                at_least = 0 if unknown else max(amount - cover, 0)
                found.append(CustomerResult(key[0], names[key], amount, cover, at_least))
        return found

    # Control totals (rule 8)

    def control_money(self) -> dict:
        read, unreadable = 0, 0
        for row in self.data.invoices.rows:
            total = self.formats.cents(row.get("total"))
            if total is None:
                unreadable += 1
                continue
            read += total
            status = self.status["invoices", row.number]
            if status != "used":
                self.money[status] += total
        for invoice in self.invoices:
            if not invoice.held and invoice.state != "posted":
                self.money[invoice.state] += invoice.total or 0
        money = {key: self.money[key] for key in MONEY_KEYS}
        if sum(money.values()) != read:
            raise ControlError("Invoice money read does not equal invoice money placed.")
        return {"read": read, **money, "unreadable_rows": unreadable}

    def control_rows(self) -> dict:
        found = {}
        for table in (self.data.jobs, self.data.invoices, self.data.lines):
            if table is None:
                continue
            count = Counter(self.status.get((table.name, row.number), "lost") for row in table.rows)
            found[table.name] = {
                "read": len(table.rows),
                "used": count["used"],
                "duplicates": count["duplicate"],
                "problems": count["problem"],
                "after_cut_off": count["after_cut_off"],
            }
            if count["lost"]:
                raise ControlError(f"{count['lost']} rows of the {table.name} file are not accounted for.")
        return found
