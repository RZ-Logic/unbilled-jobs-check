"""Read the CSV files and the mapping file. Nothing here decides what a row means.

File layouts are described in docs/FILES.md.
"""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

REQUIRED = {
    "jobs": ("job", "customer", "finished", "price"),
    "invoices": ("invoice", "customer", "date", "status", "total"),
    "lines": ("invoice", "type", "amount"),
}
OPTIONAL = {
    "jobs": ("firm", "recorded", "kind", "po_required", "po_on_file", "signed_off"),
    "invoices": ("firm", "recorded", "job", "tax"),
    "lines": ("firm", "job", "line"),
}
YES = {"yes", "y", "true", "1"}
NO = {"no", "n", "false", "0"}
LINE_TYPES = ("work", "deposit", "deposit_applied", "credit", "tax")
KNOWN_WORDS = {  # what a translation in the mapping file may lead to
    "kind": ("billable", "no_charge"),
    "status": ("posted", "draft", "void"),
    "type": LINE_TYPES,
    **dict.fromkeys(("po_required", "po_on_file", "signed_off"), ("yes", "no")),
}
DEFAULT_FILES = {"jobs": "jobs.csv", "invoices": "invoices.csv", "lines": "lines.csv"}


TIME_OF_DAY = re.compile(
    r"[ T]([01]?[0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9]([.][0-9]+)?)?"  # 14:30, 14:30:05.120
    r"( ?[AaPp][Mm])?( ?(Z|[+-][0-9]{2}(:?[0-9]{2})?|[A-Z]{3,4}))?$"  # pm, Z, +05, +05:00, EST
)


class InputError(Exception):
    """The run cannot start. The message is shown to the user as it is."""


@dataclass(frozen=True)
class Row:
    file: str
    number: int  # as a spreadsheet shows it: the header is row 1
    cells: dict  # column name -> trimmed, translated text; empty if the shape is wrong
    raw: tuple  # every cell in the row, trimmed
    texts: frozenset  # every cell, as it is and as the mapping file would translate a job or a customer
    good_shape: bool

    def get(self, column: str) -> str:
        return self.cells.get(column, "")


@dataclass(frozen=True)
class Table:
    name: str
    columns: frozenset
    rows: list
    not_read: tuple = ()  # headings of columns the tool has no use for


@dataclass(frozen=True)
class Formats:
    date_format: str = "%Y-%m-%d"
    thousands: str = ""
    decimal: str = "."
    symbol: str = ""

    def date(self, text: str) -> date | None:
        if not text or not text.isascii():
            return None
        text = TIME_OF_DAY.sub("", text)
        try:
            found = datetime.strptime(text, self.date_format).date()
        except ValueError:
            return None
        if re.search("%[a-zA-Z]%", self.date_format) and len(self.show(found)) != len(text):
            return None  # 1112026 with %m%d%Y: a zero is missing, and there is no telling where
        return found

    def show(self, day: date) -> str:
        return day.strftime(self.date_format)

    def cents(self, text: str) -> int | None:
        """Whole cents, or None if the text is not exactly an amount."""
        match = self._amount_pattern().fullmatch(text)
        if not match:
            return None
        whole = match["whole"].replace(self.thousands, "") if self.thousands else match["whole"]
        if len(whole) > 12:
            return None
        value = int(whole) * 100 + int((match["part"] or "").ljust(2, "0"))
        return -value if match["minus"] else value

    def _amount_pattern(self) -> re.Pattern:
        whole = "[0-9]{1,12}"
        if self.thousands:
            whole += "|[0-9]{1,3}(?:" + re.escape(self.thousands) + "[0-9]{3})+"
        symbol = "(?:" + re.escape(self.symbol) + ")?" if self.symbol else ""
        point = re.escape(self.decimal)
        return re.compile(f"(?P<minus>-)?{symbol}(?P<whole>{whole})(?:{point}(?P<part>[0-9]{{1,2}}))?")


@dataclass(frozen=True)
class Data:
    jobs: Table
    invoices: Table
    lines: Table | None
    formats: Formats = field(default_factory=Formats)
    paths: tuple = ()


def name_key(name: str) -> str:
    """Customer and firm names are compared without capitals and extra spaces, nothing else."""
    return " ".join(name.split()).casefold()


def clean(text: str) -> str:
    """Cells and the mapping file get the same treatment: an accent can be stored in two ways."""
    return unicodedata.normalize("NFC", text.strip())


