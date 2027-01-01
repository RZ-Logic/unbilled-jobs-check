"""Things that must hold for any input, tried on random files.

Set RANDOM_SETS to try more: RANDOM_SETS=20000 python -m unittest tests.test_properties
"""

import functools
import os
import random
import re
import tempfile
import unittest
from collections import Counter
from datetime import date

from unbilled_jobs.files import AMOUNTS
from unbilled_jobs.reader import load, name_key
from unbilled_jobs.rules import HOLDING, review

from .helpers import BUCKETS, CUT_OFF
from .random_data import make, save

SETS = int(os.environ.get("RANDOM_SETS", "300"))
FIRST = int(os.environ.get("RANDOM_START", "0"))


def run(files, as_of=CUT_OFF, grace_days=3):
    with tempfile.TemporaryDirectory() as folder:
        save(files, folder)
        return review(load(folder), as_of, grace_days)


@functools.lru_cache(maxsize=None)
def made(seed):
    """The files for a seed and their result, worked out once for all tests."""
    files = make(seed)
    return files, run(files)


def answer(found, later=True):
    """The parts of a result that may not depend on row numbers. later: with the remarks of rule 2.1."""
    without_rows = lambda names: [re.sub(r"row \d+$", "row", name) for name in names]
    jobs = {
        (job.firm.casefold(), job.job): [getattr(job, name) for name in AMOUNTS]
        + [(code, sorted(without_rows(invoices))) for code, invoices in job.reasons.items()]
        + [sorted((name, state) for (_, state), name in zip(job.invoices, without_rows(n for n, _ in job.invoices)))]
        + [sorted(without_rows(job.invoiced_later)) if later else None]
        for job in found.jobs
    }
    names = [(firm.casefold(), name_key(name), *without_rows([number])) for firm, name, number in found.later_without_job]
    customers = [(c.firm.casefold(), name_key(c.customer), c.open, c.could_cover, c.at_least) for c in found.customers]
    return jobs, customers, sorted(names) if later else None


