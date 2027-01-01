"""The sample data against answers worked out by hand from docs/RULES.md.

Amounts are whole dollars. Order: should be billed, billed, in draft, waiting, check first, ready, above price.
"""

import unittest
from datetime import date

from unbilled_jobs.files import totals
from unbilled_jobs.reader import load
from unbilled_jobs.rules import review

from .helpers import ROOT

H, E = "Example Heating", "Example Electric"

BY_16_DECEMBER = {
    (H, "101"): (1850, 1850, 0, 0, 0, 0, 0, ""),
    (H, "102"): (900, 900, 0, 0, 0, 0, 0, ""),
    (H, "103"): (600, 600, 0, 0, 0, 0, 0, ""),
    (H, "104"): (0, 0, 0, 0, 0, 0, 0, ""),
    (H, "105"): (2400, 0, 0, 0, 2400, 0, 0, "PO_MISSING"),
    (H, "106"): (1250, 0, 0, 0, 1250, 0, 0, "SIGNOFF_MISSING"),
    (H, "107"): (1100, 0, 0, 0, 0, 1100, 0, ""),
    (H, "108"): (1200, 700, 0, 0, 0, 500, 0, "PART_BILLED"),
    (H, "109"): (1500, 1500, 0, 0, 0, 0, 0, ""),
    (H, "110"): (1600, 600, 0, 0, 0, 1000, 0, "PART_BILLED"),
    (H, "111"): (300, 0, 0, 0, 300, 0, 0, "VOID_NOT_REPLACED"),
    (H, "112"): (800, 0, 0, 0, 800, 0, 0, "UNLINKED_INVOICE"),
    (H, "113"): (800, 0, 0, 0, 800, 0, 0, "UNLINKED_INVOICE"),
    (H, "114"): (900, 900, 0, 0, 0, 0, 900, "BILLED_ABOVE_PRICE"),
    (H, "115"): (2000, 0, 0, 2000, 0, 0, 0, "WAITING"),
    (H, "116"): (1000, 850, 0, 0, 150, 0, 0, "CREDITED PART_BILLED"),
    (H, "117"): (1600, 0, 0, 0, 0, 1600, 0, ""),
    (H, "118"): (500, 0, 400, 0, 0, 100, 0, "IN_DRAFT"),
    (E, "101"): (480, 0, 0, 0, 0, 480, 0, ""),
    (E, "102"): (2200, 1200, 0, 0, 1000, 0, 0, "CUSTOMER_DIFFERS PART_BILLED"),
    (E, "103"): (950, 0, 0, 0, 950, 0, 0, "PROBLEM_INVOICE"),
    (E, "104"): (0, 0, 0, 0, 0, 0, 120, "NO_CHARGE_BILLED"),
    (E, "105"): (3000, 3000, 0, 0, 0, 0, 1000, "BILLED_ABOVE_PRICE"),
    (E, "107"): (1300, 0, 0, 0, 0, 1300, 0, ""),
}
BY_20_DECEMBER = {
    **BY_16_DECEMBER,
    (H, "115"): (2000, 2000, 0, 0, 0, 0, 0, ""),
    (H, "117"): (1600, 1600, 0, 0, 0, 0, 0, ""),
    (E, "108"): (400, 0, 0, 400, 0, 0, 0, "WAITING"),
}
COLUMNS = ("should_be_billed", "billed", "in_draft", "waiting", "check_first", "ready", "billed_above_price")


def table(found):
    return {
        (job.firm, job.job): tuple(getattr(job, name) / 100 for name in COLUMNS) + (" ".join(job.reasons),)
        for job in found.jobs
    }