def load(folder: str | Path, mapping_file: str | Path | None = None) -> Data:
    folder = Path(folder)
    if not folder.is_dir():
        raise InputError(f"Folder not found: {folder}")
    mapping = _read_mapping(mapping_file)
    names = {**DEFAULT_FILES, **mapping["files"]}
    tables, paths = {}, []
    for name in ("jobs", "invoices", "lines"):
        path = folder / names[name]
        if name == "lines" and "lines" not in mapping["files"] and not path.exists():
            if "lines" in mapping["columns"] or "lines" in mapping["values"]:
                raise InputError(f"The mapping file describes a lines file, but {path} does not exist.")
            tables[name] = None
            continue
        paths.append(path)
        tables[name] = _read_table(
            name, path, mapping["columns"].get(name, {}), mapping["values"].get(name, {}), mapping["encoding"]
        )
    present = [table for table in tables.values() if table is not None]
    with_firm = [table.name for table in present if "firm" in table.columns]
    if with_firm and len(with_firm) != len(present):
        without = ", ".join(table.name for table in present if "firm" not in table.columns)
        raise InputError(f"The firm column must be in every file or in none. Missing in: {without}.")
    if tables["lines"] is None and "job" not in tables["invoices"].columns:
        raise InputError("With no lines file, the invoices file needs a job column.")
    spelling = {}  # one spelling per firm, so that North and north are the same firm everywhere
    for table in present:
        for row in table.rows:
            if row.get("firm"):
                row.cells["firm"] = spelling.setdefault(name_key(row.get("firm")), row.get("firm"))
    return Data(tables["jobs"], tables["invoices"], tables["lines"], mapping["formats"], tuple(paths))


def _read_table(name: str, path: Path, headings: dict, values: dict, encoding: str) -> Table:
    try:
        with path.open(encoding=encoding, newline="") as handle:
            records = [
                [clean(cell) for cell in record]
                for record in csv.reader(handle, strict=True)
            ]
    except FileNotFoundError:
        raise InputError(f"File not found: {path}") from None
    except UnicodeError:
        raise InputError(
            f"{path} is not {encoding.replace('-sig', '')} text. In Excel, save it as CSV UTF-8, "
            'or set "encoding" in the mapping file, often to "cp1252".'
        ) from None
    except (csv.Error, OSError) as error:
        raise InputError(f"{path} could not be read: {error}") from None
    if not records or not any(records[0]):
        raise InputError(f"{path} has no header row.")
    header = records[0]
    position = {}
    for column in REQUIRED[name] + OPTIONAL[name]:
        heading = headings.get(column, column)
        same = (lambda cell: cell == heading) if column in headings else (lambda cell: _plain(cell) == _plain(column))
        found = [index for index, cell in enumerate(header) if same(cell)]
        if len(found) > 1:
            raise InputError(f"{path} has more than one column called {heading!r}.")
        if found:
            position[column] = found[0]
        elif column in REQUIRED[name] or column in headings:
            raise InputError(f"{path} has no column called {heading!r} (needed for {column}). {_hint(header)}")
    if len(set(position.values())) != len(position):
        raise InputError(f"{path}: the mapping file uses one heading for two different columns.")
    for column in values:
        if column not in position:
            raise InputError(f"Mapping file: values, {name}, {column}: {path} has no column for it. Add it to columns.")
    not_read = tuple(cell for index, cell in enumerate(header) if cell and index not in position.values())
    rows = []
    for number, record in enumerate(records[1:], start=2):
        if not any(record):
            continue
        good_shape = len(record) == len(header)
        cells = {}
        if good_shape:
            cells = {
                column: _translate(record[index], values.get(column)) for column, index in position.items()
            }
        texts = frozenset(record).union(
            *({_translate(cell, values.get(column)) for cell in record} for column in ("job", "customer"))
        )
        rows.append(Row(name, number, cells, tuple(record), texts, good_shape))
    return Table(name, frozenset(position), rows, not_read)


def _plain(heading: str) -> str:
    return re.sub(r"[\s_]", "", heading).casefold()


def _hint(header: list) -> str:
    if len(header) == 1 and re.search("[;\t|]", header[0]):
        return "Its columns are not separated by commas. Save it as a comma-separated CSV file."
    names = ", ".join(cell for cell in header if cell)
    return f"The first row must hold the headings. It holds: {names}. Name the right one in the mapping file."


def _translate(text: str, table: dict | None) -> str:
    if not table:
        return text
    return table.get(text.casefold(), table.get("*", text))