class AnyInput(unittest.TestCase):
    def each(self, check):
        for seed in range(FIRST, FIRST + SETS):
            with self.subTest(seed=seed):
                check(random.Random(seed), *made(seed))

    def test_buckets_add_back_to_the_price(self):
        def check(_rng, _files, found):
            for job in found.jobs:
                parts = [getattr(job, name) for name in BUCKETS]
                self.assertEqual(sum(parts), 0 if job.no_charge else job.price)
                self.assertGreaterEqual(min(parts), 0)
                self.assertLessEqual(sum(1 for part in parts[2:] if part), 1)  # one place for the open amount
                self.assertEqual(job.billed_above_price, max(job.net_posted - job.should_be_billed, 0))
                if HOLDING & set(job.reasons):
                    self.assertEqual((job.ready, job.waiting), (0, 0))
                if job.check_first:
                    self.assertTrue(HOLDING & set(job.reasons))

        self.each(check)

    def test_all_invoice_money_and_all_rows_are_accounted_for(self):
        def check(_rng, files, found):
            money = dict(found.invoice_money)
            read = money.pop("read")
            del money["unreadable_rows"]
            self.assertEqual(sum(money.values()), read)
            for name, rows in found.rows.items():
                made = [row for row in files[name + ".csv"][1:] if any(row)]
                self.assertEqual(rows["read"], len(made))
                self.assertEqual(rows["read"], sum(count for key, count in rows.items() if key != "read"))
                listed = {problem.row for problem in found.problems if problem.file == name and not problem.used}
                self.assertEqual(len(listed), rows["duplicates"] + rows["problems"])

        self.each(check)

    def test_a_past_cut_off_never_uses_later_records(self):
        """Same answer if the rows recorded later are deleted from the files first."""

        def check(_rng, files, found):
            header, *rows = files["invoices.csv"]

            def late(head, row):
                if "recorded" not in head or len(row) != len(head):
                    return False
                return "2026-12-16" < row[head.index("recorded")][:10] < "2026-12-32"

            kept = [row for row in rows if not late(header, row)]
            firm = lambda head, row: row[0].casefold() if head[0] == "firm" else ""
            number = header.index("invoice")  # a line without one cannot be tied to a late invoice without one
            numbers = lambda some: {(firm(header, row), row[number]) for row in some if row[number].strip()}
            whole = [row for row in rows if len(row) == len(header)]
            gone = numbers(row for row in whole if row not in kept) - numbers(row for row in whole if row in kept)
            cut = {"invoices.csv": [header] + kept}
            head, *jobs = files["jobs.csv"]
            cut["jobs.csv"] = [head] + [row for row in jobs if not late(head, row)]
            if "lines.csv" in files:
                top, *lines = files["lines.csv"]
                key = lambda row: (firm(top, row), row[top.index("invoice")])
                cut["lines.csv"] = [top] + [row for row in lines if len(row) != len(top) or key(row) not in gone]
            self.assertEqual(answer(run(cut), later=False), answer(found, later=False))

        self.each(check)

    def test_row_order_does_not_matter(self):
        def check(rng, files, found):
            mixed = {name: [rows[0]] + rng.sample(rows[1:], len(rows) - 1) for name, rows in files.items()}
            again = run(mixed)
            self.assertEqual(answer(again), answer(found))
            self.assertEqual([(job.firm.casefold(), job.job) for job in again.jobs], list(answer(found)[0]))
            self.assertEqual(again.invoice_money, found.invoice_money)

        self.each(check)

    def test_another_firm_changes_nothing(self):
        def check(_rng, files, found):
            if files["jobs.csv"][0][0] == "firm" or any(
                len(row) != len(rows[0]) for rows in files.values() for row in rows
            ):
                return
            both = {
                name: [["firm"] + rows[0]] + [[firm] + row for firm in "AB" for row in rows[1:] if any(row)]
                for name, rows in files.items()
            }
            jobs = answer(run(both))[0]
            for firm in "AB":
                part = {("", number): value for (name, number), value in jobs.items() if name == firm.lower()}
                self.assertEqual(part, answer(found)[0])

        self.each(check)

    def test_an_invoice_that_cannot_be_used_frees_no_job(self):
        """One invoice at a time gets a state, a date or a total that cannot be read. No job may leave check first."""

        def check(rng, files, found):
            held = {(job.firm, job.job) for job in found.jobs if job.check_first}
            header, *rows = files["invoices.csv"]
            for row in rows:
                if not held or len(row) != len(header) or row[header.index("status")].casefold() not in ("posted", "draft"):
                    continue
                spot = header.index(rng.choice(("status", "date", "total")))
                row[spot], kept = "?", row[spot]
                after = run(files)
                row[spot] = kept
                free = {(job.firm, job.job) for job in after.jobs if job.ready or job.waiting}
                self.assertEqual(held & free, set(), f"invoice {row}")

        self.each(check)

    def test_draft_above_price_is_what_posting_would_add(self):
        """Posts every draft and compares what is billed above the price then with what was announced before."""

        def check(_rng, files, found):
            header, *rows = files["invoices.csv"]
            spot = header.index("status")
            posted = [row[:spot] + ["posted"] + row[spot + 1 :] if row[spot:][:1] == ["draft"] else row for row in rows]
            after = {(job.firm, job.job): job for job in run({**files, "invoices.csv": [header, *posted]}).jobs}
            for job in found.jobs:
                then = after[job.firm, job.job]
                if "draft" in dict(map(reversed, then.invoices)) or any(state == "dated later" for _, state in then.invoices):
                    continue  # dated after the cut-off, so it stays a draft
                more = max(then.billed_above_price - job.billed_above_price, 0)
                self.assertEqual(more, job.draft_above_price, job)

        self.each(check)

    def test_random_files_reach_every_reason(self):
        """Guards the tests above: random data that never triggers a rule proves nothing about it."""
        seen = Counter()
        for seed in range(300):
            found = made(seed)[1]
            seen.update(code for job in found.jobs for code in job.reasons)
            seen.update(problem.code for problem in found.problems)
        expected = HOLDING | {"PART_BILLED", "LOOSE_CREDIT", "UNLISTED_JOB", "DATED_LATER", "DRAFT_ABOVE_PRICE", "ZERO_PRICE"}
        expected |= {"NOT_TIED", "TAX_DIFFERS", "JOB_CONFLICT", "CONFLICTING_DUPLICATE", "NO_INVOICE", "WRONG_CELL_COUNT"}
        self.assertEqual(expected - set(seen), set())


if __name__ == "__main__":
    unittest.main()
