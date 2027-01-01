"""Small cases for the rules in docs/RULES.md. Expected answers were worked out by hand."""

import unittest
from datetime import date

from unbilled_jobs.files import totals

from .helpers import codes, invoice, job, only, run, split


class EarlierFaults(unittest.TestCase):
    """An earlier draft of this check stopped, or hid money, on each of these."""

    def test_deposit_for_an_unfinished_job(self):
        found = run([job(), job("2", finished="", recorded="")], [invoice("900", ("deposit", "300"), job="2")])
        self.assertEqual(split(only(found)), {"ready": 1000})
        self.assertEqual(found.invoice_money["unfinished_jobs"], 30000)

    def test_invoice_for_a_job_not_in_the_file(self):
        found = run([job()], [invoice("900", ("work", "300"), job="77")])
        self.assertEqual(split(only(found)), {"ready": 1000})
        self.assertEqual(list(only(found).reasons), ["UNLISTED_JOB"])
        self.assertEqual(found.invoice_money["unlisted_jobs"], 30000)
        self.assertEqual(codes(found, used=True), ["JOB_NOT_LISTED"])

    def test_credit_line(self):
        found = run([job()], [invoice("900", ("work", "1000")), invoice("901", ("credit", "-200"))])
        self.assertEqual(split(only(found)), {"billed": 800, "check_first": 200})
        self.assertEqual(only(found).reasons["CREDITED"], ["901"])

    def test_zero_line(self):
        found = run([job()], [invoice("900", ("work", "1000"), ("work", "0"))])
        self.assertEqual((split(only(found)), found.problems), ({"billed": 1000}, []))

    def test_zero_price(self):
        found = run([job(price="0")], [])
        self.assertEqual((split(only(found)), list(only(found).reasons)), ({}, ["ZERO_PRICE"]))

    def test_tax_in_the_invoice_total(self):
        found = run([job()], [invoice("900", ("work", "1000"), ("tax", "130"))])
        self.assertEqual(split(only(found)), {"billed": 1000})
        self.assertEqual((only(found).billed_above_price, found.invoice_money["tax"]), (0, 13000))

    def test_customer_spelled_differently(self):
        found = run([job()], [invoice("900", ("work", "400"), customer="Gem Ltd")])
        self.assertEqual(split(only(found)), {"billed": 400, "check_first": 600})
        self.assertEqual(list(only(found).reasons), ["CUSTOMER_DIFFERS", "PART_BILLED"])

    def test_a_small_draft_does_not_hide_the_rest(self):
        found = run([job(price="1200")], [invoice("900", ("work", "700")), invoice("901", ("work", "100"), status="draft")])
        self.assertEqual(split(only(found)), {"billed": 700, "in_draft": 100, "ready": 400})

    def test_a_small_unlinked_invoice_does_not_hide_a_big_job(self):
        found = run([job(price="1100", customer="Fir")], [invoice("900", ("work", "50"), customer="Fir", job="")])
        self.assertEqual(split(only(found)), {"check_first": 1100})
        self.assertEqual([(c.open, c.could_cover, c.at_least) for c in found.customers], [(110000, 5000, 105000)])

    def test_overbilling_has_its_own_amount(self):
        found = run([job()], [invoice("900", ("work", "1000")), invoice("901", ("work", "1000"))])
        self.assertEqual((split(only(found)), only(found).billed_above_price), ({"billed": 1000}, 100000))


class CutOff(unittest.TestCase):
    def test_late_recorded_invoice_is_left_out(self):
        late = invoice("900", ("work", "1000"), date="2026-12-15", recorded="2026-12-17")
        found = run([job()], [late])
        self.assertEqual((split(only(found)), found.problems), ({"ready": 1000}, []))
        self.assertEqual(found.rows["lines"]["after_cut_off"], 1)
        self.assertEqual(split(only(run([job()], [late], as_of=date(2026, 12, 17)))), {"billed": 1000})

    def test_late_recorded_job_is_left_out(self):
        found = run([job(), job("2", recorded="2026-12-17")], [invoice("900", ("work", "10"), job="2")])
        self.assertEqual(len(found.jobs), 1)
        self.assertEqual(found.invoice_money["unlisted_jobs"], 1000)

    def test_rows_on_the_cut_off_day_count(self):
        day = {"recorded": "2026-12-16"}
        found = run([job(finished="2026-12-16", **day)], [invoice("900", ("work", "1000"), date="2026-12-16", **day)])
        self.assertEqual(split(only(found)), {"billed": 1000})

    def test_job_finished_later_is_not_reviewed(self):
        found = run([job(finished="2026-12-17")], [invoice("900", ("deposit", "100"))])
        self.assertEqual((found.jobs, found.unfinished_jobs), ([], 1))
        self.assertEqual(found.invoice_money["unfinished_jobs"], 10000)

    def test_posted_invoice_dated_later_counts_as_draft(self):
        found = run([job()], [invoice("900", ("work", "1000"), date="2026-12-20")])
        self.assertEqual((split(only(found)), list(only(found).reasons)), ({"in_draft": 1000}, ["DATED_LATER", "IN_DRAFT"]))
        self.assertEqual(found.invoice_money["draft"], 100000)

    def test_void_invoice_dated_later_stays_void(self):
        found = run([job()], [invoice("900", ("work", "1000"), date="2026-12-20", status="void")])
        self.assertEqual(split(only(found)), {"check_first": 1000})

    def test_lines_go_with_the_row_recorded_in_time(self):
        first = invoice("900", ("work", "1000"))
        second = invoice("900", date="2026-12-18", recorded="2026-12-18")
        self.assertEqual(split(only(run([job()], [first, second]))), {"billed": 1000})


class GraceDays(unittest.TestCase):
    def bucket(self, finished, **options):
        return split(only(run([job(finished=finished)], [], **options)))

    def test_boundary(self):
        self.assertEqual(self.bucket("2026-12-14"), {"waiting": 1000})
        self.assertEqual(self.bucket("2026-12-13"), {"ready": 1000})

    def test_other_settings(self):
        self.assertEqual(self.bucket("2026-12-16", grace_days=0), {"ready": 1000})
        self.assertEqual(self.bucket("2026-12-10", grace_days=7), {"waiting": 1000})

    def test_a_question_comes_before_waiting(self):
        found = run([job(finished="2026-12-15", signed_off="no")], [])
        self.assertEqual(split(only(found)), {"check_first": 1000})


