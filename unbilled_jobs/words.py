"""The plain-language text behind each code in docs/RULES.md, and the warnings."""

from __future__ import annotations

from collections import Counter

REASONS = {
    "PO_MISSING": "A purchase order is needed and none is on file.",
    "SIGNOFF_MISSING": "The customer has not signed off the work.",
    "CREDITED": "A credit was given. Was the price cut, or should the amount be billed again?",
    "DEPOSIT_NOT_FOUND": "More deposit was taken off than the invoices show as billed. Was it booked as a payment?",
    "VOID_NOT_REPLACED": "An invoice was voided and not fully replaced.",
    "PROBLEM_INVOICE": "An invoice row that could not be used may be for this job.",
    "CUSTOMER_DIFFERS": "An invoice has this job's number but another customer's name, or the other way round.",
    "UNLINKED_INVOICE": "This customer has an invoice with no job number. It may be for this job.",
    "SIMILAR_NUMBER": "An invoice has a job number that looks like this one but is not the same.",
    "BILLED_ELSEWHERE": (
        "More than the price is billed, or in draft, on another job of this customer. Part of it may be for this job."
    ),
    "LOOSE_CREDIT": (
        "This customer has a credit with no listed job. Part of what looks billed may have been given back."
    ),
    "UNLISTED_JOB": "This customer has an invoice for a job number that is not in the jobs file.",
    "PART_BILLED": "Part of the price is billed. Is the rest still to come, held back, or was the price lowered?",
    "IN_DRAFT": "A draft invoice exists.",
    "DATED_LATER": "The invoice is dated after the cut-off, so it counts as a draft.",
    "BILLED_ABOVE_PRICE": (
        "More is billed than the price: billed twice, a deposit never taken off, or extra work?"
    ),
    "NO_CHARGE_BILLED": "A no-charge job was billed.",
    "DRAFT_ABOVE_PRICE": "Posting the draft as it stands would bill more than the price.",
    "ZERO_PRICE": "The price is zero. Is the job free, or was the price never entered?",
    "WAITING": "Finished only a few days ago, so the invoice may still be on its way.",
}

PROBLEMS = {
    "WRONG_CELL_COUNT": "The row has more or fewer cells than the header.",
    "MISSING_ID": "A number that identifies the row is blank.",
    "DUPLICATE_DROPPED": "Exact copy of another row. The first one was kept.",
    "CONFLICTING_DUPLICATE": "Two rows have the same number but different content.",
    "MISSING_CUSTOMER": "The customer is blank.",
    "BAD_DATE": "A date is missing or cannot be read.",
    "BAD_KIND": "The kind is not billable or no_charge.",
    "BAD_STATUS": "The status is not posted, draft or void.",
    "BAD_TYPE": "The line type is not one the tool knows.",
    "BAD_AMOUNT": "An amount is missing or cannot be read.",
    "BAD_SIGN": "The amount has the wrong sign for its line type.",
    "NO_INVOICE": "The line belongs to an invoice that is not in the files.",
    "LINE_HAS_PROBLEM": "One of the invoice's lines cannot be used, so the whole invoice is held back.",
    "JOB_CONFLICT": "The invoice and one of its lines name different jobs.",
    "NOT_TIED": "The lines do not add up to the invoice total.",
    "TAX_DIFFERS": "The tax column and the tax lines of the invoice do not show the same tax.",
    "INVOICE_HAS_PROBLEM": "The line is fine, but its invoice is held back.",
    "NO_JOB_NUMBER": "Invoiced with no job number.",
    "JOB_NOT_LISTED": "Invoiced for a job that is not listed.",
    "CUSTOMER_DIFFERS": (
        "The invoice is made out to a different customer from the job's. "
        "If both names mean the same customer, say so in the mapping file."
    ),
}

BUCKETS = {
    "ready": "Ready to bill",
    "check_first": "Check first",
    "waiting": "Waiting",
    "in_draft": "In draft",
    "billed": "Billed",
}

MONEY = {
    "finished_jobs": "Posted, for finished jobs",
    "unfinished_jobs": "Posted, for jobs not finished yet",
    "unlisted_jobs": "Posted, for jobs not listed",
    "no_job_number": "Posted, with no job number",
    "tax": "Tax on posted invoices",
    "draft": "Draft invoices",
    "void": "Void invoices",
    "problem": "Invoices held back because of a problem",
    "duplicate": "Duplicate rows dropped",
    "after_cut_off": "Recorded after the cut-off",
}


