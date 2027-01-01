# The rules, in plain language

The tool answers one question: **which finished jobs still need billing, and how much?**

This page is the definition. The Python code and the separate SQL version in `tests/second_version/` were both written from it. If the code and this page disagree, that is a bug.

File layouts are in [FILES.md](FILES.md).

## 1. Words used here

- **Cut-off**: the date you pass with `--as-of`. The tool reports the position at the end of that day.
- **Finished job**: a job with a finish date on or before the cut-off.
- **Should be billed**: the job's price before tax. For a no-charge job (warranty, goodwill) it is zero.
- **Posted, draft, void**: the three invoice states the tool knows.
- **Made out to**: the customer written on the invoice.
- **Names a job**: the invoice, or one of its lines, carries the job number.

All money is handled in whole cents, before tax.

**Comparing text.** Every cell is trimmed of white space at both ends: spaces, tabs, line breaks and the fixed spaces that web pages use. Letters with accents are the same letter however the file stores them (Unicode form NFC). Job, invoice and line numbers must then match exactly, so job `07` and job `7` are different jobs. Customer and firm names are compared ignoring capitals and extra white space, and nothing else, so `Gem` and `Gem Ltd` are different customers. Wherever capitals are ignored, the letter `ß` is the same as `ss`, which is how it is written in capitals.

**Similar job numbers.** Money is only ever placed by an exact job number. But `0101` and `101` may well be the same job, and that has to be asked. A cell is *similar* to a job number if the cell, or one of its parts, gives the same short form as that job number. The parts are what is left when the cell is cut at white space and at `,` `;` `/` `&` `+`. The short form of a text is made in four steps: capitals become small letters and `ß` becomes `ss`, `.0` or `.00` at the end is dropped, everything that is not a letter or a digit is dropped, and zeros in front of a group of digits are dropped (one zero stays if the group is only zeros). So `J-0102`, `j 102` and `J102.0` are similar, and the cell `101, 102` is similar to both jobs. An empty short form is similar to nothing.

**Firms.** If the files have a firm column, every match is made inside one firm. Job 101 of firm A has nothing to do with job 101 of firm B, and a customer of firm A has nothing to do with a customer of the same name in firm B. The result shows a firm the way it is first written, reading the jobs file, then the invoices, then the lines. Every row with the right number of cells counts for this, also one that is left out later.

## 2. Which rows count at the cut-off

Each job and each invoice can carry two dates: the business date (finished, or invoice date) and the date it was recorded in the system.

2.1 A row **recorded after the cut-off** is left out, as if it were not in the file yet. This is decided first, before any problem on the row is looked at. Some rows cannot be placed in time and stay problem rows: those with the wrong number of cells, those with a recorded date that cannot be read or that is blank where rule 3 asks for one, and invoice lines with a blank firm or without an invoice they can follow. Invoice lines follow their invoice: if an invoice number has one row recorded in time and one recorded later, the lines go with the row recorded in time.

2.2 If a file has no `recorded` column, every row in it is taken as recorded in time, and rules 2.3 and 2.4 decide.

**Invoiced later.** So that nobody bills a job twice, the result names the invoices recorded after the cut-off, except void ones, next to each finished job they are for, also if nothing is left to bill on that job. An invoice without a number is named by its row. If such an invoice has money with no job number, there is no job to put it next to. Then a warning names it, if its customer has a finished job with money that is still open or in draft. These are remarks. They change no amount and no reason.

2.3 A job with no finish date, or a finish date after the cut-off, is **not finished yet**. It is not reviewed. Invoice money on it (a deposit, for example) is still counted in the control totals.

2.4 An invoice recorded by the cut-off but **dated after it** is treated as a draft, even if its state is posted. It exists, so the job should not be billed again, but it is not billed yet.

2.5 Everything else is **as exported today**: invoice state, prices, purchase orders and sign-offs. If a draft was posted after a past cut-off, the tool sees it as posted.

2.6 Rows that are completely blank are skipped and not counted.

## 3. Rows that cannot be used

A bad row never stops the run. It goes on the problems list with its file, row number, reason and, if it can be read, amount. Its money is not counted as billed. Row numbers are the ones a spreadsheet shows: the header is row 1, and blank rows are counted in the numbering.