class Deposits(unittest.TestCase):
    def test_deposit_then_full_invoice_less_deposit(self):
        bills = [invoice("900", ("deposit", "400")), invoice("901", ("work", "1000"), ("deposit_applied", "-400"))]
        found = run([job()], bills)
        self.assertEqual((split(only(found)), only(found).reasons), ({"billed": 1000}, {}))

    def test_deposit_only(self):
        found = run([job()], [invoice("900", ("deposit", "400"))])
        self.assertEqual(split(only(found)), {"billed": 400, "ready": 600})

    def test_deposit_never_taken_off(self):
        found = run([job()], [invoice("900", ("deposit", "400")), invoice("901", ("work", "1000"))])
        self.assertEqual(only(found).billed_above_price, 40000)
        self.assertEqual(list(only(found).reasons), ["BILLED_ABOVE_PRICE"])

    def test_deposit_taken_off_but_never_seen(self):
        found = run([job()], [invoice("900", ("work", "1000"), ("deposit_applied", "-400"))])
        self.assertEqual(split(only(found)), {"billed": 600, "check_first": 400})
        self.assertIn("DEPOSIT_NOT_FOUND", only(found).reasons)


class Drafts(unittest.TestCase):
    def test_draft_above_price(self):
        found = run([job()], [invoice("900", ("work", "800")), invoice("901", ("work", "1000"), status="draft")])
        self.assertEqual(split(only(found)), {"billed": 800, "in_draft": 200})
        self.assertEqual(only(found).draft_above_price, 80000)
        self.assertEqual(list(only(found).reasons), ["DRAFT_ABOVE_PRICE", "IN_DRAFT", "PART_BILLED"])

    def test_draft_above_price_is_what_posting_the_drafts_would_add(self):
        for posted, draft, above, more in (
            ("-200", "1200", 0, 0),  # bills the credited amount again
            ("-200", "1300", 0, 10000),
            ("1000", "200", 0, 20000),
            ("1200", "200", 20000, 20000),
            ("1200", "-300", 20000, 0),
        ):
            with self.subTest(posted=posted, draft=draft):
                lines = [("credit" if amount.startswith("-") else "work", amount) for amount in (posted, draft)]
                result = only(run([job()], [invoice("900", lines[0]), invoice("901", lines[1], status="draft")]))
                self.assertEqual((result.billed_above_price, result.draft_above_price), (above, more))
                after = only(run([job()], [invoice("900", lines[0]), invoice("901", lines[1])]))
                self.assertEqual(max(after.billed_above_price - above, 0), more)

    def test_missing_order_is_still_listed_on_a_full_draft(self):
        found = run([job(po_required="yes")], [invoice("900", ("work", "1000"), status="draft")])
        self.assertEqual((split(only(found)), list(only(found).reasons)), ({"in_draft": 1000}, ["IN_DRAFT", "PO_MISSING"]))

    def test_draft_credit_holds_the_amount_it_opens(self):
        found = run([job()], [invoice("900", ("work", "1000"), ("credit", "-100"), status="draft")])
        self.assertEqual(split(only(found)), {"in_draft": 900, "check_first": 100})


class Credits(unittest.TestCase):
    def test_credit_then_billed_again(self):
        bills = [invoice("900", ("work", "1000")), invoice("901", ("credit", "-1000")), invoice("902", ("work", "1000"))]
        found = run([job()], bills)
        self.assertEqual((split(only(found)), only(found).reasons), ({"billed": 1000}, {}))

    def test_credit_larger_than_billing(self):
        found = run([job()], [invoice("900", ("credit", "-200"))])
        self.assertEqual((split(only(found)), only(found).net_posted), ({"check_first": 1000}, -20000))

    def test_zero_credit_is_ignored(self):
        self.assertEqual(split(only(run([job()], [invoice("900", ("credit", "0"))]))), {"ready": 1000})


class Voids(unittest.TestCase):
    def test_void_replaced_in_full(self):
        found = run([job()], [invoice("900", ("work", "1000"), status="void"), invoice("901", ("work", "1000"))])
        self.assertEqual((split(only(found)), only(found).reasons), ({"billed": 1000}, {}))

    def test_void_replaced_by_a_draft(self):
        bills = [invoice("900", ("work", "1000"), status="void"), invoice("901", ("work", "1000"), status="draft")]
        self.assertEqual(list(only(run([job()], bills)).reasons), ["IN_DRAFT"])

    def test_void_total_and_lines_are_not_checked(self):
        header, _ = invoice("900", status="void", total="", job="")
        line = {"invoice": "900", "line": "1", "job": "1", "type": "nonsense", "amount": "12x"}
        found = run([job()], [(header, [line])])
        self.assertEqual((codes(found), list(only(found).reasons)), ([], ["VOID_NOT_REPLACED"]))
        self.assertEqual(found.invoice_money["unreadable_rows"], 1)


class OrdersAndSignOff(unittest.TestCase):
    def reasons(self, **changes):
        return list(only(run([job(**changes)], [])).reasons)

    def test_order(self):
        self.assertEqual(self.reasons(po_required="yes", po_on_file="no"), ["PO_MISSING"])
        self.assertEqual(self.reasons(po_required="YES", po_on_file="Y"), [])
        self.assertEqual(self.reasons(po_required="no", po_on_file="no"), [])

    def test_blank_or_unclear_holds_the_job(self):
        self.assertEqual(self.reasons(po_required="", po_on_file=""), ["PO_MISSING"])
        self.assertEqual(self.reasons(po_required="", po_on_file="yes"), [])
        self.assertEqual(self.reasons(signed_off="maybe"), ["SIGNOFF_MISSING"])

    def test_every_reason_is_listed(self):
        found = run(
            [job(po_required="yes", signed_off="no")],
            [invoice("900", ("work", "100"), status="void"), invoice("901", ("work", "50"), job="")],
        )
        expected = ["PO_MISSING", "SIGNOFF_MISSING", "UNLINKED_INVOICE", "VOID_NOT_REPLACED"]
        self.assertEqual(list(only(found).reasons), expected)

    def test_nothing_is_held_once_billed(self):
        found = run([job(po_required="yes", signed_off="no")], [invoice("900", ("work", "1000"))])
        self.assertEqual(only(found).reasons, {})

    def test_checks_are_skipped_without_the_columns(self):
        bare = [{key: value for key, value in job().items() if key not in ("po_on_file", "signed_off")}]
        found = run(bare, [])
        self.assertEqual(split(only(found)), {"ready": 1000})
        self.assertEqual(len(found.checks_not_run), 2)


