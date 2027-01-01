# Files in and out

The tool reads CSV files and writes its results to a separate folder. It never changes the files it reads, and it stops if a result would replace one of them.

## Options

```
python -m unbilled_jobs check --as-of 2026-12-16 --data my-exports --mapping my-exports/mapping.json
```

| Option | What it does |
|---|---|
| `--as-of` | the cut-off: the day you want the position for, written year-month-day. Needed. |
| `--data` | the folder with your CSV files. Needed. |
| `--mapping` | a mapping file, if your columns have other names |
| `--grace-days` | how many days a finished job may wait for its invoice before it counts as late. Default 3. |
| `--out` | the folder for the results. Default `unbilled-report`. Results from an earlier run in it are replaced. |
| `--currency` | the sign shown before amounts. Default `C$`. It changes nothing else. |

## Files in

`jobs.csv` and `invoices.csv` are needed. `lines.csv` is optional. A missing file, a missing required column or a file that is not proper CSV (a quote that is never closed, for example) stops the run with a message and exit code 2.

### jobs.csv, one row per job

| Column | Needed | What it holds |
|---|---|---|
| `job` | yes | job number |
| `customer` | yes | customer name |
| `finished` | yes | date the work was finished, blank if it is not |
| `price` | yes | agreed price before tax |
| `firm` | no | which company, if the files cover more than one. Use it in every file or in none. |
| `recorded` | no | date the finished job was entered in the system |
| `kind` | no | `billable` or `no_charge`; blank means billable |
| `po_required`, `po_on_file` | no | yes or no |
| `signed_off` | no | yes or no |

### invoices.csv, one row per invoice

| Column | Needed | What it holds |
|---|---|---|
| `invoice` | yes | invoice number |
| `customer` | yes | customer the invoice is made out to |
| `date` | yes | invoice date |
| `status` | yes | `posted`, `draft` or `void` |
| `total` | yes | invoice total, tax included |
| `job` | no | job number, if the invoice is for one job. Needed if there is no lines file. |
| `firm`, `recorded` | no | as above |
| `tax` | no | tax inside the total. Used if there is no lines file, or if the lines fall short of the total by exactly this amount. Otherwise the tax lines must add up to it (rule 3.7). |

### lines.csv, one row per invoice line

| Column | Needed | What it holds |
|---|---|---|
| `invoice` | yes | invoice number |
| `type` | yes | `work`, `deposit`, `deposit_applied`, `credit` or `tax` |
| `amount` | yes | line amount, negative for `deposit_applied` and `credit` |
| `job` | no | job number. Without this column every line takes the job on the invoice. |
| `line` | no | line number, used to spot duplicates |
| `firm` | no | as above |

Headings are matched ignoring capitals, spaces and underscores, so `Signed off` is `signed_off`. Other columns are not read, and the result names them.

### How cells are read

- **Dates**: year-month-day as in `2026-12-16` (`2026-12-6` works too), unless the mapping file gives another format. A time after the date is ignored: one space or `T`, then `14:30`, `14:30:05` or `14:30:05.120` (the hour may have one digit), with or without `am` or `pm` in any capitals, and with or without a time zone written as `Z`, `+05`, `+0500`, `+05:00`, the same with a minus sign, or three or four capital letters such as `EST`. One space may stand before `pm` and before the time zone. A time that does not exist, such as `25:00`, makes the date unreadable. Whether the hour fits `am` or `pm` is not checked. The date is taken as written and not moved to another time zone. A date that does not fit is a problem row, never a guess.
- **Amounts**: an optional minus sign, 1 to 12 digits, and up to two decimals after a point: `1200`, `-50.5`, `1200.00`. `1,200.00` or `$1200` is a problem row unless the mapping file allows it. Amounts in brackets, such as `(50.00)`, are not read as negative.
- **Yes or no**: `yes`, `y`, `true`, `1`, or `no`, `n`, `false`, `0`, in any capitals.
- `status`, `kind` and `type` are read in any capitals.
- **Encoding**: UTF-8, with or without a byte order mark. The mapping file can name another one, the same for all files.

## Mapping file

Most exports use other names. A mapping file tells the tool how to read them. It is a plain text file: copy the example, change the right-hand names to yours, save it as `mapping.json` next to your CSV files and pass it with `--mapping`. Every part is optional.

```json
{
  "files": {"jobs": "work_orders.csv", "invoices": "billing.csv", "lines": "billing_lines.csv"},
  "columns": {
    "jobs": {"job": "WO #", "customer": "Client", "finished": "Completed On", "price": "Quoted"},
    "invoices": {"invoice": "Number", "customer": "Bill To", "job": "WO #"},
    "lines": {"invoice": "Number", "type": "Item Type", "amount": "Line Total"}
  },
  "date_format": "%m/%d/%Y",
  "amounts": {"thousands": ",", "decimal": ".", "symbol": "$"},
  "values": {
    "jobs": {"kind": {"Warranty": "no_charge", "*": "billable"}},
    "invoices": {"status": {"Sent": "posted", "Paid": "posted", "Voided": "void"}},
    "lines": {"type": {"Service": "work", "Material": "work", "HST": "tax"}}
  },
  "encoding": "utf-8"
}
```

- `files` gives the name of each file in the data folder. Leave out `lines` everywhere if you have no lines file.
- `columns` gives the heading used in your file for each column above. Columns you leave out keep their usual name.
- `date_format` says how dates are written. For `12/05/2026` meaning 5 December, use `%m/%d/%Y`. For `05/12/2026` meaning 5 December, use `%d/%m/%Y`. For `2026-12-05`, leave it out. The result shows one date as it was read, so you can see whether day and month are the right way round. Other formats use [Python's date codes](https://docs.python.org/3/library/datetime.html#format-codes).
- `amounts` allows a thousands mark (groups of three), another decimal mark and a currency symbol in front of the number.
- `values` translates cell contents, ignoring capitals and white space at both ends. Accents may be stored in either way here too. Two entries that are the same text by that measure but lead to different words stop the run. `*` covers every other value, blanks included. It works on any column, so `{"customer": {"Gem Ltd": "Gem"}}` settles a name that is spelled two ways.
- A mistake in the mapping file, such as a heading that is not in the CSV, a status translated to a word the tool does not know, or a name that is written twice in one list, stops the run with a message.

## Files out

Written to `--out` (by default a folder called `unbilled-report`).

| File | What it holds |
|---|---|
| `report.html` | the report to read, one self-contained page |
| `review.csv` | one row per finished job, with the amounts, every reason, and the invoices recorded for it since the cut-off |
| `problems.csv` | every row that was not used, and used rows worth a look |
| `result.json` | everything above for other programs, amounts in whole cents |

`problems.csv` has a `used` column. `no` means the row is not in any billed or draft amount. `yes` means the money was counted but the row needs a look: a line with no job number (`NO_JOB_NUMBER`), a line for a job that is not listed (`JOB_NOT_LISTED`), or a line whose invoice is made out to a different customer from the job's (`CUSTOMER_DIFFERS`). Zero lines and tax lines are not listed there.

`result.json` also has the `warnings` that the report shows at the top, and under `invoiced_later_without_job` the invoices recorded since the cut-off with money that has no job number, if their customer has a finished job with money that is still open or in draft.

Exit codes: `0` the run finished, `2` the run could not start or could not write its result, `3` the control totals do not agree. With `2` and `3` no result is written, and the four files of an earlier run stay as they were, also if the disk is full or a file is in use. The message says so. Only a run that is cut off in the middle of writing, by a power cut for example, can leave files from two runs.