3.1 **Wrong number of cells.** A row with more or fewer cells than the header is not used (`WRONG_CELL_COUNT`), because there is no way to know which cell is which.

3.2 **Missing number.** A job row without a job number, an invoice row without an invoice number, a line without an invoice number, or any row with a blank firm where the file has a firm column (`MISSING_ID`). An invoice row that has a firm but no invoice number is treated as a held-back invoice of its own, with no lines.

3.3 **Duplicates.** This check comes after rule 2.1 and before the checks below. Rows are duplicates when they have the same firm and job number, the same firm and invoice number, or the same firm, invoice number and line number. A line with a blank line number is never a duplicate.
- If every cell in every column the tool knows has the same text once the mapping file's translations are made (firm names as in section 1), the first row is kept and the others are dropped and reported (`DUPLICATE_DROPPED`).
- If anything differs between any of them, even a capital letter, none is used and none is dropped (`CONFLICTING_DUPLICATE`).

3.4 **Job rows.** Not used if the customer is blank (`MISSING_CUSTOMER`) or a date cannot be read (`BAD_DATE`). A job with a finish date must also have a recorded date, if that column exists. For jobs finished by the cut-off, the kind must be `billable` or `no_charge`, with blank meaning billable (`BAD_KIND`), and a billable job must have a price that can be read and is not negative (`BAD_AMOUNT`). Kind and price are not checked on unfinished jobs, and price is not checked on no-charge jobs.

3.5 **Invoice rows.** Not used if the customer is blank (`MISSING_CUSTOMER`), a date is missing or cannot be read (`BAD_DATE`), the state is not posted, draft or void (`BAD_STATUS`), or the total cannot be read (`BAD_AMOUNT`). When there is no lines file, a tax amount that is blank or cannot be read is also `BAD_AMOUNT`.

3.6 **Line rows.** Not used if the invoice number is not among the invoices (`NO_INVOICE`), the type is not one of the five below (`BAD_TYPE`), the amount cannot be read (`BAD_AMOUNT`), or the sign is wrong for the type (`BAD_SIGN`).

| Line type | Meaning | Allowed amount |
|---|---|---|
| `work` | work billed | zero or more |
| `deposit` | money asked for up front | zero or more |
| `deposit_applied` | the "less deposit" line on a later invoice | zero or less |
| `credit` | money given back or taken off | zero or less |
| `tax` | sales tax | any |

3.7 **An invoice is used whole or not at all.** The whole invoice is held back if any of these is true:
- one of its rows or lines has a problem from 3.3 to 3.6 (the invoice row then gets `LINE_HAS_PROBLEM` if it has no problem of its own);
- a line that is not tax names a different job from the one on the invoice itself (`JOB_CONFLICT`, on the invoice row);
- the lines, tax included, do not add up to the invoice total (`NOT_TIED`, on the invoice row). An invoice with no lines adds up to zero.
- there is a lines file, the lines do add up to the total, but the tax lines among them do not add up to the amount in the `tax` column (`TAX_DIFFERS`, on the invoice row). No tax line at all adds up to zero. One of the two is wrong, and the files do not say which. If the column is missing, or the cell is blank or cannot be read, there is nothing to compare.

**Tax kept on the invoice row.** Many exports leave tax out of the lines. If there is a lines file with at least one line for the invoice, none of them a tax line, the invoice has only one row once exact copies are dropped, and the lines fall short of (or go over) the total by exactly the amount in the `tax` column, that amount counts as the invoice's tax line, also for `TAX_DIFFERS`. It is not a row of the lines file and is not counted in 8.2.

`JOB_CONFLICT`, `NOT_TIED` and `TAX_DIFFERS` are only tested when nothing from the first point is wrong. They are all tested then, and `JOB_CONFLICT` can apply together with either of the others. Good lines on a held-back invoice are reported as `INVOICE_HAS_PROBLEM`. An exact duplicate that was dropped does not hold anything back.

