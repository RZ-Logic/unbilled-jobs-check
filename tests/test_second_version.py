"""Compare the tool with a second version, written in SQL from docs/RULES.md and docs/FILES.md only.

Whoever wrote the second version did not see the Python code. Both answers must be the same on
every random dataset. Set RANDOM_SETS to try more.
"""

import os
import tempfile
import unittest
from datetime import date

from unbilled_jobs.reader import load, name_key
from unbilled_jobs.rules import review

from .helpers import ROOT, invoice, job, write
from .random_data import make, save
from .second_version import second

SETS = int(os.environ.get("RANDOM_SETS", "300"))
FIRST = int(os.environ.get("RANDOM_START", "0"))
AMOUNTS = ("should_be_billed", "net_posted", "billed", "in_draft", "waiting", "check_first", "ready")
AMOUNTS += ("billed_above_price", "draft_above_price")


def first_version(folder, as_of, grace_days):
    """The tool's own answer, in the shape the second version uses."""
    found = review(load(folder), date.fromisoformat(as_of), grace_days)
    unused = {}
    for problem in found.problems:
        if not problem.used:
            kind = "duplicate" if problem.code == "DUPLICATE_DROPPED" else "problem"
            unused[f"{problem.file}|{problem.row}"] = kind
    return {
        "jobs": {
            (job.firm, job.job): {name: getattr(job, name) for name in AMOUNTS} | {"reasons": sorted(job.reasons)}
            for job in found.jobs
        },
        "customers": {
            (c.firm, name_key(c.customer)): {"open": c.open, "could_cover": c.could_cover, "at_least": c.at_least}
            for c in found.customers
        },
        "invoice_money": found.invoice_money,
        "rows": found.rows,
        "not_used": unused,
    }


class SecondVersion(unittest.TestCase):
    maxDiff = None

    def compare(self, folder, as_of, grace_days=3):
        ours, theirs = first_version(folder, as_of, grace_days), second.run(folder, as_of, grace_days)
        self.assertEqual(set(ours), set(theirs))
        for part in ours:
            self.assertEqual(ours[part], theirs[part], part)

    def test_sample_at_both_cut_offs(self):
        for as_of in ("2026-12-16", "2026-12-20"):
            self.compare(ROOT / "examples" / "sample", as_of)

    def test_cells_that_can_be_written_in_several_ways(self):
        times = ("", " 9:05", "T14:30", " 14:30:05", " 14:30:05.120", "T14:30:05Z", " 14:30+05", " 14:30 +0500", "T14:30-05:00")
        times += (" 2:30 PM", " 2:30pm EST", " 14:30 EDT", " 14", " 25:00", " 14:30+5", " 14:30 Montreal", "  14:30", " 14:30 ES")
        numbers = ("Stra\u00dfe1", "STRASSE1", "strasse 01", "Stra\u00dfe-1", "B|1", "1", "01", "#1", "1.0", "\uff11")
        for job_time, bill_time, number in zip(times * 2, times[7:] + times[:7] + times, numbers * 4):
            jobs = [job("Stra\u00dfe1"), job("1", finished="2026-12-01" + job_time), job("B|1")]
            bill, lines = invoice("900", ("work", "400"), job=number, date="2026-12-05" + bill_time)
            with self.subTest(job_time=job_time, bill_time=bill_time, number=number), tempfile.TemporaryDirectory() as folder:
                write(folder, "jobs.csv", [{"firm": firm, **row} for firm in ("A", "A|B") for row in jobs])
                write(folder, "invoices.csv", [{"firm": "A", **bill}])
                write(folder, "lines.csv", [{"firm": "A", **line} for line in lines])
                self.compare(folder, "2026-12-16")

    def test_cases_too_rare_in_the_random_files(self):
        large, no_name = invoice("900", ("work", "1200"), status="sent"), {"job": "", "customer": ""}
        cases = [[large, invoice("901", ("credit", "-500"), status=state)] for state in ("posted", "draft", "sent")]
        for lines in (
            [("work", "400", "1")],
            [("work", "400", "1"), ("work", "100")],
            [("work", "400", "1"), ("work", "100", "3")],
            [("work", "400", "01"), ("work", "100", "3")],
            [("work", "400", "1"), ("tax", "52", "3")],
            [("work", "400")],
        ):
            cases.append([invoice("900", *lines, **no_name)])
        header, lines = invoice("900", ("work", "100"), job="5", customer="Kite")
        for number in ("902", ""):  # lines without an invoice
            for amounts in (["1200"], ["600", "600"], ["1200", "-500"], ["1000"]):
                loose = invoice(number, *(("work", amount, "1") for amount in amounts))[1]
                cases.append([(header, lines + loose)])
        jobs = [job("1"), job("2"), job("3", customer="Fir"), job("4", customer="Fir"), job("5", customer="Kite")]
        for number, bills in enumerate(cases):
            with self.subTest(number), tempfile.TemporaryDirectory() as folder:
                write(folder, "jobs.csv", jobs)
                write(folder, "invoices.csv", [header for header, _ in bills])
                write(folder, "lines.csv", [line for _, lines in bills for line in lines])
                self.compare(folder, "2026-12-16")

    def test_random_files(self):
        for seed in range(FIRST, FIRST + SETS):
            with self.subTest(seed=seed), tempfile.TemporaryDirectory() as folder:
                save(make(seed), folder)
                self.compare(folder, f"2026-12-{12 + seed % 7}", seed % 5)


if __name__ == "__main__":
    unittest.main()
