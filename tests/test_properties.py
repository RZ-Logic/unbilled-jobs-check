"""Things that must hold for any input, tried on random files.

Set RANDOM_SETS to try more: RANDOM_SETS=20000 python -m unittest tests.test_properties
"""

import functools
import os
import random
import tempfile
import unittest
from collections import Counter
from datetime import date

from unbilled_jobs.reader import load, name_key
from unbilled_jobs.rules import HOLDING, review

from .helpers import BUCKETS, CUT_OFF
from .random_data import make, save

SETS = int(os.environ.get("RANDOM_SETS", "300"))


def run(files, as_of=CUT_OFF, grace_days=3):
    with tempfile.TemporaryDirectory() as folder:
        save(files, folder)
        return review(load(folder), as_of, grace_days)


@functools.lru_cache(maxsize=None)
def made(seed):
    """The files for a seed and their result, worked out once for all tests."""
    files = make(seed)
    return files, run(files)


def answer(found):
    """The parts of a result that do not mention row numbers or the cut-off itself."""
    jobs = {(job.firm.casefold(), job.job): [getattr(job, name) for name in BUCKETS] + list(job.reasons) for job in found.jobs}
    return jobs, [(c.firm.casefold(), name_key(c.customer), c.open, c.could_cover, c.at_least) for c in found.customers]


class AnyInput(unittest.TestCase):
    def each(self, check):
        for seed in range(SETS):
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
            numbers = lambda some: {(firm(header, row), row[header.index("invoice")]) for row in some}
            whole = [row for row in rows if len(row) == len(header)]
            gone = numbers(row for row in whole if row not in kept) - numbers(row for row in whole if row in kept)
            cut = {"invoices.csv": [header] + kept}
            head, *jobs = files["jobs.csv"]
            cut["jobs.csv"] = [head] + [row for row in jobs if not late(head, row)]
            if "lines.csv" in files:
                top, *lines = files["lines.csv"]
                key = lambda row: (firm(top, row), row[top.index("invoice")])
                cut["lines.csv"] = [top] + [row for row in lines if len(row) != len(top) or key(row) not in gone]
            self.assertEqual(answer(run(cut)), answer(found))

        self.each(check)

    def test_row_order_does_not_matter(self):
        def check(rng, files, found):
            mixed = {name: [rows[0]] + rng.sample(rows[1:], len(rows) - 1) for name, rows in files.items()}
            again = run(mixed)
            self.assertEqual(answer(again), answer(found))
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

    def test_random_files_reach_every_reason(self):
        """Guards the tests above: random data that never triggers a rule proves nothing about it."""
        seen = Counter()
        for seed in range(300):
            found = made(seed)[1]
            seen.update(code for job in found.jobs for code in job.reasons)
            seen.update(problem.code for problem in found.problems)
        expected = HOLDING | {"PART_BILLED", "LOOSE_CREDIT", "UNLISTED_JOB", "DATED_LATER", "DRAFT_ABOVE_PRICE", "ZERO_PRICE"}
        expected |= {"NOT_TIED", "JOB_CONFLICT", "CONFLICTING_DUPLICATE", "NO_INVOICE", "WRONG_CELL_COUNT"}
        self.assertEqual(expected - set(seen), set())


if __name__ == "__main__":
    unittest.main()