def _read_mapping(path: str | Path | None) -> dict:
    empty = {"files": {}, "columns": {}, "values": {}, "encoding": "utf-8-sig", "formats": Formats()}
    if path is None:
        return empty
    try:
        content = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=_names_once)
        json.dumps(content, ensure_ascii=False).encode("utf-8")  # fails on text that cannot be written again
    except FileNotFoundError:
        raise InputError(f"Mapping file not found: {path}") from None
    except (OSError, ValueError, RecursionError) as error:
        raise InputError(f"Mapping file {path} could not be read: {error}") from None
    _expect_keys(content, ("files", "columns", "values", "date_format", "amounts", "encoding"), "mapping file")
    files = content.get("files", {})
    _expect_keys(files, tuple(DEFAULT_FILES), "files")
    if not all(isinstance(value, str) and re.fullmatch(r"[^/\\:\0]*[^/\\:\0.]", value) for value in files.values()):
        raise InputError("Mapping file: every entry under files must be the name of a file in the data folder.")
    for part in ("columns", "values"):
        _expect_keys(content.get(part, {}), tuple(DEFAULT_FILES), part)
        for name, entry in content.get(part, {}).items():
            _expect_keys(entry, REQUIRED[name] + OPTIONAL[name], f"{part}, {name}")
    for name, entry in content.get("columns", {}).items():
        if not all(isinstance(heading, str) and heading.strip() for heading in entry.values()):
            raise InputError(f"Mapping file: every heading under columns, {name} must be text.")
    values = {}
    for name, entry in content.get("values", {}).items():
        values[name] = {}
        for column, table in entry.items():
            if not isinstance(table, dict) or not all(isinstance(value, str) for value in table.values()):
                raise InputError(f"Mapping file: values, {name}, {column} must map text to text.")
            for key, value in table.items():
                known = KNOWN_WORDS.get(column)
                if known and value.strip().casefold() not in known:
                    raise InputError(
                        f"Mapping file: {column} {key!r} is translated to {value!r}. Use one of: {', '.join(known)}."
                    )
            values[name][column] = _translations(table, f"values, {name}, {column}")
    encoding = content.get("encoding", "utf-8")
    try:
        "".encode(encoding)
    except (LookupError, TypeError, ValueError):
        raise InputError(f"Mapping file: unknown encoding {encoding!r}.") from None
    return {
        "files": files,
        "columns": {
            name: {column: clean(heading) for column, heading in entry.items()}
            for name, entry in content.get("columns", {}).items()
        },
        "values": values,
        "encoding": "utf-8-sig" if encoding.lower().replace("_", "-") in ("utf-8", "utf8") else encoding,
        "formats": _read_formats(content),
    }


def _names_once(pairs: list) -> dict:
    """JSON keeps the last of two equal names without a word, so a line of the mapping file would be lost."""
    entry = {}
    for name, value in pairs:
        if name in entry:
            raise ValueError(f"{name!r} is written twice in one list")
        entry[name] = value
    return entry


def _translations(table: dict, where: str) -> dict:
    found, written = {}, {}
    for key, value in table.items():
        same = clean(key).casefold()
        if found.setdefault(same, clean(value)) != clean(value):
            raise InputError(
                f"Mapping file: {where}: {written[same]!r} and {key!r} are the same text, "
                f"but lead to {found[same]!r} and {value!r}."
            )
        written.setdefault(same, key)
    return found


def _read_formats(content: dict) -> Formats:
    amounts = content.get("amounts", {})
    _expect_keys(amounts, ("thousands", "decimal", "symbol"), "amounts")
    formats = Formats(
        date_format=content.get("date_format", "%Y-%m-%d"),
        thousands=amounts.get("thousands", ""),
        decimal=amounts.get("decimal", "."),
        symbol=amounts.get("symbol", ""),
    )
    marks = (formats.thousands, formats.decimal, formats.symbol)
    if not all(isinstance(mark, str) and not re.search(r"[0-9-]", mark) for mark in marks):
        raise InputError("Mapping file: amounts marks must be text without digits or a minus sign.")
    if not formats.decimal or formats.thousands == formats.decimal:
        raise InputError("Mapping file: the decimal mark must be set and differ from the thousands mark.")
    sample = date(2026, 11, 23)
    try:
        round_trip = formats.date(sample.strftime(formats.date_format)) == sample
    except (TypeError, ValueError, re.error):
        round_trip = False
    if not round_trip:
        raise InputError(f"Mapping file: date_format {formats.date_format!r} does not describe a full date.")
    return formats


def _expect_keys(entry: object, allowed: tuple, where: str) -> None:
    if not isinstance(entry, dict):
        raise InputError(f"Mapping file: {where} must be an object.")
    unknown = [key for key in entry if key not in allowed]
    if unknown:
        raise InputError(f"Mapping file: unknown name under {where}: {', '.join(map(str, unknown))}.")
