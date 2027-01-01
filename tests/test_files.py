"""Reading, writing and the command line."""

import contextlib
import csv
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from unbilled_jobs import rules
from unbilled_jobs.cli import main
from unbilled_jobs.files import AMOUNTS, safe_cell
from unbilled_jobs.reader import Formats, InputError, load
from unbilled_jobs.rules import review

from .helpers import ROOT, invoice, job, write

SAMPLE = ROOT / "examples" / "sample"


class Folder(unittest.TestCase):
    def setUp(self):
        keeper = tempfile.TemporaryDirectory()
        self.addCleanup(keeper.cleanup)
        self.folder = Path(keeper.name) / "data"
        self.out = Path(keeper.name) / "out"
        self.folder.mkdir()

    def fill(self, jobs=None, bills=None, lines=True):
        bills = bills or [invoice("900", ("work", "400"))]
        write(self.folder, "jobs.csv", jobs or [job()])
        write(self.folder, "invoices.csv", [header for header, _ in bills])
        if lines:
            write(self.folder, "lines.csv", [line for _, made in bills for line in made])

    def mapping(self, **content):
        path = self.folder / "mapping.json"
        path.write_text(json.dumps(content), encoding="utf-8")
        return path

    def check(self, *more, data=None):
        """Run the command line. Returns exit code, printed text and error text."""
        printed, errors = io.StringIO(), io.StringIO()
        arguments = ["check", "--as-of", "2026-12-16", "--data", str(data or self.folder), "--out", str(self.out)]
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(errors):
            try:
                code = main(arguments + list(more))
            except SystemExit as stop:
                code = stop.code
        return code, printed.getvalue(), errors.getvalue()


class Cells(unittest.TestCase):
    def test_amounts(self):
        plain = Formats()
        good = {"1200": 120000, "0": 0, "-50.5": -5050, "1200.00": 120000, "0.07": 7, "999999999999": 99999999999900}
        for text, cents in good.items():
            self.assertEqual(plain.cents(text), cents, text)
        for text in ("", "1,200", "$5", "5.", ".5", "1.234", "+5", "--5", "1e3", "5 0", "٣", "(5)", "1234567890123"):
            self.assertIsNone(plain.cents(text), text)

    def test_amounts_with_marks(self):
        american = Formats(thousands=",", symbol="$")
        for text, cents in {"$1,200.50": 120050, "-$5": -500, "1200": 120000, "1,234,567": 123456700}.items():
            self.assertEqual(american.cents(text), cents, text)
        for text in ("1,20", "12,00.00", ",100", "1,2345", "$", "$-5"):
            self.assertIsNone(american.cents(text), text)
        european = Formats(thousands=".", decimal=",")
        self.assertEqual(european.cents("1.200,50"), 120050)
        self.assertIsNone(european.cents("1.5"))

    def test_dates(self):
        self.assertEqual(Formats().date("2026-02-28"), date(2026, 2, 28))
        for text in ("", "2026-02-29", "28/02/2026", "2026-02-28 later", "2026-02-28 25:00", "2026-02-28 1", "tomorrow", "20260228"):
            self.assertIsNone(Formats().date(text), text)
        for time in (" 10:00", "T10:00:59", " 9:05 PM", "T10:00:59.123Z", " 10:00:00+05:00", " 10:00-0500", "T10:00:00+05", " 9:05 EST"):
            self.assertEqual(Formats().date("2026-02-28" + time), date(2026, 2, 28), time)
        self.assertEqual(Formats("%d/%m/%Y").date("05/12/2026"), date(2026, 12, 5))
        self.assertEqual(Formats("%m/%d/%Y").date("1/5/2026"), date(2026, 1, 5))
        self.assertEqual(Formats("%m%d%Y").date("01112026"), date(2026, 1, 11))
        self.assertIsNone(Formats("%m%d%Y").date("1112026"))  # 11 January or 1 November?

    def test_formula_guard(self):
        self.assertEqual(safe_cell("a;=1+1; @b"), "a;'=1+1;' @b")
        for text in ("=1+1", "+1", "-1", "@SUM(A1)", "  =1", "\uff1d1"):
            self.assertEqual(safe_cell(text), "'" + text)
        for text in ("", "Gem", "Gem-Stone", "5001 (draft)"):
            self.assertEqual(safe_cell(text), text)