class NoCharge(unittest.TestCase):
    def test_nothing_due(self):
        found = run([job(kind="no_charge", price="", po_required="yes", signed_off="no")], [])
        self.assertEqual((only(found).should_be_billed, only(found).reasons, found.problems), (0, {}, []))

    def test_billed_anyway(self):
        found = run([job(kind="No_Charge")], [invoice("900", ("work", "120"))])
        self.assertEqual((only(found).billed_above_price, list(only(found).reasons)), (12000, ["NO_CHARGE_BILLED"]))


class Customers(unittest.TestCase):
    def test_capitals_and_spaces_do_not_matter(self):
        found = run([job(customer="Gem  Stone")], [invoice("900", ("work", "400"), customer=" gem stone ")])
        self.assertEqual(split(only(found)), {"billed": 400, "ready": 600})

    def test_invoice_for_another_customers_job_holds_both(self):
        jobs = [job("1", customer="Gem"), job("2", customer="Fir")]
        found = run(jobs, [invoice("900", ("work", "1000"), job="1", customer="Fir")])
        gem, fir = found.jobs
        self.assertEqual((split(gem), list(gem.reasons)), ({"billed": 1000}, ["CUSTOMER_DIFFERS"]))
        self.assertEqual((split(fir), list(fir.reasons)), ({"check_first": 1000}, ["CUSTOMER_DIFFERS"]))

    def test_two_jobs_one_unlinked_invoice(self):
        found = run([job("1", price="800"), job("2", price="800")], [invoice("900", ("work", "800"), job="")])
        self.assertEqual([split(result) for result in found.jobs], [{"check_first": 800}, {"check_first": 800}])
        self.assertEqual([(c.open, c.could_cover, c.at_least) for c in found.customers], [(160000, 80000, 80000)])

    def test_unlinked_credit_holds_but_covers_nothing(self):
        found = run([job()], [invoice("900", ("credit", "-50"), job="")])
        self.assertEqual((split(only(found)), found.customers), ({"check_first": 1000}, []))

    def test_unlisted_job_counts_towards_could_cover(self):
        found = run([job()], [invoice("900", ("work", "300"), job="77", status="draft")])
        self.assertEqual([(c.open, c.at_least) for c in found.customers], [(100000, 70000)])

    def test_unlinked_tax_only_line_is_nothing(self):
        found = run([job()], [invoice("900", ("tax", "13"), job="")])
        self.assertEqual((split(only(found)), found.problems), ({"ready": 1000}, []))


class Firms(unittest.TestCase):
    def test_same_numbers_in_two_firms_are_kept_apart(self):
        jobs = [{"firm": firm, **job()} for firm in ("A", "B")]
        header, lines = invoice("900", ("work", "1000"))
        found = run(jobs, [({"firm": "B", **header}, [{"firm": "B", **line} for line in lines])])
        self.assertEqual([split(result) for result in found.jobs], [{"ready": 1000}, {"billed": 1000}])