def money(cents: int | None, symbol: str) -> str:
    if cents is None:
        return "unknown"
    return f"{'-' if cents < 0 else ''}{symbol}{abs(cents) // 100:,}.{abs(cents) % 100:02d}"


def plain(cents: int | None) -> str:
    """An amount for a spreadsheet cell."""
    if cents is None:
        return ""
    return f"{'-' if cents < 0 else ''}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def count(number: int, one: str, many: str | None = None) -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


def job_name(firm: str, job: str) -> str:
    return f"{firm} {job}" if firm else job


def numbers(invoices: list) -> str:
    """Invoice numbers behind a reason. A customer can have hundreds, so only the first ten are shown."""
    more = len(invoices) - 10
    return ", ".join(invoices[:10]) + (f" and {more} more" if more > 0 else "")


def visible(text: str) -> str:
    """Text from the input without characters that could move the cursor or clear the screen."""
    return "".join(letter if letter.isprintable() else " " for letter in text)


def warnings(review) -> list:
    """What to know before trusting the figures. Shown above everything else."""
    found = []
    bad = {name: rows["problems"] for name, rows in review.rows.items()}
    many = [name for name, rows in review.rows.items() if bad[name] * 10 > rows["read"]]
    if many:
        shares = " and ".join(f"{bad[name]} of {count(review.rows[name]['read'], name[:-1] + ' row')}" for name in many)
        passed_on = ("INVOICE_HAS_PROBLEM", "LINE_HAS_PROBLEM", "DUPLICATE_DROPPED")
        own = [problem for problem in review.problems if not problem.used and problem.code not in passed_on]
        text = f"Do not rely on these figures yet: {shares} could not be used."
        if own:
            rows = {(problem.code, problem.file, problem.row): None for problem in own}  # a row can have a reason twice
            code, times = Counter(code for code, _, _ in rows).most_common(1)[0]
            example = next(problem for problem in own if problem.code == code)
            detail = f" ({example.text})" if example.text else ""
            text += f" Most common reason, {count(times, 'row')}: {PROBLEMS[code]} For example {example.file} row"
            text += f" {example.row}{detail}. Fix the file or the mapping file and run again."
        found.append(text)
    elif bad["jobs"]:
        verb = "is" if bad["jobs"] == 1 else "are"
        found.append(f"{count(bad['jobs'], 'job row')} could not be used and {verb} not in these figures.")
    if review.swallowed:
        text = f"Rows may be missing: a cell in {numbers(review.swallowed)} looks like it holds other rows."
        found.append(text + " Check the file for a quote mark that is not closed.")
    if not review.jobs and not bad["jobs"]:
        found.append("No job in the file was finished by this date.")
    if review.tax_unknown and review.rows["invoices"]["used"]:
        text = "The files do not show sales tax, so invoice totals were taken as before tax."
        found.append(text + " If they include tax, jobs look more billed than they are.")
    repeated = sum(1 for p in review.problems if p.file == "invoices" and "DUPLICATE" in p.code)
    if repeated and "lines" not in review.rows:
        text = f"{count(repeated, 'invoice row')} repeated an invoice number and {'was' if repeated == 1 else 'were'}"
        found.append(text + " not used. If your export has one row per invoice line, this run is not reliable.")
    money = review.invoice_money
    posted = sum(money[key] for key in ("finished_jobs", "unfinished_jobs", "unlisted_jobs", "no_job_number"))
    if 0 < posted < 4 * money["unlisted_jobs"]:
        text = "More than a quarter of the posted invoice money is for job numbers that are not in the jobs file."
        found.append(text + " Check that both files write job numbers the same way.")
    later = [job for job in review.jobs if job.to_bill and job.invoiced_later]
    if later:
        text = f"{count(len(later), 'job')} below {'has' if len(later) == 1 else 'have'} an invoice that was recorded"
        found.append(text + " after the cut-off. Run again with today's date before you send a bill.")
    if review.later_without_job:
        many = len(review.later_without_job) > 1
        text = f"{'Invoices' if many else 'An invoice'} recorded after the cut-off {'name' if many else 'names'} no job: "
        text += numbers([f"{invoice} ({job_name(firm, customer)})" for firm, customer, invoice in review.later_without_job])
        found.append(text + f". {'They' if many else 'It'} may be for a job below. Check before you send a bill.")
    return found


def later_invoices(job) -> str:
    """The remark of rule 2.1, or nothing."""
    if not (job.to_bill and job.invoiced_later):
        return ""
    many = len(job.invoiced_later) > 1
    which = f"Invoice{'s' if many else ''} {numbers(job.invoiced_later)} for it"
    return f"{which} {'were' if many else 'was'} recorded after the cut-off."