class Sample(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.data = load(ROOT / "examples" / "sample")

    def test_every_job_on_16_december(self):
        self.assertEqual(table(review(self.data, date(2026, 12, 16))), BY_16_DECEMBER)

    def test_every_job_on_20_december(self):
        self.assertEqual(table(review(self.data, date(2026, 12, 20))), BY_20_DECEMBER)

    def test_totals_on_16_december(self):
        found = totals(review(self.data, date(2026, 12, 16)))
        expected = (28230, 12100, 400, 2000, 7650, 6080, 2020)
        self.assertEqual(tuple(found[name] / 100 for name in COLUMNS), expected)
        self.assertEqual((found["finished_jobs"], found["unfinished_jobs"], found["unusable_job_rows"]), (24, 1, 1))

    def test_totals_on_20_december(self):
        found = totals(review(self.data, date(2026, 12, 20)))
        self.assertEqual(
            tuple(found[name] / 100 for name in COLUMNS), (28630, 15700, 400, 400, 7650, 4480, 2020)
        )

    def test_loose_customers(self):
        found = review(self.data, date(2026, 12, 16)).customers
        self.assertEqual(
            [(c.customer, c.open / 100, c.could_cover / 100, c.at_least / 100) for c in found],
            [("Sage Motel", 950, 1073.5, 0), ("Kelp Kitchen", 1600, 800, 800), ("Nettle Gallery", 150, 150, 0)],
        )

    def test_invoices_recorded_since_are_named(self):
        found = review(self.data, date(2026, 12, 16))
        later = {job.job: job.invoiced_later for job in found.jobs if job.invoiced_later}
        self.assertEqual(later, {"115": ["5011"], "117": ["5014"]})

    def test_invoice_money(self):
        money = review(self.data, date(2026, 12, 16)).invoice_money
        self.assertEqual(
            {key: cents / 100 for key, cents in money.items()},
            {
                "read": 22993.40,
                "finished_jobs": 14120,
                "unfinished_jobs": 250,
                "unlisted_jobs": 260,
                "no_job_number": 800,
                "tax": 2005.90,
                "draft": 452,
                "void": 0,
                "problem": 1037.50,
                "duplicate": 0,
                "after_cut_off": 4068,
                "unreadable_rows": 0,
            },
        )

    def test_problem_rows(self):
        found = review(self.data, date(2026, 12, 16))
        self.assertEqual(
            [(p.file, p.row, p.code) for p in found.problems],
            [
                ("jobs", 26, "BAD_AMOUNT"),
                ("jobs", 28, "DUPLICATE_DROPPED"),
                ("invoices", 19, "NOT_TIED"),
                ("lines", 19, "NO_JOB_NUMBER"),
                ("lines", 37, "CUSTOMER_DIFFERS"),
                ("lines", 39, "INVOICE_HAS_PROBLEM"),
                ("lines", 40, "INVOICE_HAS_PROBLEM"),
                ("lines", 47, "JOB_NOT_LISTED"),
            ],
        )


class OtherColumns(unittest.TestCase):
    """Other column names, US dates, currency signs, a tax column and no lines file."""

    def test_every_job(self):
        folder = ROOT / "examples" / "other-columns"
        found = review(load(folder, folder / "mapping.json"), date(2026, 12, 16))
        self.assertEqual(
            table(found),
            {
                ("", "WO-201"): (1450, 1450, 0, 0, 0, 0, 0, ""),
                ("", "WO-202"): (620, 0, 0, 0, 0, 620, 0, ""),
                ("", "WO-203"): (2300, 1150, 0, 0, 0, 1150, 0, "PART_BILLED"),
                ("", "WO-204"): (0, 0, 0, 0, 0, 0, 0, ""),
                ("", "WO-205"): (915, 0, 0, 0, 915, 0, 0, "VOID_NOT_REPLACED"),
                ("", "WO-206"): (1080, 0, 0, 0, 1080, 0, 0, "UNLINKED_INVOICE"),
                ("", "WO-208"): (240, 0, 0, 240, 0, 0, 0, "WAITING"),
                ("", "WO-209"): (760, 0, 760, 0, 0, 0, 0, "IN_DRAFT"),
            },
        )
        self.assertEqual([(c.customer, c.at_least) for c in found.customers], [("Fennel Foods", 63000)])
        self.assertEqual(len(found.checks_not_run), 5)


if __name__ == "__main__":
    unittest.main()