class CommandLine(Folder):
    def test_sample_run(self):
        code, printed, errors = self.check(data=SAMPLE)
        self.assertEqual((code, errors), (0, ""))
        for text in ("24 finished jobs", "C$28,230.00", "C$6,080.00  7 jobs", "1 job row could not be used"):
            self.assertIn(text, printed)
        self.assertIn("Kelp Kitchen (Example Heating): at least C$800.00 of C$1,600.00", printed)
        names = sorted(path.name for path in self.out.iterdir())
        self.assertEqual(names, ["problems.csv", "report.html", "result.json", "review.csv"])

    def test_long_lists_are_cut_on_screen_only(self):
        self.fill([job(str(number), customer=f"Customer {number}") for number in range(1, 26)])
        _, printed, _ = self.check()
        self.assertIn("and 4 smaller ones, see review.csv", printed)
        self.assertEqual(len((self.out / "review.csv").read_text(encoding="utf-8").splitlines()), 26)

    def results(self):
        result = json.loads((self.out / "result.json").read_text(encoding="utf-8"))
        rows = []
        for name in ("review.csv", "problems.csv"):
            with open(self.out / name, encoding="utf-8-sig", newline="") as handle:
                rows.append(list(csv.DictReader(handle)))
        return result, *rows

    def test_result_files_agree(self):
        """Every column of the CSV files against result.json. test_sample.py checks the amounts themselves."""
        cents = lambda text: round(float(text) * 100) if text else None
        late = [job("1"), job("2", price="", kind="no_charge"), job("3")], [
            invoice("900", ("work", "300")),
            invoice("901", ("work", "1000"), status="draft"),
            invoice("902", ("work", "5"), recorded="2026-12-20"),
            invoice("903", ("work", "5"), recorded="2026-12-20"),
            invoice("904", ("work", "5"), job="2"),
            invoice("905", ("work", "1000"), job="3"),
            invoice("906", ("work", "5"), job="3", recorded="2026-12-20"),
        ]
        self.fill(*late)
        for data in (SAMPLE, self.folder):
            self.check(data=data)
            result, jobs, problems = self.results()
            self.assertEqual([(row["firm"], row["job"]) for row in jobs], [(e["firm"], e["job"]) for e in result["jobs"]])
            for row, entry in zip(jobs, result["jobs"]):
                with self.subTest(job=row["job"]):
                    for name in ("customer", "finished", "kind"):
                        self.assertEqual(row[name], entry[name])
                    self.assertEqual(row["days_since_finished"], str(entry["days_since_finished"]))
                    for name in ("price", *AMOUNTS):
                        self.assertEqual(cents(row[name]), entry[name], name)
                    for column, holds in (("holding_reasons", True), ("notes", False)):
                        listed = [reason["code"] for reason in entry["reasons"] if reason["holds"] is holds]
                        self.assertEqual(row[column].split(), listed)
                    invoices = [f"{one['invoice']} ({one['state']})" for one in entry["invoices"]]
                    self.assertEqual(row["invoices"], "; ".join(invoices))
                    self.assertEqual(row["invoiced_later"], "; ".join(entry["invoiced_later"]))
            self.assertEqual(len(problems), len(result["problems"]))
            for row, entry in zip(problems, result["problems"]):
                self.assertEqual((row["row"], row["used"]), (str(entry["row"]), "yes" if entry["used"] else "no"))
                self.assertEqual((cents(row["amount"]), row["detail"]), (entry["amount"], entry["text"]))
                for name in ("file", "code", "firm", "invoice", "job", "customer"):
                    self.assertEqual(row[name], entry[name])
        self.assertEqual([entry["invoiced_later"] for entry in result["jobs"]], [["902", "903"], [], ["906"]])
        self.check(data=SAMPLE)
        page = (self.out / "report.html").read_text(encoding="utf-8")
        for amount in ("C$6,080.00", "C$7,650.00", "C$2,020.00", "C$22,993.40"):
            self.assertIn(amount, page)

    def test_input_files_are_not_changed(self):
        self.fill()
        before = {path.name: path.read_bytes() for path in self.folder.iterdir()}
        self.assertEqual(self.check()[0], 0)
        self.assertEqual({path.name: path.read_bytes() for path in self.folder.iterdir()}, before)

    def test_output_folder_must_not_be_the_data_folder(self):
        self.fill()
        code, _, errors = self.check("--out", str(self.folder))
        self.assertEqual(code, 2)
        self.assertIn("must not be the data folder", errors)

    def test_files_that_were_read_are_never_written_over(self):
        self.fill()
        self.out.mkdir()
        (self.folder / "jobs.csv").rename(self.out / "review.csv")
        os.link(self.out / "review.csv", self.folder / "jobs.csv")
        before = (self.folder / "jobs.csv").read_bytes()
        code, _, errors = self.check()
        self.assertEqual((code, (self.folder / "jobs.csv").read_bytes()), (2, before))
        self.assertIn("one of the files being read", errors)
        self.assertEqual([path.name for path in self.out.iterdir()], ["review.csv"])
        mapping = self.out / "result.json"
        mapping.write_text("{}", encoding="utf-8")
        (self.out / "review.csv").unlink()
        self.assertEqual(self.check("--mapping", str(mapping))[0], 2)
        self.assertEqual(mapping.read_text(encoding="utf-8"), "{}")

    def test_a_result_that_cannot_be_replaced_stops_before_writing(self):
        self.fill()
        self.assertEqual(self.check()[0], 0)
        before = (self.out / "review.csv").read_bytes()
        self.fill([job(price="5")])
        data = load(self.folder)
        with mock.patch("unbilled_jobs.cli.load", return_value=data):
            with mock.patch.object(Path, "open", side_effect=PermissionError):
                code, _, errors = self.check()
        self.assertEqual((code, (self.out / "review.csv").read_bytes()), (2, before))
        self.assertIn("close it", errors)

    def test_files_of_two_runs_are_never_mixed(self):
        """Each write, copy and replacement fails once. After that the folder holds the old files, all of them."""
        self.fill()
        for earlier in (True, False):
            if earlier:
                self.assertEqual(self.check()[0], 0)
                self.fill([job(price="5")])
            else:
                for path in self.out.iterdir():
                    path.unlink()
            before = {path.name: path.read_bytes() for path in self.out.iterdir()}
            self.assertEqual(len(before), 4 if earlier else 0)
            for where in ("pathlib.Path.write_bytes", "shutil.copy2", "os.replace"):
                for turn in range(1, 5 if earlier or where != "shutil.copy2" else 1):
                    for error in (OSError("disk full"), KeyboardInterrupt()):
                        with self.subTest(where=where, turn=turn, error=error, earlier=earlier):
                            with self.failing(where, turn, error) as calls:
                                if isinstance(error, OSError):
                                    code, _, errors = self.check()
                                    self.assertEqual((code, "disk full" in errors), (2, True))
                                    self.assertEqual("is from an earlier run" in errors, earlier)
                                else:
                                    self.assertRaises(KeyboardInterrupt, self.check)
                            self.assertGreaterEqual(len(calls), turn)
                            self.assertEqual({path.name: path.read_bytes() for path in self.out.iterdir()}, before)
        self.assertEqual(self.check()[0], 0)
        self.assertEqual(len(list(self.out.iterdir())), 4)

    @contextlib.contextmanager
    def failing(self, where, turn, error):
        owner, name = where.rsplit(".", 1)
        owner = {"pathlib.Path": Path, "shutil": shutil, "os": os}[owner]
        real, calls = getattr(owner, name), []

        def sometimes(*arguments, **more):
            calls.append(arguments)
            if len(calls) == turn:
                raise error
            return real(*arguments, **more)

        with mock.patch.object(owner, name, sometimes):
            yield calls

    def test_old_files_that_cannot_be_put_back_are_said(self):
        self.fill()
        self.check()
        real, calls = os.replace, []

        def only_once(*arguments):
            calls.append(arguments)
            if len(calls) > 1:
                raise OSError("disk gone")
            return real(*arguments)

        with mock.patch.object(os, "replace", only_once):
            code, _, errors = self.check()
        self.assertEqual(code, 2)
        self.assertIn("they may be from two runs", errors)

    def test_bad_options(self):
        self.fill()
        for more in (["--as-of", "16/12/2026"], ["--as-of", "20261216"], ["--grace-days", "-1"]):
            self.assertEqual(self.check(*more)[0], 2, more)

    def test_control_totals_that_disagree_stop_the_run(self):
        self.fill()
        with mock.patch.object(rules, "MONEY_KEYS", rules.MONEY_KEYS[1:]):
            code, printed, errors = self.check()
        self.assertEqual((code, printed), (3, ""))
        self.assertIn("do not use", errors)
        self.assertFalse(self.out.exists())

    def test_a_row_that_gets_lost_stops_the_run(self):
        self.fill()
        with mock.patch.object(rules._Run, "read_job", lambda run, row: None):
            code, _, errors = self.check()
        self.assertEqual(code, 3)
        self.assertIn("not accounted for", errors)

    def test_amounts_that_do_not_add_back_to_the_price_stop_the_run(self):
        self.fill()
        whole = rules._Run.measure

        def wrong(run, one):
            result = whole(run, one)
            result.billed -= 1
            result.in_draft -= 1
            return result

        with mock.patch.object(rules._Run, "measure", wrong):
            code, _, errors = self.check()
        self.assertEqual(code, 3)
        self.assertIn("do not add back", errors)

    def test_hostile_text_is_harmless(self):
        name = "=HYPERLINK(\"http://x\")<script>alert('x')</script>"
        self.fill([job("<b>1", customer=name), job("2", customer=name)], [invoice("<i>9", ("work", "5"), job="2")])
        self.assertEqual(self.check("--currency", "<u>")[0], 0)
        page = (self.out / "report.html").read_text(encoding="utf-8")
        for tag in ("<script", "<b>1", "<i>9", "<u>"):
            self.assertNotIn(tag, page)
        self.assertNotRegex(page, r"(?i)(src|href)\s*=|@import|url\(")
        for file in ("review.csv", "problems.csv"):
            with open(self.out / file, encoding="utf-8-sig", newline="") as handle:
                for row in csv.reader(handle):
                    for cell in row:
                        self.assertFalse(re.match(r"[=+@]|-(?![0-9.]+$)", cell), cell)


