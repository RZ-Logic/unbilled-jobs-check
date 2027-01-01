"""The command line: python -m unbilled_jobs check --as-of 2026-12-16 --data folder"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import sys
from datetime import date
from pathlib import Path

from . import __version__, words
from .files import problems_csv, result_json, review_csv, totals
from .page import report_html
from .reader import InputError, load
from .rules import HOLDING, ControlError, Review, review

LONGEST_LIST = 20  # lines printed per list; the files always hold everything


def main(arguments: list | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # a name the console cannot show must not stop the run
    options = _parser().parse_args(arguments)
    try:
        data = load(options.data, options.mapping)
        found = review(data, options.as_of, options.grace_days)
        outputs = {
            "review.csv": review_csv(found),
            "problems.csv": problems_csv(found),
            "result.json": result_json(found, options.currency),
            "report.html": report_html(found, options.currency),
        }
        ready = {options.out / name: text.encode("utf-8") for name, text in outputs.items()}
        _check_targets(options, ready, [*data.paths, *([options.mapping] if options.mapping else [])])
        options.out.mkdir(parents=True, exist_ok=True)
        _replace_together(ready)
    except (InputError, OSError, UnicodeError) as error:
        print(f"Cannot run: {words.visible(str(error))}{_earlier(options.out)}", file=sys.stderr)
        return 2
    except ControlError as error:
        print(f"Stopped, do not use any result: {error}{_earlier(options.out)}", file=sys.stderr)
        return 3
    print(summary(found, options.currency))
    print(f"\nFull report: {options.out / 'report.html'}")
    return 0


def _earlier(out: Path) -> str:
    report = out / "report.html"
    return f"\n{words.visible(str(report))} is from an earlier run." if report.exists() else ""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="unbilled_jobs", description="Compare finished jobs with invoices and say which still need billing."
    )
    parser.add_argument("--version", action="version", version=__version__)
    check = parser.add_subparsers(dest="command", required=True).add_parser("check", help="run the check")
    check.add_argument("--as-of", required=True, type=_day, metavar="YYYY-MM-DD", help="the cut-off date")
    check.add_argument("--data", required=True, type=Path, metavar="FOLDER", help="folder with the CSV files")
    check.add_argument("--mapping", type=Path, metavar="FILE", help="JSON file that explains other column names")
    check.add_argument(
        "--grace-days", type=_days, default=3, metavar="N", help="days before a job is late to bill (default 3)"
    )
    check.add_argument(
        "--out", type=Path, default=Path("unbilled-report"), metavar="FOLDER", help="where to write the results"
    )
    check.add_argument("--currency", default="C$", help="sign shown before amounts (default C$)")
    return parser


def _day(text: str) -> date:
    try:
        day = date.fromisoformat(text)
    except ValueError:
        day = None
    if day is None or day.isoformat() != text:
        raise argparse.ArgumentTypeError(f"{text!r} is not a date like 2026-12-16")
    return day


def _days(text: str) -> int:
    if not (text.isascii() and text.isdigit()):
        raise argparse.ArgumentTypeError(f"{text!r} is not a whole number of days")
    return int(text)


def _check_targets(options: argparse.Namespace, targets: dict, inputs: list) -> None:
    """Nothing is written unless everything can be, and never over a file that was read."""
    if options.out.exists() and os.path.samefile(options.out, options.data):
        raise InputError("--out must not be the data folder.")
    for target in targets:
        if not target.exists():
            continue
        if any(os.path.samefile(target, path) for path in inputs):
            raise InputError(f"{target} is one of the files being read. Choose another folder with --out.")
        try:
            target.open("r+b").close()
        except PermissionError:
            raise InputError(f"{target} cannot be replaced. If it is open in another program, close it.") from None


def _replace_together(ready: dict) -> None:
    """All the files or none, so that a folder never holds files from two runs.

    Everything that can run out of space happens before the first old file is touched.
    """
    new, old = ({path: path.with_name(f".{path.name}.{os.getpid()}.{kind}") for path in ready} for kind in ("new", "old"))
    replaced = []
    try:
        for path, content in ready.items():
            new[path].write_bytes(content)
            if path.exists():
                shutil.copy2(path, old[path])
        try:
            for path in ready:
                os.replace(new[path], path)
                replaced.append(path)
        except BaseException:  # Ctrl+C as well
            _put_back(replaced, old)
            raise
    finally:
        for path in (*new.values(), *old.values()):
            with contextlib.suppress(OSError):  # a copy left behind is no reason to call the run a failure
                path.unlink()


def _put_back(replaced: list, old: dict) -> None:
    try:
        for path in replaced:
            if old[path].exists():
                os.replace(old[path], path)
            else:
                path.unlink()
    except OSError as error:
        raise OSError(f"{error}. Do not use the files in {path.parent}: they may be from two runs") from None


def summary(found: Review, currency: str) -> str:
    total = totals(found)

    def money(cents: int | None) -> str:
        return words.money(cents, currency)

    width = max(len(money(total[name])) for name in ("should_be_billed", "billed_above_price", *words.BUCKETS))
    jobs = words.count(total["finished_jobs"], "finished job")
    lines = [f"{jobs} at the end of {found.as_of.isoformat()} (amounts before tax)", ""]
    for text in words.warnings(found):
        lines += [f"NOTE: {words.visible(text)}", ""]
    lines.append(f"  {'Should be billed':<20}{money(total['should_be_billed']):>{width}}")
    for name in reversed(words.BUCKETS):
        number = sum(1 for job in found.jobs if getattr(job, name))
        lines.append(f"    {words.BUCKETS[name]:<18}{money(total[name]):>{width}}  {words.count(number, 'job')}")
    above = sum(1 for job in found.jobs if job.billed_above_price)
    lines.append(
        f"  {'Billed above price':<20}{money(total['billed_above_price']):>{width}}  {words.count(above, 'job')}"
    )
    lines += ["", "A job can be on more than one of these lines."]
    for name in ("ready", "check_first"):
        listed = sorted((job for job in found.jobs if getattr(job, name)), key=lambda job: -getattr(job, name))
        if listed:
            lines += ["", words.BUCKETS[name]]
        for job in listed[:LONGEST_LIST]:
            codes = ", ".join(code for code in job.reasons if (code in HOLDING) == (name == "check_first"))
            who = words.visible(f"{words.job_name(job.firm, job.job)}, {job.customer}")
            lines.append(f"  {money(getattr(job, name)):>{width}}  {who}" + (f"  [{codes}]" if codes else ""))
            if words.later_invoices(job):
                lines.append(f"  {'':>{width}}  {words.visible(words.later_invoices(job))}")
        if len(listed) > LONGEST_LIST:
            lines.append(f"  and {words.count(len(listed) - LONGEST_LIST, 'smaller one')}, see review.csv")
    loose = [customer for customer in found.customers if customer.at_least]
    for customer in sorted(loose, key=lambda customer: -customer.at_least)[:LONGEST_LIST]:
        name = words.visible(customer.customer + (f" ({customer.firm})" if customer.firm else ""))
        lines += ["", f"{name}: at least {money(customer.at_least)} of {money(customer.open)} is unbilled,"]
        lines.append("  whichever jobs its unclear invoices and credits are for.")
    if len(loose) > LONGEST_LIST:
        lines += ["", f"The report lists {words.count(len(loose) - LONGEST_LIST, 'more customer')} like this."]
    unused = sum(1 for _ in {(p.file, p.row) for p in found.problems if not p.used})
    look = sum(1 for _ in {(p.file, p.row) for p in found.problems if p.used})
    lines += ["", f"Rows not used: {unused}. Counted rows that need a look: {look}. See problems.csv."]
    lines.append("Control totals agree: every invoice dollar and every row read is counted in exactly one place.")
    if found.dates_read_as:
        lines.append(f"Dates are read like this: {words.visible(found.dates_read_as)}.")
    lines += [text if text.startswith("Columns") else f"Not checked. {text}" for text in found.checks_not_run]
    return "\n".join(lines)
