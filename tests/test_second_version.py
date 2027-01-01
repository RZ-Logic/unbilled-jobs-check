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

from .helpers import ROOT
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
            f"{job.firm}|{job.job}": {name: getattr(job, name) for name in AMOUNTS} | {"reasons": sorted(job.reasons)}
            for job in found.jobs
        },
        "customers": {
            f"{c.firm}|{name_key(c.customer)}": {"open": c.open, "could_cover": c.could_cover, "at_least": c.at_least}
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

    def test_random_files(self):
        for seed in range(FIRST, FIRST + SETS):
            with self.subTest(seed=seed), tempfile.TemporaryDirectory() as folder:
                save(make(seed), folder)
                self.compare(folder, f"2026-12-{12 + seed % 7}", seed % 5)


if __name__ == "__main__":
    unittest.main()