3.8 **Void invoices are read only for their job numbers.** Many systems set a void invoice to zero, so its total, its tax, its line types and its line amounts are not checked, and duplicate lines do not matter. All of its lines count as used, and the job number on each of them counts as named, whatever the line type. The invoice's own number, customer, dates and state are checked. If one of those is wrong, the invoice is held back like any other (3.7) and its lines are treated like the lines of any held-back invoice.

## 4. Tying invoice money to jobs

4.1 A line belongs to the job on the line. If the line has no job number, it belongs to the job on the invoice. If neither has one, the line has **no job number**.

4.2 Tax lines never belong to a job.

4.3 If there is no lines file, each invoice is treated as one line for the job on the invoice. Its amount is the total less the tax column, if there is one. It is a `credit` if that amount is negative and `work` if not.

4.4 Every line that is not tax, on a usable invoice, is one of:
- for a **finished job**;
- for a job **not finished yet**;
- for a job **not listed**: the job number is not in the jobs file at the cut-off, or its row could not be used;
- with **no job number**.

4.5 The job number decides which job the money belongs to, even if the customer name on the invoice is different. The difference is flagged (rule 6).

## 5. Where each dollar of a finished job goes

For each finished job the amount that should be billed is split into five buckets. They always add back to it exactly.

Let *net posted* be the sum of the job's posted lines and *net draft* the sum of its draft lines (both without tax, both counting negative lines).

5.1 **Billed**: net posted, but never less than zero or more than should be billed.

5.2 **In draft**: net draft, but never less than zero or more than what is left after 5.1.

5.3 Whatever is left is the **open amount**. All of it goes to one bucket:
- **Check first**, if any holding reason in rule 6 applies. One open question holds the whole open amount, because the answer can change the rest.
- **Waiting**, if no holding reason applies and the job finished fewer than `--grace-days` calendar days before the cut-off. With the default of 3 and a cut-off of 16 December, a job finished on the 14th is waiting and a job finished on the 13th is not.
- **Ready to bill**, otherwise.

Two more amounts sit outside the five buckets:

5.4 **Billed above price**: net posted less what should be billed, if that is more than zero.

5.5 **Draft above price**: how much 5.4 would grow if every draft on the job were posted as it stands. That is net posted plus net draft less what should be billed, never below zero, less 5.4, never below zero. A posted credit counts here with its minus sign, so a draft that only bills the credited amount again is not too much.

## 6. Reasons

Every reason that applies to a job is listed, not only the first one. Here "left to post" means in draft plus open.

**Holding reasons** send the open amount to check first.

| Code | True when | Listed if |
|---|---|---|
| `PO_MISSING` | billable job, a purchase order is required and none is on file | left to post is above zero |
| `SIGNOFF_MISSING` | billable job, not signed off | left to post is above zero |
| `CREDITED` | a posted or draft credit line, not zero, belongs to the job. Was the price cut, or should the amount be billed again? | left to post is above zero |
| `DEPOSIT_NOT_FOUND` | on the job's posted and draft lines together, more deposit was taken off than was billed | left to post is above zero |
| `VOID_NOT_REPLACED` | a void invoice names the job | open is above zero |
| `PROBLEM_INVOICE` | a held-back invoice, an unusable line, or a row with the wrong number of cells or a blank firm names the job by its number (see 6.2) | always |
| `PROBLEM_INVOICE` | a held-back invoice, an unusable line, or a row with the wrong number of cells or a blank firm may be for any of the customer's jobs (see 6.2) | open is above zero |
| `CUSTOMER_DIFFERS` | a posted or draft line for the job, not zero, is on an invoice made out to a different customer | always |
| `CUSTOMER_DIFFERS` | a posted or draft line, not zero and not tax, on an invoice made out to this customer names a job (finished or not) that belongs to a different customer | open is above zero |
| `UNLINKED_INVOICE` | a posted or draft invoice made out to the customer has a line, not zero and not tax, with no job number | open is above zero |
| `SIMILAR_NUMBER` | a posted or draft line, not zero and not tax, in the same firm is for a job that is not listed, and its job number is similar to this job's (section 1), whoever the invoice is made out to | open is above zero |
| `BILLED_ELSEWHERE` | another finished job of the customer has an amount in 5.4 or 5.5. Part of it may be for this job. | open is above zero |