class BadRows(unittest.TestCase):
    def held(self, *bills, **options):
        found = run([job()], list(bills), **options)
        self.assertEqual(split(only(found)), {"check_first": 1000})
        self.assertIn("PROBLEM_INVOICE", only(found).reasons)
        return codes(found)

    def test_bad_invoice_cells(self):
        for change, code in (
            ({"customer": ""}, "MISSING_CUSTOMER"),
            ({"date": "05/12/2026"}, "BAD_DATE"),
            ({"date": ""}, "BAD_DATE"),
            ({"recorded": ""}, "BAD_DATE"),
            ({"status": "sent"}, "BAD_STATUS"),
            ({"total": "1,000.00"}, "BAD_AMOUNT"),
        ):
            with self.subTest(change):
                bill = invoice("900", ("work", "1000"), **change)
                self.assertEqual(self.held(bill), sorted(["INVOICE_HAS_PROBLEM", code]))

    def test_bad_line_cells(self):
        for line, code in (
            (("refund", "1000"), "BAD_TYPE"),
            (("work", "-1000"), "BAD_SIGN"),
            (("deposit", "-1000"), "BAD_SIGN"),
            (("credit", "1000"), "BAD_SIGN"),
            (("deposit_applied", "1000"), "BAD_SIGN"),
        ):
            with self.subTest(line):
                self.assertEqual(self.held(invoice("900", line)), [code, "LINE_HAS_PROBLEM"])

    def test_total_one_cent_out(self):
        self.assertEqual(self.held(invoice("900", ("work", "1000"), total="1000.01")), ["INVOICE_HAS_PROBLEM", "NOT_TIED"])

    def test_invoice_and_line_name_different_jobs(self):
        bill = invoice("900", ("work", "1000", "2"), job="1")
        found = run([job("1"), job("2")], [bill])
        self.assertEqual([split(result) for result in found.jobs], [{"check_first": 1000}] * 2)
        self.assertEqual(codes(found), ["INVOICE_HAS_PROBLEM", "JOB_CONFLICT"])

    def test_line_without_its_invoice(self):
        stray = {"invoice": "999", "line": "1", "job": "1", "type": "work", "amount": "1000"}
        self.assertEqual(self.held(extra_lines=[stray]), ["NO_INVOICE"])
        self.assertEqual(self.held(extra_lines=[{**stray, "invoice": ""}]), ["MISSING_ID"])

    def test_held_back_invoice_with_no_job_number_holds_the_customer(self):
        self.held(invoice("900", ("work", "300"), job="", status="sent"))
        other = run([job()], [invoice("900", ("work", "300"), job="", status="sent", customer="Fir")])
        self.assertEqual(split(only(other)), {"ready": 1000})

    def test_invoice_that_does_not_add_up_holds_every_job_of_the_customer(self):
        bill = invoice("900", ("work", "1000", "1"), total="2000")
        found = run([job("1"), job("2"), job("3", customer="Fir")], [bill])
        self.assertEqual([split(result) for result in found.jobs], [{"check_first": 1000}] * 2 + [{"ready": 1000}])

    def test_invoice_with_an_unreadable_amount_holds_every_job_of_the_customer(self):
        bad_line = invoice("900", ("work", "1000"))
        bad_line[1][0]["amount"] = "?"
        twice = invoice("900", ("work", "1000"))
        for bills in ([invoice("900", ("work", "1000"), total="?")], [bad_line], [twice, ({**twice[0], "total": "5"}, [])]):
            with self.subTest(bills):
                found = run([job("1"), job("2")], bills)
                self.assertEqual([split(result) for result in found.jobs], [{"check_first": 1000}] * 2)

    def test_wrong_state_on_an_invoice_that_names_its_job_holds_that_job_only(self):
        found = run([job("1"), job("2")], [invoice("900", ("work", "1000"), status="sent")])
        self.assertEqual([split(result) for result in found.jobs], [{"check_first": 1000}, {"ready": 1000}])

    def test_job_number_on_a_tax_line_names_nothing(self):
        bill = invoice("900", ("work", "50", "7"), ("tax", "6.50", "1"), job="", customer="Fir", status="sent")
        found = run([job()], [bill])
        self.assertEqual((split(only(found)), found.customers), ({"ready": 1000}, []))

    def test_held_back_invoice_with_only_a_tax_line_holds_the_customer(self):
        self.held(invoice("900", ("tax", "6.50", "1"), job="", status="sent"))

    def test_invoice_without_a_number_holds_its_job(self):
        self.held(invoice("", total="1000"))

    def test_problem_invoice_is_listed_even_when_nothing_is_open(self):
        found = run([job()], [invoice("900", ("work", "1000")), invoice("901", ("work", "1000"), total="1")])
        self.assertEqual((split(only(found)), list(only(found).reasons)), ({"billed": 1000}, ["PROBLEM_INVOICE"]))

    def test_unreadable_amount_makes_the_minimum_unknown(self):
        found = run([job()], [invoice("900", ("work", "1000"), total="?")])
        self.assertEqual([(c.could_cover, c.at_least) for c in found.customers], [(None, 0)])

    def test_bad_job_rows(self):
        for change, code in (
            ({"customer": ""}, "MISSING_CUSTOMER"),
            ({"finished": "2026-13-01"}, "BAD_DATE"),
            ({"recorded": ""}, "BAD_DATE"),
            ({"price": ""}, "BAD_AMOUNT"),
            ({"price": "-5"}, "BAD_AMOUNT"),
            ({"kind": "free"}, "BAD_KIND"),
            ({"job": ""}, "MISSING_ID"),
        ):
            with self.subTest(change):
                found = run([{**job(), **change}], [])
                self.assertEqual((found.jobs, codes(found), totals(found)["unusable_job_rows"]), ([], [code], 1))

    def test_price_of_an_unfinished_job_is_not_checked(self):
        found = run([job(finished="", recorded="", price="", kind="?")], [])
        self.assertEqual((found.problems, found.unfinished_jobs), ([], 1))