class Warnings(Folder):
    def test_many_unusable_rows_are_said_first(self):
        self.fill([job("1"), job("2", kind="Repair"), job("3", kind="Repair"), job("", kind="Repair")])
        _, printed, _ = self.check()
        first = printed.split("Should be billed")[0]
        self.assertIn("Do not rely on these figures yet: 3 of 4 job rows could not be used", first)
        self.assertIn("2 rows: The kind is not billable or no_charge. For example jobs row 3 (kind: Repair)", first)
        self.assertIn("Do not rely on these figures yet", (self.out / "report.html").read_text(encoding="utf-8"))

    def test_the_most_common_reason_counts_rows(self):
        self.fill(bills=[invoice("900", ("work", "5"), date="?", recorded="?")])
        self.assertIn("could not be used. Most common reason, 1 row: A date is missing", self.check()[1])
        twice, lines = invoice("900", ("work", "5"))
        self.fill(bills=[(twice, lines), (twice, lines), (twice, lines), invoice("901", ("work", "5"), status="?")])
        self.assertIn("1 row: The status is not posted, draft or void.", self.check()[1])

    def test_nothing_finished_yet(self):
        self.fill([job(finished="", recorded="")])
        self.assertIn("No job in the file was finished by this date", self.check()[1])

    def test_invoice_totals_that_may_include_tax(self):
        self.fill(bills=[invoice("900", total="500")], lines=False)
        self.assertIn("NOTE: The files do not show sales tax", self.check()[1])
        self.fill(bills=[invoice("900", total="1130", tax="130")], lines=False)
        self.assertNotIn("sales tax", self.check()[1])

    def test_one_row_per_invoice_line_in_the_invoices_file(self):
        self.fill(bills=[invoice("900", total="500", tax="0"), invoice("900", total="500", tax="0")], lines=False)
        self.assertIn("NOTE: 1 invoice row repeated an invoice number", self.check()[1])

    def test_many_job_numbers_that_are_not_listed(self):
        self.fill(bills=[invoice("900", ("work", "100")), invoice("901", ("work", "34"), job="77")])
        self.assertIn("NOTE: More than a quarter of the posted invoice money", self.check()[1])
        self.fill(bills=[invoice("900", ("work", "100")), invoice("901", ("work", "33"), job="77")])
        self.assertNotIn("More than a quarter", self.check()[1])

    def test_invoice_recorded_after_the_cut_off(self):
        late = {"recorded": "2026-12-20"}
        self.fill([job(), job("2")], [invoice("900", ("work", "1000"), **late), invoice("901", ("work", "1000"), job="2")])
        _, printed, _ = self.check()
        self.assertIn("NOTE: 1 job below has an invoice that was recorded after the cut-off.", printed)
        self.assertIn("Invoice 900 for it was recorded after the cut-off.", printed)
        self.assertIn("Invoice 900 for it was recorded", (self.out / "report.html").read_text(encoding="utf-8"))
        self.fill([job()], [invoice("900", ("work", "1000")), invoice("901", ("work", "5"), **late)])
        self.assertNotIn("recorded after the cut-off", self.check()[1])  # billed in full before
        self.fill([job()], [invoice("900", ("work", "1000"), job="", **late), invoice("", ("work", "1"), job="", **late)])
        text = "Invoices recorded after the cut-off name no job: 900 (Gem), invoices row 3 (Gem). They may be for a job below."
        self.assertIn(text, self.check()[1])
        self.assertIn(text, (self.out / "report.html").read_text(encoding="utf-8"))
        result = json.loads((self.out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual([one["invoice"] for one in result["invoiced_later_without_job"]], ["900", "invoices row 3"])

    def test_the_minimum_names_the_firm(self):
        jobs = [{"firm": firm, **job(number)} for firm in ("North", "South") for number in "12"]
        bills = [({"firm": firm, **invoice("900", total="1000", job="")[0]}, []) for firm in ("North", "South")]
        self.fill(jobs, bills, lines=False)
        printed = self.check()[1]
        for firm in ("North", "South"):
            self.assertIn(f"Gem ({firm}): at least C$1,000.00 of C$2,000.00 is unbilled", printed)

    def test_checks_that_need_a_lines_file_are_named(self):
        self.fill(bills=[invoice("900", total="500", tax="0")], lines=False)
        self.assertIn("Not checked. Deposits: without a lines file", self.check()[1])

    def test_columns_that_were_not_read_are_named(self):
        self.fill([{**job(), "Foreman": "Ana"}])
        self.assertIn("Columns of the jobs file that were not read: Foreman.", self.check()[1])

    def test_a_failed_run_says_that_the_old_report_is_old(self):
        self.fill()
        self.check()
        (self.folder / "jobs.csv").unlink()
        code, _, errors = self.check()
        self.assertEqual(code, 2)
        self.assertIn("report.html is from an earlier run", errors)

    def test_an_example_of_how_dates_were_read(self):
        jobs = [job("1", finished="11/23/2026"), job("2", finished="12/05/2026")]
        bills = [invoice("900", ("work", "5"), date="12/05/2026")]
        del bills[0][0]["recorded"]
        self.fill([{k: v for k, v in row.items() if k != "recorded"} for row in jobs], bills)
        _, printed, _ = self.check("--mapping", str(self.mapping(date_format="%m/%d/%Y")))
        self.assertIn("Dates are read like this: 12/05/2026 is 5 December 2026.", printed)

    def test_names_cannot_move_the_cursor(self):
        self.fill([job(customer="Gem\x1b[2J\nControl totals")])
        _, printed, _ = self.check()
        self.assertNotIn("\x1b", printed)
        self.assertIn("Gem [2J Control totals", printed)

    def test_long_lists_of_invoices_are_cut_in_the_report(self):
        self.fill(bills=[invoice(str(number), ("work", "5"), job="") for number in range(900, 915)])
        self.check()
        self.assertIn("(900, 901, 902, 903, 904, 905, 906, 907, 908, 909 and 5 more)", (self.out / "report.html").read_text())


class Page(Folder):
    """What each table of the report shows, cell by cell."""

    def tables(self, data=None, *more):
        self.assertEqual(self.check(*more, data=data)[0], 0)
        page = (self.out / "report.html").read_text(encoding="utf-8")
        found = {}
        for section in page.split("<section>")[1:]:
            title = re.search(r"<(?:h2|summary)>(.*?)</", section)
            rows = [re.findall(r"<td.*?>(.*?)</td>", row) for row in re.findall(r"<tr>(.*?)</tr>", section)]
            found[title.group(1) if title else ""] = [[re.sub("<.*?>", "", cell) for cell in row] for row in rows if row]
        return page, found

    def test_sample_tables(self):
        page, found = self.tables(SAMPLE)
        cells = {title: [[row[0]] + row[3:6] for row in rows] for title, rows in found.items()}
        self.assertEqual(
            cells["Ready to bill"],
            [
                ["Example Heating 117", "C$1,600.00", "", "C$1,600.00"],
                ["Example Electric 107", "C$1,300.00", "", "C$1,300.00"],
                ["Example Heating 107", "C$1,100.00", "", "C$1,100.00"],
                ["Example Electric 101", "C$480.00", "", "C$480.00"],
                ["Total", "", "", "C$4,480.00"],
                ["Example Heating 110", "C$1,600.00", "C$600.00", "C$1,000.00"],
                ["Example Heating 108", "C$1,200.00", "C$700.00", "C$500.00"],
                ["Example Heating 118", "C$500.00", "", "C$100.00"],
                ["Total", "", "", "C$1,600.00"],
            ],
        )
        self.assertEqual(cells["Waiting"], [["Example Heating 115", "C$2,000.00", "", "C$2,000.00"]])
        self.assertEqual(cells["In draft"], [["Example Heating 118", "C$500.00", "", "C$400.00"]])
        self.assertEqual(cells["Check first"][0], ["Example Heating 105", "C$2,400.00", "", "C$2,400.00"])
        self.assertEqual(found["Check first"][0][6], "A purchase order is needed and none is on file.")
        self.assertEqual(found["Check first"][1][6], "The customer has not signed off the work.")
        self.assertEqual((len(found["Check first"]), found["Check first"][-1][5]), (9, "C$7,650.00"))
        self.assertEqual(
            [row[:6] for row in found["Billed above price"]],
            [
                ["Example Electric 105", "Umber Library", "C$3,000.00", "C$4,000.00", "C$1,000.00", ""],
                ["Example Heating 114", "Larch Farm", "C$900.00", "C$1,800.00", "C$900.00", ""],
                ["Example Electric 104", "Thistle Toys", "C$0.00", "C$120.00", "C$120.00", ""],
            ],
        )
        self.assertEqual(
            found["How much is certain"],
            [
                ["Example Electric Sage Motel", "C$950.00", "C$1,073.50", "C$0.00"],
                ["Example Heating Kelp Kitchen", "C$1,600.00", "C$800.00", "C$800.00"],
                ["Example Heating Nettle Gallery", "C$150.00", "C$150.00", "C$0.00"],
            ],
        )
        self.assertIn(["jobs", "28", "25", "1", "1", "1"], found["Control totals"])
        every = found["Every finished job (24)"]
        self.assertEqual(every[-1][2:], [f"C${x}.00" for x in ("28,230", "12,100", "400", "2,000", "7,650", "6,080", "2,020")])
        figures = re.findall(r'class="soft">([^<]*)</span><b>([^<]*)</b>', page)
        expected = [("Ready to bill", "C$6,080.00"), ("Check first", "C$7,650.00"), ("Waiting", "C$2,000.00")]
        self.assertEqual(figures, expected + [("In draft", "C$400.00"), ("Billed above price", "C$2,020.00")])

    def test_draft_credit_on_a_billed_job_is_on_the_page(self):
        bills = [invoice("900", ("work", "1000")), invoice("901", ("credit", "-200"), status="draft")]
        self.fill([job()], bills)
        rows = self.tables()[1]["Other questions"]
        self.assertEqual(rows[0][:3], ["1", "Gem", "C$1,000.00"])
        self.assertIn("A draft invoice exists. (901)", rows[0][3])

    def test_draft_credit_on_a_held_job_is_on_the_page(self):
        bills = [invoice("900", ("work", "600")), invoice("901", ("credit", "-200"), status="draft")]
        self.fill([job()], bills)
        found = self.tables()[1]
        self.assertIn("A draft invoice exists. (901)", found["Check first"][0][6])
        self.assertNotIn("In draft", found)
        bills = [invoice("900", ("work", "1000"), ("credit", "-200"), status="draft")]
        self.fill([job()], bills)
        found = self.tables()[1]
        self.assertNotIn("A draft invoice exists", found["Check first"][0][6])
        self.assertIn("A draft invoice exists", found["In draft"][0][6])

    def test_a_job_with_an_open_amount_is_not_called_closed(self):
        self.fill([job()], [invoice("900", ("work", "600")), invoice("901", ("credit", "-200"), job="99")])
        found = self.tables()[1]
        self.assertNotIn("Other questions", found)
        self.assertIn("This customer has a credit with no listed job.", found["Ready to bill"][0][6])
        self.fill([job()], [invoice("900", ("work", "1000")), invoice("901", ("credit", "-200"), job="99")])
        self.assertIn("This customer has a credit with no listed job.", self.tables()[1]["Other questions"][0][3])

    def test_rows_swallowed_by_a_missing_quote_mark_are_named(self):
        swallowed = "call first\n2,Gem,2026-12-01,2026-12-01,1000.00,billable,no,no,yes,see gate"
        self.fill([{**job(), "memo": swallowed}])
        self.assertIn("Rows may be missing: a cell in jobs row 2 looks like it holds other rows", self.tables()[0])
        self.fill([{**job(), "memo": "call first\n12 Main Street, side door, blue"}])
        self.assertNotIn("Rows may be missing", self.tables()[0])


class Reading(Folder):
    def stops(self, text, mapping=None):
        with self.assertRaises(InputError) as caught:
            load(self.folder, mapping)
        self.assertIn(text, str(caught.exception))

    def test_missing_files_and_columns(self):
        self.stops("File not found")
        self.fill()
        write(self.folder, "jobs.csv", [["job", "customer", "price"], ["1", "Gem", "5"]])
        self.stops("no column called 'finished'")
        self.stops("It holds: job, customer, price.")
        (self.folder / "jobs.csv").write_text("job;customer;finished;price\n1;Gem;;5\n", encoding="utf-8")
        self.stops("not separated by commas")
        write(self.folder, "jobs.csv", [["job", "customer", "finished", "price", "price"]])
        self.stops("more than one column")
        (self.folder / "jobs.csv").write_text("", encoding="utf-8")
        self.stops("no header row")

    def test_command_line_reports_it_and_stops(self):
        code, printed, errors = self.check()
        self.assertEqual((code, printed), (2, ""))
        self.assertIn("Cannot run: File not found", errors)

    def test_files_that_are_not_csv_text(self):
        self.fill()
        (self.folder / "jobs.csv").write_text('job,customer,finished,price\n1,"Gem,2026-12-01,5\n', encoding="utf-8")
        self.stops("could not be read")
        (self.folder / "jobs.csv").write_bytes("job,customer,finished,price\n1,Café,,5\n".encode("cp1252"))
        self.stops("is not utf-8")
        found = load(self.folder, self.mapping(encoding="cp1252"))
        self.assertEqual(found.jobs.rows[0].get("customer"), "Café")

    def test_byte_order_mark_and_blank_rows(self):
        self.fill()
        text = "\ufeffjob,customer,finished,price\n\n , ,,\n1,Gem,2026-12-01,5\n"
        (self.folder / "jobs.csv").write_text(text, encoding="utf-8")
        self.assertEqual([row.number for row in load(self.folder).jobs.rows], [4])

    def test_firm_in_every_file_or_in_none(self):
        self.fill([{"firm": "A", **job()}])
        self.stops("firm column must be in every file")

    def test_no_lines_file_needs_a_job_column(self):
        header, _ = invoice("900", ("work", "5"))
        del header["job"]
        self.fill(bills=[(header, [])], lines=False)
        self.stops("needs a job column")

    def test_mapping_mistakes(self):
        self.fill()
        for content, text in (
            ({"colums": {}}, "unknown name"),
            ({"columns": {"jobs": {"cost": "Cost"}}}, "unknown name"),
            ({"columns": {"jobs": {"price": "Cost"}}}, "no column called 'Cost'"),
            ({"columns": {"jobs": {"price": "job"}}}, "two different columns"),
            ({"files": {"lines": "missing.csv"}}, "File not found"),
            ({"date_format": "%d/%m"}, "full date"),
            ({"amounts": {"decimal": ",", "thousands": ","}}, "differ"),
            ({"encoding": "nonsense"}, "unknown encoding"),
            ({"encoding": "a\0"}, "unknown encoding"),
            ({"files": {"jobs": "../jobs.csv"}}, "in the data folder"),
            ({"files": {"jobs": "//server/share/jobs.csv"}}, "in the data folder"),
            ({"files": {"jobs": ".."}}, "in the data folder"),
            ({"values": {"invoices": {"status": {"Sent": "billed"}}}}, "Use one of: posted, draft, void"),
            ({"values": {"jobs": {"customer": {"Gem": "\ud800"}}}}, "could not be read"),
            ({"values": {"jobs": {"kind": ["Warranty"]}}}, "text to text"),
            ([], "must be an object"),
        ):
            path = self.folder / "mapping.json"
            path.write_text(json.dumps(content), encoding="utf-8")
            with self.subTest(content):
                self.stops(text, path)
        path.write_text("{", encoding="utf-8")
        self.stops("could not be read", path)

    def test_mapping_is_read_like_the_cells(self):
        """An accent can be stored as one character or as two, and spaces at the ends do not count."""
        one, two = "Pr\u00e9vu", "Pre\u0301vu"
        for cell, written in ((one, two), (two, one), (one, f" {one.upper()} ")):
            with self.subTest(cell=ascii(cell), written=ascii(written)):
                self.fill([job(kind=cell, customer="Gem"), job("2", customer=cell)])
                values = {"kind": {written: " no_charge "}, "customer": {written: two}}
                rows = load(self.folder, self.mapping(values={"jobs": values})).jobs.rows
                self.assertEqual([rows[0].get("kind"), rows[1].get("customer")], ["no_charge", one])
        self.fill([{("\u00c9tat" if k == "kind" else k): v for k, v in job(kind="no_charge").items()}])
        rows = load(self.folder, self.mapping(columns={"jobs": {"kind": " E\u0301tat "}})).jobs.rows
        self.assertEqual(rows[0].get("kind"), "no_charge")

    def test_mapping_entries_that_contradict_each_other(self):
        self.fill()
        for first, second in (("Cancelled", "CANCELLED"), ("Cancelled", " cancelled"), ("Pay\u00e9", "Paye\u0301")):
            for words in (("posted", "void"), ("void", "posted")):
                status = dict(zip((first, second), words))
                self.stops("are the same text", self.mapping(values={"invoices": {"status": status}}))
            load(self.folder, self.mapping(values={"invoices": {"status": {first: "void", second: "void"}}}))
        path = self.folder / "twice.json"
        for text in ('{"encoding": "utf-8", "encoding": "cp1252"}', '{"values": {"jobs": {"kind": {"A": "billable", "A": "billable"}}}}'):
            path.write_text(text, encoding="utf-8")
            self.stops("is written twice", path)

    def test_headings_ignore_capitals_spaces_and_underscores(self):
        self.fill(bills=[invoice("900", ("work", "1000"))])
        for name in ("jobs.csv", "lines.csv"):
            path = self.folder / name
            first, rest = path.read_text(encoding="utf-8").split("\n", 1)
            path.write_text(first.title().replace("_", " ") + "\n" + rest, encoding="utf-8")
        data = load(self.folder)
        self.assertEqual((data.jobs.rows[0].get("signed_off"), data.lines.rows[0].get("type")), ("yes", "work"))
        self.assertEqual(data.jobs.not_read, ())

    def test_translation_for_a_column_that_is_not_there(self):
        rows = [{"Nature": "Warranty", **job()}]
        del rows[0]["kind"]
        self.fill(rows)
        path = self.mapping(values={"jobs": {"kind": {"Warranty": "no_charge"}}})
        self.stops("has no column for it", path)

    def test_files_in_different_encodings(self):
        self.fill()
        self.stops("utf-16", self.mapping(encoding="utf-16"))

    def test_byte_order_mark_with_a_mapping_file(self):
        self.fill()
        path = self.folder / "jobs.csv"
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
        for content in ({}, {"encoding": "UTF-8"}):
            self.assertEqual(len(load(self.folder, self.mapping(**content)).jobs.rows), 1)

    def test_broken_row_with_a_translated_job_number_still_holds_the_job(self):
        header, _ = invoice("900", job="J-7")
        write(self.folder, "jobs.csv", [job("J-7")])
        write(self.folder, "invoices.csv", [list(header), list(header.values()) + ["extra"]])
        table = {"job": {"J-7": "7"}}
        data = load(self.folder, self.mapping(values={"jobs": table, "invoices": table}))
        (result,) = review(data, date(2026, 12, 16)).jobs
        self.assertEqual((result.job, list(result.reasons)), ("7", ["PROBLEM_INVOICE"]))

    def test_value_translation(self):
        self.fill([job(customer="Gem Ltd", kind="")])
        table = {"customer": {"gem ltd": "Gem"}, "kind": {"*": "no_charge"}}
        row = load(self.folder, self.mapping(values={"jobs": table})).jobs.rows[0]
        self.assertEqual((row.get("customer"), row.get("kind")), ("Gem", "no_charge"))


if __name__ == "__main__":
    unittest.main()