**Notes** are listed but hold nothing.

| Code | True when |
|---|---|
| `UNLISTED_JOB` | open is above zero, and a posted or draft invoice made out to the customer has a line, not zero and not tax, for a job that is not listed. It may be an old job or a mistyped number. |
| `LOOSE_CREDIT` | billed is above zero, and a posted or draft invoice made out to the customer has a line below zero, not tax, with no job number or for a job that is not listed. Part of what looks billed may have been given back. |
| `PART_BILLED` | billed is above zero and below what should be billed |
| `IN_DRAFT` | the job has a draft line that is not zero |
| `DATED_LATER` | one of those draft lines is on a posted invoice dated after the cut-off |
| `BILLED_ABOVE_PRICE` | billable job with 5.4 above zero: a double bill, a deposit never taken off, or extra work the price was not updated for |
| `NO_CHARGE_BILLED` | no-charge job with 5.4 above zero |
| `DRAFT_ABOVE_PRICE` | 5.5 is above zero |
| `ZERO_PRICE` | billable job with a price of zero: is it free, or was the price never entered? |
| `WAITING` | the waiting bucket is above zero |

6.1 **Optional checks.** The purchase order check needs both `po_required` and `po_on_file`. The sign-off check needs `signed_off`. The deposit check (`DEPOSIT_NOT_FOUND`) needs a lines file, because only a line can show that a deposit was taken off. Without them the check is not run and the report says so. With them, only a clear "no" in `po_required` means none is needed, only a clear "yes" in `po_on_file` means it is there, and only a clear "yes" in `signed_off` means it is signed. A blank or unreadable cell therefore holds the job.

6.2 **Which jobs a problem can touch.** The idea is that an invoice that cannot be used should not make the tool less careful than the same invoice in good order would. Dropped exact duplicates touch nothing. For the rest:
- A held-back invoice touches every job named on its rows or on any of its lines that are not tax. If a number named there is not listed, it touches the finished jobs of the same firm with a similar number.
- It also touches every finished job of the customer it is made out to, if any of its money may be for another job. That is so if
  - it names no job at all (a number that is not listed still names one);
  - any of its lines that are not tax has no job number on the line or on any of the invoice's rows;
  - it names a listed job, finished or not, that belongs to a different customer;
  - or it does not clearly add up (next point).

  Tax lines name no job here. If none of the invoice's rows shows a customer, the customers of the finished jobs it touches by its number (exact or similar) count as the customers it is made out to, and these points are then tested for each of them separately.
- **A held-back invoice that does not clearly add up** also touches every finished job of each customer whose finished job it touches by its number (exact or similar), because the missing money may be for any of them. It does not clearly add up if its invoice rows conflict, if a total or line amount cannot be read, or if there is a lines file and its lines do not add up to its total, tax included. An invoice with no lines adds up to zero here too. Lines that were dropped as exact duplicates, or have the wrong number of cells, are not added. If there is no lines file, a tax that cannot be read does not matter here.
- A line whose invoice cannot be found, or has no invoice number, touches the job it names, unless it is a tax line. If that number is not listed, it touches the finished jobs of the same firm with a similar number.
- **Too much for one job.** If the unusable rows show more money for a job than it has room for, part of it may be for another job, as with `BILLED_ELSEWHERE`. For each finished job, add up what these rows show for its exact number (lines that conflict all count, dropped duplicates and rows with the wrong number of cells do not):
  - for each held-back invoice whose rows do not conflict, its lines for the job (rule 4.1) that are not tax and can be read, counting negative lines, but never less than zero for one invoice. If there is no lines file, the invoice counts as one line (rule 4.3), and if its tax cannot be read, the whole total counts;
  - each line whose invoice cannot be found, or has no invoice number, if it is not tax and above zero.

  If this is above zero, and together with net posted and net draft (net draft only if it is above zero) it is more than should be billed, these invoices and lines touch every finished job of the job's customer.