class Corners(unittest.TestCase):
    """Cases that only the random tests, or no test at all, noticed when the rules were broken on purpose."""

    def test_late_invoice_of_one_firm_leaves_the_same_number_in_another_alone(self):
        late = invoice("900", firm="A", recorded="2026-12-20")
        stray = {"firm": "B", "invoice": "900", "line": "1", "job": "1", "type": "work", "amount": "400"}
        found = run([job(firm="B")], [late], extra_lines=[stray])
        self.assertEqual((split(only(found)), codes(found)), ({"check_first": 1000}, ["NO_INVOICE"]))

    def test_line_without_a_firm_holds_the_job_it_may_be_for(self):
        stray = {"firm": "", "invoice": "900", "line": "1", "job": "1", "type": "work", "amount": "1000"}
        found = run([job(firm="A")], [invoice("901", firm="A", job="")], extra_lines=[stray])
        self.assertEqual((split(only(found)), codes(found)), ({"check_first": 1000}, ["MISSING_ID"]))

    def test_rows_that_differ_only_in_an_unknown_column_are_exact_duplicates(self):
        header, lines = invoice("900", ("work", "1000"))
        found = run([job()], [({**header, "memo": "sent"}, lines), ({**header, "memo": "sent again"}, [])])
        self.assertEqual((split(only(found)), codes(found)), ({"billed": 1000}, ["DUPLICATE_DROPPED"]))

    def test_two_equal_rows_and_a_different_one_are_all_conflicting(self):
        header, lines = invoice("900", ("work", "600"))
        found = run([job()], [(header, lines), (header, []), ({**header, "total": "1000"}, [])])
        self.assertEqual(split(only(found)), {"check_first": 1000})
        self.assertEqual(codes(found), ["CONFLICTING_DUPLICATE"] * 3 + ["INVOICE_HAS_PROBLEM"])

    def test_unfinished_job_counts_as_listed_without_a_recorded_column(self):
        jobs = [job("1", finished="2026-12-20"), job("2", price="500")]
        found = run([{k: v for k, v in row.items() if k != "recorded"} for row in jobs], [invoice("900", ("deposit", "300"))])
        self.assertEqual((found.invoice_money["unfinished_jobs"], found.customers), (30000, []))

    def test_blank_price_is_fine_until_the_job_is_finished(self):
        found = run([job(finished="2026-12-20", price="")], [invoice("900", ("deposit", "300"))])
        self.assertEqual((found.problems, found.invoice_money["unfinished_jobs"]), ([], 30000))

    def test_one_comma_too_many_is_a_problem_row(self):
        header, lines = invoice("900", ("work", "1000"))
        found = run([job()], [(list(header), []), (list(header.values()) + [""], lines)])
        self.assertEqual(split(only(found)), {"check_first": 1000})
        self.assertIn("WRONG_CELL_COUNT", codes(found))

    def test_invoice_with_a_total_and_no_lines(self):
        found = run([job()], [invoice("900", total="1000", status="draft")])
        self.assertEqual((split(only(found)), codes(found)), ({"check_first": 1000}, ["NOT_TIED"]))

    def test_tax_line_with_a_job_number_is_still_tax(self):
        found = run([job()], [invoice("900", ("work", "500", "1"), ("tax", "65", "1"))])
        self.assertEqual((split(only(found)), found.invoice_money["tax"]), ({"billed": 500, "ready": 500}, 6500))

    def test_credit_note_with_tax_and_no_lines_file(self):
        bills = [invoice("900", total="1130", tax="130"), invoice("901", total="-113", tax="-13")]
        found = run([job()], bills, lines_file=False)
        self.assertEqual(split(only(found)), {"billed": 900, "check_first": 100})
        self.assertEqual(list(only(found).reasons), ["CREDITED", "PART_BILLED"])

    def test_deposit_taken_off_on_a_draft(self):
        bills = [invoice("900", ("deposit", "300"))]
        bills += [invoice("901", ("work", "1000"), ("deposit_applied", "-500"), status="draft")]
        found = run([job()], bills)
        self.assertEqual(split(only(found)), {"billed": 300, "in_draft": 500, "check_first": 200})
        self.assertIn("DEPOSIT_NOT_FOUND", only(found).reasons)

    def test_void_still_counts_when_part_is_posted(self):
        found = run([job()], [invoice("900", ("work", "300")), invoice("901", ("work", "700"), status="void")])
        self.assertEqual(split(only(found)), {"billed": 300, "check_first": 700})

    def test_invoice_naming_another_customers_unfinished_job(self):
        jobs = [job("1"), job("2", customer="Fir", finished="", recorded="")]
        found = run(jobs, [invoice("900", ("work", "1000"), job="2")])
        self.assertEqual((split(only(found)), list(only(found).reasons)), ({"check_first": 1000}, ["CUSTOMER_DIFFERS"]))
        self.assertEqual(found.customers[0].could_cover, 100000)

    def test_draft_on_a_fully_billed_job_is_still_noted(self):
        found = run([job()], [invoice("900", ("work", "1000")), invoice("901", ("work", "200"), status="draft")])
        self.assertEqual(list(only(found).reasons), ["DRAFT_ABOVE_PRICE", "IN_DRAFT"])

    def test_no_charge_job_with_a_price_of_zero_raises_no_question(self):
        self.assertEqual(only(run([job(kind="no_charge", price="0")], [])).reasons, {})

    def test_broken_row_holds_the_job_it_names_and_not_one_with_a_shorter_number(self):
        header, _ = invoice("900", job="101", customer="Fir")
        rows = [(list(header), []), (list(header.values()) + ["extra"], [])]
        found = run([job("10"), job("101", customer="Fir")], rows)
        self.assertEqual([split(result) for result in found.jobs], [{"ready": 1000}, {"check_first": 1000}])

    def test_held_back_invoice_counts_for_the_customer_whose_job_it_names(self):
        found = run([job()], [invoice("900", ("work", "700"), customer="Gem Ltd", status="sent")])
        self.assertEqual([(c.customer, c.could_cover, c.at_least) for c in found.customers], [("Gem", 70000, 30000)])


