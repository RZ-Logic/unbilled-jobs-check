"""Random input files, good and bad rows mixed, for the property and comparison tests.

Numbers, names and amounts come from short lists on purpose, so that rows collide often:
double bills, shared customers, repeated numbers, totals that are a cent out.
"""

import random
from pathlib import Path

from .helpers import write

CUSTOMERS = ("Gem", "Gem Ltd", "gem", "Fir", "Kite", "Caf\u00e9", "Cafe\u0301")
PRICES = (0, 50, 100, 250, 400, 800, 800, 1000)
JUNK = ("", "\u00a0", "?", "-5", "1,000", "sent", "2026-13-40", "0", "work", "yes", "1", "2")
YES_NO = ("yes", "no", "no", "", "Y", "maybe")


def make(seed: int) -> dict:
    """File name -> list of rows, header first."""
    return _Maker(random.Random(seed)).files()


def save(files: dict, folder) -> None:
    for name, rows in files.items():
        write(Path(folder), name, rows)


class _Maker:
    def __init__(self, rng: random.Random):
        self.rng = rng
        self.firms = rng.choice(((), (), ("A", "B")))
        self.with_lines = rng.random() < 0.75
        self.with_recorded = rng.random() < 0.8
        self.messy = rng.choice((0, 0, 0.03, 0.1, 0.25))  # chance that a row is damaged
        self.clean = rng.random() < 0.3  # one customer per job and no strange links
        self.tax_on_row = rng.random() < 0.25  # lines leave the tax out, the invoice row shows it
        self.with_times = rng.random() < 0.15
        self.tax_twice = self.with_lines and not self.tax_on_row and rng.random() < 0.4  # in a column and in lines
        self.unusable = 0.35 if rng.random() < 0.3 else 0  # chance that one cell makes an invoice unusable
        self.letters = "Stra\u00dfe" if rng.random() < 0.05 else ""  # in front of every job number

    def files(self) -> dict:
        self.jobs = [self.job(number) for number in range(1, self.rng.randint(1, 7) + 1)]
        self.invoices, self.lines = [], []
        for number in range(900, 900 + self.rng.randint(0, 8)):
            self.invoice(str(number))
        files = {"jobs.csv": self.table(self.jobs, drop=self.dropped_columns())}
        files["invoices.csv"] = self.table(self.invoices, empty=INVOICE_COLUMNS)
        if self.with_lines:
            drop = self.rng.choice(((), (), (), ("line",), ("job",)))
            files["lines.csv"] = self.table(self.lines, drop, empty=LINE_COLUMNS)
        return files

    def dropped_columns(self) -> tuple:
        drop = [name for name in ("kind", "po_required", "po_on_file", "signed_off") if self.rng.random() < 0.12]
        if self.rng.random() < 0.08:
            drop.append("recorded")
        return tuple(drop)

    def day(self, first: int, last: int) -> str:
        return f"2026-12-{self.rng.randint(first, last):02d}"

    def money(self, amount) -> str:
        return self.rng.choice((f"{amount:.2f}", f"{amount:.2f}", f"{amount:g}"))

    def job(self, number: int) -> dict:
        rng = self.rng
        finished = "" if rng.random() < 0.12 else self.day(8, 18)
        return {
            "firm": rng.choice(self.firms or ("",)),
            "job": self.letters + str(number if rng.random() < 0.92 else rng.randint(1, 7)),
            "customer": rng.choice(CUSTOMERS),
            "finished": finished,
            "recorded": "" if not finished else max(finished, self.day(8, 19)) if rng.random() < 0.3 else finished,
            "price": self.money(rng.choice(PRICES)),
            "kind": rng.choice(("billable",) * 6 + ("", "no_charge", "No_Charge")),
            "po_required": rng.choice(("no",) * 5 + YES_NO),
            "po_on_file": rng.choice(YES_NO),
            "signed_off": rng.choice(("yes",) * 7 + YES_NO),
        }

    def invoice(self, number: str) -> None:
        rng = self.rng
        target = rng.choice(self.jobs)
        strange = not self.clean and rng.random() < 0.35
        name = rng.choice(CUSTOMERS) if strange and rng.random() < 0.5 else target["customer"]
        job = target["job"]
        if strange and rng.random() < 0.6:
            other, caps = rng.randint(1, 7), self.letters.upper()
            forms = (f"{caps}{other}", f"{caps}0{other}", f"{other}.0", f"#{other}", f"{self.letters}{other}, {job}")
            job = rng.choice(("", "", "77", *forms))
        price = float(target["price"])
        bundled = rng.choice(self.jobs)["job"] if rng.random() < 0.15 else None
        items = [(kind, amount, job) for kind, amount in self.items(price)]
        if bundled:
            items.append(("work", rng.choice(PRICES), bundled))
        if rng.random() < 0.6:
            tax = round(sum(amount for _, amount, _ in items) * 0.13, 2)
            items.append(("tax", tax, rng.choice((job, "", ""))))
        untaxed = self.tax_on_row and rng.random() < 0.8
        total = round(sum(amount for _, amount, _ in items), 2)
        if rng.random() < self.messy / 2:
            total += rng.choice((0.01, -0.01, price))
        on_header = bundled is None and rng.random() < 0.6
        if not self.with_lines:
            on_header = True
        tax = sum(amount for kind, amount, _ in items if kind == "tax")
        if self.with_lines and rng.random() < 0.1:
            tax = rng.choice((0, tax + 0.01, -tax, 13))
        dated = self.day(5, 18)
        header = {
            "firm": target["firm"],
            "invoice": number if rng.random() < 0.95 else "900",
            "customer": name,
            "job": job if on_header else "",
            "date": dated,
            "recorded": max(dated, self.day(5, 19)) if rng.random() < 0.3 else dated,
            "status": rng.choice(("posted",) * 7 + ("Posted", "draft", "draft", "void")),
            "tax": "" if self.with_lines and rng.random() < 0.05 else self.money(tax),
            "total": self.money(total),
        }
        if rng.random() < 0.15:
            header["recorded"] = self.day(5, 15)
        if rng.random() < self.unusable:
            spoiled = rng.choice(("status", "status", "date", "tax", "invoice", "customer"))
            header[spoiled] = "" if spoiled in ("invoice", "customer") else "sent"
        self.invoices.append(header)
        for index, (kind, amount, line_job) in enumerate(items, start=1):
            if kind == "tax" and untaxed:
                continue
            self.lines.append(
                {
                    "firm": target["firm"],
                    "invoice": header["invoice"] or rng.choice(("", number)),
                    "line": str(index),
                    "job": "" if rng.random() < (0.5 if on_header else 0.1) else line_job,
                    "type": kind,
                    "amount": self.money(amount),
                }
            )

    def items(self, price: float) -> list:
        rng = self.rng
        part = rng.choice((price, price, price / 2, rng.choice(PRICES)))
        return rng.choice(
            (
                [("work", part)],
                [("work", part)],
                [("work", part), ("work", 0)],
                [("deposit", part)],
                [("work", price), ("deposit_applied", -price / 2)],
                [("credit", -part)],
                [("work", price), ("credit", -50)],
                [],
            )
        )

    def table(self, rows: list, drop: tuple = (), empty: tuple = ()) -> list:
        skipped = set(drop)
        if not self.firms:
            skipped.add("firm")
        if not self.with_recorded:
            skipped.add("recorded")
        if "total" in empty and self.with_lines and not self.tax_on_row and not self.tax_twice:
            skipped.add("tax")
        columns = [name for name in (rows[0] if rows else empty) if name not in skipped]
        made = [columns]
        for row in rows:
            cells = [self.cell(name, row[name]) for name in columns]
            made.append(cells)
            if self.rng.random() < self.messy:
                self.damage(made, cells)
        if self.rng.random() < self.messy:
            made.insert(self.rng.randint(1, len(made)), [""] * len(columns))
        return made

    def cell(self, name: str, text: str) -> str:
        if name == "firm" and self.rng.random() < 0.05:
            return text.lower()
        if name == "recorded" and text and self.with_times:
            zone = self.rng.choice(("", "", ":05Z", ":05+00", "+05:00", "-0500", " EST"))
            return f"{text}{self.rng.choice(' T')}{self.rng.randint(0, 23):02d}:30{zone}"
        return text

    def damage(self, made: list, cells: list) -> None:
        rng = self.rng
        spot = rng.randrange(len(cells))
        kind = rng.randrange(6)
        if kind == 0:
            cells[spot] = ""
        elif kind == 1:
            cells[spot] = rng.choice(JUNK)
        elif kind == 2:
            made.append(list(cells))
        elif kind == 3:
            copy = list(cells)
            copy[spot] = rng.choice(JUNK)
            made.append(copy)
        elif kind == 4:
            del cells[spot]
        else:
            cells.insert(spot, rng.choice(JUNK))


INVOICE_COLUMNS = ("firm", "invoice", "customer", "job", "date", "recorded", "status", "tax", "total")
LINE_COLUMNS = ("firm", "invoice", "line", "job", "type", "amount")