- A row in the invoices or lines file with the wrong number of cells, or with a blank firm, touches every finished job in any firm whose number fills one of its cells, and every finished job in any firm of a customer whose name fills one of its cells. Similar numbers do not count here. Cells are taken as written and as the mapping file translates job numbers and customers. Nothing else from 6.2 applies to such a row.
- Problem rows in the jobs file touch no other job.

6.3 A row that touches no finished job at all is only reported. Look at those before sending bills.

## 7. How much is certain

Two C$800 jobs and one C$800 invoice with no job number: at least C$800 is unbilled, but nobody can say which job. So for each customer the tool also works out a minimum.

7.1 **Open** is the sum of waiting, check first and ready for the customer's finished jobs.

7.2 **Could cover** is the money that might turn out to be for those jobs:
- posted and draft lines above zero, not tax, on usable invoices made out to the customer, that have no job number, or are for a job not listed, or name a different customer's job;
- posted and draft lines above zero, not tax, in the same firm, for a job that is not listed but whose number is similar to one of the customer's finished jobs, if not counted for this customer already. This does not depend on whether that job has anything open;
- the amounts in 5.4 and 5.5 on the customer's finished jobs;
- for a finished job that has the reason `CREDITED`: its posted and draft credit lines added up, as an amount above zero, because the price may have been cut;
- for a finished job that has the reason `DEPOSIT_NOT_FOUND`: the amount by which the deposits taken off exceed the deposits billed;
- every held-back invoice that is made out to the customer or touches one of its finished jobs by its number (exact or similar, see 6.2), at the larger of its totals added up and its lines added up (amounts above zero only, tax included). Where the `tax` column shows an amount below zero, the total less that tax is used in place of the total, because the work is then more than the total. If there is no lines file, only the totals count here. Amounts below zero are left out because a credit that came with an equal cut in the price leaves the unbilled amount as it was. A price that was cut by more than the credit has to be corrected in the jobs file;
- every other unusable line that touches one of its finished jobs, if above zero.

If any amount in the last two groups cannot be read, could cover is **unknown**. If there is no lines file, that includes a blank or unreadable cell in the `tax` column of a held-back invoice. A row with the wrong number of cells or a blank firm that touches one of the customer's jobs, by number or by name, also makes it unknown.

7.3 **At least this much is unbilled** = open less could cover, never below zero. If could cover is unknown, it is zero.

7.4 The result lists a customer only if open is above zero and could cover is above zero or unknown.

7.5 The minimum trusts customer names. An invoice with no job number made out to `Kite Ltd` is not set against the jobs of `Kite`, and an unusable row that shows neither a customer nor a job number is not set against anyone.

## 8. Control totals

An answer is only useful if nothing fell out on the way. Two checks run every time, and the run ends with an error if either fails.

8.1 **Invoice money.** The totals of all invoice rows that can be read, added up straight from the file, equal the sum of:

| Key | Money on |
|---|---|
| `finished_jobs` | posted lines for finished jobs |
| `unfinished_jobs` | posted lines for jobs not finished yet |
| `unlisted_jobs` | posted lines for jobs not listed |
| `no_job_number` | posted lines with no job number |
| `tax` | tax on posted invoices |
| `draft` | totals of draft invoices, including 2.4 |
| `void` | totals of void invoices |
| `problem` | totals of held-back invoice rows |
| `duplicate` | totals of dropped duplicate rows |
| `after_cut_off` | totals of rows recorded after the cut-off |

Rows whose total cannot be read, or that have the wrong number of cells, are counted (`unreadable_rows`) but cannot be added.

8.2 **Rows.** For each file, rows read = used + duplicates dropped + problems + after the cut-off. A job not finished yet counts as used. A line on an invoice recorded after the cut-off counts as after the cut-off.

## 9. What these rules do not do

- They do not guess. A near match on a name or number is a question for a person.
- They fit jobs with a fixed price that are billed when they are finished. Holdbacks, billing by stage, hourly work and changes that are not in the price yet need other rules.
- They do not look at payments. A posted invoice counts as billed whether or not it was paid.
- They do not judge whether a price is right.
- They cannot find a job that nobody marked as finished.
- Without a lines file they see one total per invoice. A credit inside that total cannot be told from work that was not billed yet, so the job can show as ready to bill.
- They use one currency per run.