class AlreadyBilledSomewhere(unittest.TestCase):
    """A review found that these jobs were shown as ready to bill although the files hint at a bill."""

    def test_two_jobs_billed_on_one_job_number(self):
        for bills in (
            [invoice("900", ("work", "1000")), invoice("901", ("work", "1000"))],
            [invoice("900", ("work", "2000"), status="draft")],
            [invoice("900", ("work", "1000"), ("work", "1000"))],
        ):
            found = run([job("1"), job("2")], bills)
            self.assertEqual(split(found.jobs[1]), {"check_first": 1000})
            self.assertEqual(found.jobs[1].reasons, {"BILLED_ELSEWHERE": ["job 1"]})
            self.assertEqual([(c.could_cover, c.at_least) for c in found.customers], [(100000, 0)])

    def test_billing_on_a_no_charge_job_may_be_for_another(self):
        found = run([job("1", kind="no_charge"), job("2")], [invoice("900", ("work", "1000"))])
        self.assertEqual(split(found.jobs[1]), {"check_first": 1000})

    def test_billing_above_price_holds_no_other_customer(self):
        bills = [invoice("900", ("work", "1000")), invoice("901", ("work", "1000"))]
        found = run([job("1"), job("2", customer="Fir")], bills)
        self.assertEqual((split(found.jobs[1]), found.customers), ({"ready": 1000}, []))

    def test_job_numbers_that_look_alike_are_a_question(self):
        for listed, written in (
            ("0101", "101"), ("J-102", "j102"), ("101", "101.0"), ("101", "101.00"), ("101", "WO 101"),
            ("J102", "j-0102"), ("101", "100/101"), ("101", "100,101"), ("101", "100 & 101"), ("0", "00"),
        ):
            with self.subTest(written):
                found = run([job(listed)], [invoice("900", ("work", "600"), job=written, customer="Gem Ltd")])
                self.assertEqual(split(only(found)), {"check_first": 1000})
                self.assertEqual(only(found).reasons, {"SIMILAR_NUMBER": ["900"]})
                self.assertEqual([(c.could_cover, c.at_least) for c in found.customers], [(60000, 40000)])

    def test_job_numbers_that_do_not_look_alike(self):
        for listed, written in (("101", "1010"), ("101", "1101"), ("J101", "K101"), ("101", "-"), ("-", "--"), ("10", "1")):
            with self.subTest(written):
                found = run([job(listed)], [invoice("900", ("work", "600"), job=written, customer="Fir")])
                self.assertEqual((split(only(found)), only(found).reasons), ({"ready": 1000}, {}))

    def test_a_number_that_is_listed_is_never_similar(self):
        found = run([job("101"), job("0101", customer="Fir")], [invoice("900", ("work", "1000"), job="101")])
        self.assertEqual([(r.job, split(r)) for r in found.jobs], [("0101", {"ready": 1000}), ("101", {"billed": 1000})])

    def test_held_back_invoice_with_a_similar_number(self):
        found = run([job("0101")], [invoice("900", ("work", "1000"), job="101", status="partly paid", customer="Fir")])
        self.assertEqual((split(only(found)), list(only(found).reasons)), ({"check_first": 1000}, ["PROBLEM_INVOICE"]))

    def test_invoice_dated_later_without_a_recorded_column(self):
        header, lines = invoice("900", ("work", "1000"), date="2026-12-31")
        del header["recorded"]
        found = run([job()], [(header, lines)])
        self.assertEqual(split(only(found)), {"in_draft": 1000})
        self.assertEqual(list(only(found).reasons), ["DATED_LATER", "IN_DRAFT"])

    def test_invoices_recorded_later_are_named_and_change_nothing(self):
        late = {"recorded": "2026-12-20"}
        bills = [invoice("900", ("work", "600"), ("tax", "78", "2"), job="", **late), invoice("901", ("work", "1", "3"), job="", **late)]
        bills[0][1][0]["job"] = "1"
        bills += [invoice("902", ("work", "0", "2"), job="2", status="void", **late), invoice("903", job="2", status="draft", **late)]
        found = run([job("1"), job("2"), job("3")], bills)
        self.assertEqual([result.invoiced_later for result in found.jobs], [["900"], ["903"], ["901"]])
        self.assertEqual([split(result) for result in found.jobs], [{"ready": 1000}] * 3)
        self.assertEqual((found.problems, found.customers), ([], []))

    def test_broken_row_that_shows_the_customer_holds_all_their_jobs(self):
        header, _ = invoice("900", job="", customer="GEM")
        rows = [(list(header), []), (list(header.values()) + ["000.00"], [])]
        found = run([job("501"), job("502"), job("503", customer="Fir")], rows)
        self.assertEqual([split(r) for r in found.jobs], [{"check_first": 1000}, {"check_first": 1000}, {"ready": 1000}])
        self.assertEqual([(c.customer, c.could_cover, c.at_least) for c in found.customers], [("Gem", None, 0)])

    def test_the_minimum_allows_for_a_price_cut(self):
        bills = [invoice("900", ("work", "1000")), invoice("901", ("credit", "-400")), invoice("902", ("work", "100"), job="")]
        found = run([job()], bills)
        self.assertEqual([(c.open, c.could_cover, c.at_least) for c in found.customers], [(40000, 50000, 0)])

    def test_the_minimum_allows_for_a_deposit_that_is_missing(self):
        bills = [invoice("900", ("work", "1000"), ("deposit_applied", "-300")), invoice("902", ("work", "50"), job="")]
        found = run([job()], bills)
        self.assertEqual([(c.open, c.could_cover, c.at_least) for c in found.customers], [(30000, 35000, 0)])

    def test_the_minimum_allows_for_tax_below_zero(self):
        for tax, cover in (("-130", 113000), ("130", 100000), ("", None), ("?", None)):
            bills = [invoice("900", total="1000", tax=tax, status="sent")]
            found = run([job(), job("2")], bills, lines_file=False)
            self.assertEqual([c.could_cover for c in found.customers], [cover], tax)
        bills = [invoice("900", ("work", "300"), total="1000", tax="-130", status="sent")]
        self.assertEqual([c.could_cover for c in run([job()], bills).customers], [113000])
        bills = [invoice("900", ("work", "300"), tax="?", status="sent")]
        self.assertEqual([c.could_cover for c in run([job()], bills).customers], [30000])

    def test_credit_with_no_job_number_is_noted_on_billed_jobs(self):
        found = run([job(), job("2")], [invoice("900", ("work", "1000")), invoice("901", ("credit", "-1000"), job="")])
        self.assertEqual(found.jobs[0].reasons, {"LOOSE_CREDIT": ["901"]})
        self.assertEqual(list(found.jobs[1].reasons), ["UNLINKED_INVOICE"])


class TaxOnTheInvoiceRow(unittest.TestCase):
    def check(self, tax, *lines, total="1130"):
        return run([job()], [invoice("900", *(lines or [("work", "1000")]), total=total, tax=tax)])

    def test_lines_that_leave_out_exactly_the_tax(self):
        found = self.check("130")
        self.assertEqual((split(only(found)), found.problems), ({"billed": 1000}, []))
        self.assertEqual((found.invoice_money["tax"], found.rows["lines"]["read"]), (13000, 1))

    def test_any_other_gap_is_still_a_question(self):
        for tax, lines in (("129", ()), ("", ()), ("130", [("work", "1000"), ("tax", "0")])):
            with self.subTest(tax=tax, lines=lines):
                self.assertEqual(codes(self.check(tax, *lines))[-1], "NOT_TIED")

    def test_tax_is_not_added_twice(self):
        found = self.check("130", ("work", "1000"), ("tax", "130"))
        self.assertEqual((split(only(found)), found.invoice_money["tax"]), ({"billed": 1000}, 13000))


class UnusableInvoices(unittest.TestCase):
    """An invoice that cannot be used must not free a job that the same invoice in good order would hold."""

    def held(self, jobs, bills, **more):
        """Job numbers with an open amount in check first."""
        return [result.job for result in run(jobs, bills, **more).jobs if result.check_first]

    def test_made_out_to_another_customer(self):
        for finished in ("2026-12-01", ""):
            jobs = [job("1", finished=finished, recorded=finished), job("2", customer="Fir"), job("3", customer="Kite")]
            for status in ("posted", "sent"):
                with self.subTest(finished=finished, status=status):
                    bills = [invoice("900", ("work", "400"), customer="Fir", status=status)]
                    self.assertEqual(self.held(jobs, bills), ["1", "2"] if finished else ["2"])

    def test_more_money_than_the_job_has_room_for(self):
        jobs = [job("1"), job("2"), job("3", customer="Fir")]
        for bills, expected in (
            ([("2000", "sent")], ["1", "2"]),
            ([("1000.01", "sent")], ["1", "2"]),
            ([("1000", "sent")], ["1"]),
            ([("400", "posted"), ("600.01", "sent")], ["1", "2"]),
            ([("400", "posted"), ("600", "sent")], ["1"]),
            ([("400", "draft"), ("600.01", "sent")], ["1", "2"]),
            ([("600", "sent"), ("600", "sent")], ["1", "2"]),
        ):
            with self.subTest(bills):
                made = [invoice(str(n), ("work", amount), status=state) for n, (amount, state) in enumerate(bills, 900)]
                self.assertEqual(self.held(jobs, made), expected)

    def test_a_credit_does_not_hide_the_excess(self):
        for status in ("draft", "sent"):
            credit = invoice("901", ("credit", "-500"), status=status)
            bills = [invoice("900", ("work", "1200"), status="sent"), credit]
            self.assertEqual(self.held([job("1"), job("2")], bills), ["1", "2"], status)

    def test_lines_without_an_invoice_count_together(self):
        stray = [{"invoice": "999", "line": str(n), "job": "1", "type": "work", "amount": "600"} for n in (1, 2)]
        self.assertEqual(self.held([job("1"), job("2")], [], extra_lines=stray), ["1", "2"])
        self.assertEqual(self.held([job("1"), job("2")], [], extra_lines=stray[:1]), ["1"])
        stray[1]["type"] = "tax"
        self.assertEqual(self.held([job("1"), job("2")], [], extra_lines=stray), ["1"])

    def test_without_a_lines_file(self):
        for total, tax, expected in (
            ("1130", "130", ["1"]),
            ("1130", "129.99", ["1", "2"]),
            ("1130", "?", ["1", "2"]),
            ("1000", "?", ["1"]),
            ("?", "0", ["1", "2"]),
        ):
            with self.subTest(total=total, tax=tax):
                bills = [invoice("900", total=total, tax=tax, status="sent")]
                self.assertEqual(self.held([job("1"), job("2")], bills, lines_file=False), expected)

    def test_an_invoice_that_does_not_add_up_holds_the_jobs_of_both_customers(self):
        jobs = [job("1"), job("2"), job("3", customer="Fir"), job("4", customer="Kite")]
        bills = [invoice("900", ("work", "400"), total="2000", customer="Fir")]
        self.assertEqual(self.held(jobs, bills), ["1", "2", "3"])

    def test_no_customer_on_the_invoice(self):
        jobs = [job("1"), job("2"), job("3", customer="Fir"), job("4", customer="Fir"), job("5", customer="Kite")]
        for lines, expected in (
            ([("work", "400", "1")], ["1"]),
            ([("work", "400", "1"), ("work", "100")], ["1", "2"]),  # the second line may be for job 2
            ([("work", "400", "1"), ("work", "100", "3")], ["1", "2", "3", "4"]),  # one of the two is not the customer
            ([("work", "400")], []),
        ):
            with self.subTest(lines):
                self.assertEqual(self.held(jobs, [invoice("900", *lines, job="", customer="")]), expected)

    def test_the_rows_behind_it_are_named(self):
        stray = {"invoice": "", "line": "1", "job": "1", "type": "work", "amount": "900"}
        bills = [invoice("900", ("work", "400"), status="sent"), invoice("901", ("work", "0"), status="sent")]
        found = run([job("1"), job("2")], bills, extra_lines=[stray])
        self.assertEqual(found.jobs[0].reasons, {"PROBLEM_INVOICE": ["900", "901", "lines row 4"]})
        self.assertEqual(found.jobs[1].reasons, {"PROBLEM_INVOICE": ["900", "lines row 4"]})


class TaxShownTwice(unittest.TestCase):
    """The tax column of an invoice against its tax lines, when there is a lines file."""

    def check(self, *lines, tax, **more):
        found = run([job()], [invoice("900", *lines, tax=tax, **more)])
        return split(only(found)), [code for code in codes(found) if code != "INVOICE_HAS_PROBLEM"]

    def test_the_same_tax(self):
        self.assertEqual(self.check(("work", "1000"), ("tax", "130"), tax="130"), ({"billed": 1000}, []))
        self.assertEqual(self.check(("work", "1000"), ("tax", "50"), ("tax", "80"), tax="130"), ({"billed": 1000}, []))
        self.assertEqual(self.check(("work", "1000"), tax="130", total="1130"), ({"billed": 1000}, []))
        self.assertEqual(self.check(("credit", "-100"), ("tax", "-13"), tax="-13"), ({"check_first": 1000}, []))

    def test_different_tax_holds_the_invoice(self):
        for lines, tax in (
            ([("work", "1130")], "130"),  # the lines include the tax
            ([("work", "500"), ("tax", "65")], "65.01"),
            ([("work", "500"), ("tax", "65")], "0"),
            ([("credit", "-100"), ("tax", "-13")], "13"),
        ):
            with self.subTest(tax=tax):
                self.assertEqual(self.check(*lines, tax=tax), ({"check_first": 1000}, ["TAX_DIFFERS"]))

    def test_nothing_to_compare(self):
        for tax in ("", "?"):
            self.assertEqual(self.check(("work", "500"), ("tax", "65"), tax=tax), ({"billed": 500, "ready": 500}, []))

    def test_a_void_invoice_is_not_checked(self):
        self.assertEqual(self.check(("work", "500"), ("tax", "65"), tax="0", status="void"), ({"check_first": 1000}, []))

    def test_only_when_the_lines_add_up(self):
        self.assertEqual(self.check(("work", "500"), ("tax", "65"), tax="0", total="1"), ({"check_first": 1000}, ["NOT_TIED"]))

    def test_together_with_two_job_numbers(self):
        answer = self.check(("work", "500", "7"), ("tax", "65"), tax="0")
        self.assertEqual(answer, ({"check_first": 1000}, ["JOB_CONFLICT", "TAX_DIFFERS"]))


class RecordedLater(unittest.TestCase):
    """The remark of rule 2.1."""

    def later(self, jobs, bills, **more):
        found = run(jobs, bills, **more)
        return [result.invoiced_later for result in found.jobs], [invoice for _, _, invoice in found.later_without_job]

    def bill(self, number, *lines, **more):
        return invoice(number, *(lines or [("work", "400")]), recorded="2026-12-20", **more)

    def test_a_fully_billed_job_keeps_the_remark(self):
        self.assertEqual(self.later([job()], [invoice("900", ("work", "1000")), self.bill("901")]), ([["901"]], []))

    def test_an_invoice_without_a_number_is_named_by_its_row(self):
        self.assertEqual(self.later([job()], [invoice("900", ("work", "1")), self.bill("")]), ([["invoices row 3"]], []))

    def test_void_rows_say_nothing_in_any_order(self):
        bills = [self.bill("900"), self.bill("900", job="2", status="Void")]
        for order in (bills, bills[::-1]):
            order = [(header, lines if n == 0 else []) for n, (header, lines) in enumerate(order)]
            self.assertEqual(self.later([job("1"), job("2")], order), ([["900"], []], []))

    def test_no_job_number(self):
        self.assertEqual(self.later([job()], [self.bill("900", job="")]), ([[]], ["900"]))
        self.assertEqual(self.later([job()], [self.bill("900", job="", total="5")], lines_file=False), ([[]], ["900"]))
        in_draft = invoice("901", ("work", "1000"), status="draft")
        self.assertEqual(self.later([job()], [self.bill("900", job=""), in_draft]), ([[]], ["900"]))
        part = self.bill("900", ("work", "5", "1"), ("work", "5"), job="")
        self.assertEqual(self.later([job()], [part]), ([["900"]], ["900"]))

    def test_no_job_number_and_nothing_to_warn_about(self):
        for bills in (
            [self.bill("900", job="", customer="Fir")],
            [self.bill("900", ("work", "5", "1"), ("tax", "1"), job="")],
            [self.bill("900", ("work", "5", "1"), ("work", "0"), job="")],
            [self.bill("900", job="", status="void")],
            [self.bill("900", job="77")],
            [self.bill("900", job=""), invoice("901", ("work", "1000"))],
        ):
            with self.subTest(bills):
                self.assertEqual(self.later([job()], bills)[1], [])


class Spelling(unittest.TestCase):
    def test_firm_names_ignore_capitals(self):
        header, lines = invoice("900", ("work", "1000"), firm="NORTH ")
        found = run([job(firm="North")], [(header, [{"firm": "north", **line} for line in lines])])
        self.assertEqual((only(found).firm, split(only(found))), ("North", {"billed": 1000}))

    def test_firms_are_listed_in_one_order_however_they_are_written(self):
        for first in ("a", "A"):
            jobs = [{"firm": firm, **job(number)} for firm, number in ((first, "1"), ("B", "1"), ("A", "2"))]
            bills = [({"firm": firm, **invoice("900", ("work", "5"), job="")[0]}, []) for firm in ("B", "A")]
            found = run(jobs, [(header, [{"firm": header["firm"], **line} for line in invoice("900", ("work", "5"))[1]]) for header, _ in bills])
            self.assertEqual([result.firm.upper() for result in found.jobs], ["A", "A", "B"])
            self.assertEqual([customer.firm.upper() for customer in found.customers], ["A", "B"])

    def test_an_accent_can_be_stored_in_two_ways(self):
        found = run([job(customer="Caf\u00e9")], [invoice("900", ("work", "1000"), customer="Cafe\u0301")])
        self.assertEqual((split(only(found)), found.problems), ({"billed": 1000}, []))


class WhiteSpace(unittest.TestCase):
    def test_fixed_spaces_are_trimmed_like_any_other(self):
        found = run([job(customer="\u00a0Gem ")], [invoice("900\u00a0", ("work", "400"), customer="\tGem")])
        self.assertEqual((split(only(found)), only(found).reasons.keys()), ({"billed": 400, "ready": 600}, {"PART_BILLED"}))
        self.assertEqual(codes(run([job(customer="\u00a0")], [])), ["MISSING_CUSTOMER"])


class Duplicates(unittest.TestCase):
    def test_exact_duplicates_are_kept_once(self):
        bill = invoice("900", ("work", "400"))
        found = run([job(), job()], [bill, (bill[0], []), (invoice("901")[0], [])], extra_lines=bill[1])
        self.assertEqual(split(only(found)), {"billed": 400, "ready": 600})
        self.assertEqual(codes(found), ["DUPLICATE_DROPPED"] * 3)
        self.assertEqual(found.invoice_money["duplicate"], 40000)

    def test_conflicting_jobs(self):
        found = run([job(), job(price="900")], [])
        self.assertEqual((found.jobs, codes(found)), ([], ["CONFLICTING_DUPLICATE"] * 2))

    def test_a_capital_letter_is_a_difference(self):
        found = run([job(), job(customer="GEM")], [])
        self.assertEqual((found.jobs, codes(found)), ([], ["CONFLICTING_DUPLICATE"] * 2))

    def test_conflicting_invoices(self):
        found = run([job()], [invoice("900", ("work", "400")), (invoice("900", ("work", "500"))[0], [])])
        self.assertEqual(split(only(found)), {"check_first": 1000})
        self.assertEqual(found.customers[0].could_cover, 90000)
        self.assertEqual(found.invoice_money["problem"], 90000)

    def test_conflicting_lines(self):
        header, lines = invoice("900", ("work", "400"))
        found = run([job()], [(header, lines + [{**lines[0], "amount": "500"}])])
        self.assertEqual(split(only(found)), {"check_first": 1000})

    def test_blank_line_numbers_are_never_duplicates(self):
        header, lines = invoice("900", ("work", "400"), ("work", "400"))
        found = run([job()], [(header, [{**line, "line": ""} for line in lines])])
        self.assertEqual(split(only(found)), {"billed": 800, "ready": 200})


if __name__ == "__main__":
    unittest.main()
