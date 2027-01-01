<p align="center">
  <img src="assets/banner.svg" alt="unbilled-jobs-check: finished jobs and invoices go in, every dollar of a job's price lands in exactly one place" width="100%">
</p>

<h1 align="center">unbilled-jobs-check</h1>

<p align="center">
  <strong>Which finished jobs have not been billed, and for how much?<br>
  Jobs and invoices in, one report out. What is unclear becomes a question, not a guess.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-0B1220?style=for-the-badge" alt="License: MIT"></a>
  <a href="https://github.com/RZ-Logic/unbilled-jobs-check/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/RZ-Logic/unbilled-jobs-check/tests.yml?branch=main&style=for-the-badge&label=Tests" alt="Tests on GitHub: latest result"></a>
  <img src="https://img.shields.io/badge/Python-3.10_to_3.14-0B1220?style=for-the-badge" alt="Python 3.10 to 3.14">
  <img src="https://img.shields.io/badge/Packages_to_install-none-0B1220?style=for-the-badge" alt="Packages to install: none">
  <img src="https://img.shields.io/badge/AI_inside-none-0B1220?style=for-the-badge" alt="AI inside: none">
  <img src="https://img.shields.io/badge/Status-v0.1.1_portfolio_piece-F5A524?style=for-the-badge" alt="Status: v0.1.1, portfolio piece">
</p>

<p align="center">
  <a href="#-quick-start">Quick start</a> •
  <a href="#-what-it-tells-you">What it tells you</a> •
  <a href="#-where-is-the-ai">Where is the AI?</a> •
  <a href="#-does-it-work">Does it work?</a> •
  <a href="#-limitations">Limitations</a> •
  <a href="docs/RULES.md">The rules</a>
</p>

---

A service company finishes a job and nobody sends the invoice. To find those jobs, people usually compare two lists by job number. That works until an invoice has no job number, a deposit was billed first, one was voided, or a customer name is spelled two ways. Then a simple match either misses money or reports money that was already billed.

This tool takes a list of finished jobs and a list of invoices and puts every dollar of each job's price in exactly one place. What it cannot settle it hands to a person, with the reason.

**What this is:** a portfolio piece, not a product. All the data in it is invented, and no real company's data has been through it.

**What it fits:** jobs with a fixed price that are billed when they are finished. It does not handle holdbacks (retainage), billing by stage, hourly work, or extra work that is not in the price yet.

**Check your billing software first.** Jobber, Housecall Pro, ServiceTitan and QuickBooks Online each have [a report or list that covers part of this](#-what-your-billing-software-may-already-show).

<p align="center">
  <img src="assets/report.png" alt="The report for the sample data: C$28,230 should be billed, C$12,100 is billed, C$6,080 is ready to bill and C$7,650 needs a check first" width="100%">
</p>

---

## 🚀 Quick start

You need [Python](https://www.python.org/downloads/) 3.10 or newer and nothing else. Download this project, open a terminal (PowerShell on Windows) in the folder that holds this README, and run:

```
python -m unbilled_jobs check --as-of 2026-12-16 --data examples/sample
```

On some computers the command is `python3`. `--as-of` is the day you want the position for. Open `unbilled-report/report.html` to read the result. The terminal shows a short version that starts like this:

```
24 finished jobs at the end of 2026-12-16 (amounts before tax)

NOTE: 1 job row could not be used and is not in these figures.

NOTE: 2 jobs below have an invoice that was recorded after the cut-off. Run again with today's date before you send a bill.

  Should be billed    C$28,230.00
    Billed            C$12,100.00  10 jobs
    In draft             C$400.00  1 job
    Waiting            C$2,000.00  1 job
    Check first        C$7,650.00  8 jobs
    Ready to bill      C$6,080.00  7 jobs
  Billed above price   C$2,020.00  3 jobs

A job can be on more than one of these lines.
```

**With your own files:** export your jobs and invoices as CSV, the plain table format every spreadsheet program can save. If your columns have other names, describe them in a small text file, called a mapping file. [`examples/other-columns`](examples/other-columns) shows one, and [docs/FILES.md](docs/FILES.md) lists every column and option.

```
python -m unbilled_jobs check --as-of 2026-12-16 --data examples/other-columns --mapping examples/other-columns/mapping.json
```

The tool never changes your files. It writes the report to a separate folder and does not connect to anything.

---

## 📋 What it tells you

Each finished job's price before tax is split into five amounts that always add back to the price.

| Amount | Meaning |
|---|---|
| **Billed** | on a posted invoice, meaning final and not a draft |
| **In draft** | on an invoice that exists but has not been posted |
| **Waiting** | finished fewer than 3 days ago, so the invoice may be on its way (you can change the 3) |
| **Check first** | open, but something has to be answered before billing |
| **Ready to bill** | open, and no rule holds it back. Read its notes first: part of the price may already be billed, or an invoice may have come in since. |

Billing above the price is shown next to these. It is never set against another job, but it does put that customer's other open jobs in check first, because the extra money may be for one of them.

**Check first** always comes with a reason: no purchase order, no sign-off, a credit was given, an invoice was voided and not replaced, a deposit was taken off that was never billed, the customer on the invoice is a different one, an invoice has no job number or one that only looks like this job's, another job of the customer is billed above its price, or an invoice cannot be used because something in it does not fit.

### One example

Kelp Kitchen had two C$800 jobs. There is one C$800 invoice, and nobody wrote a job number on it.

- Matching by job number says both jobs are unbilled: C$1,600. Billing that would charge the customer twice for one job.
- Matching by amount picks one of the two and calls it billed. That is a coin toss, shown as a fact.
- This tool holds both jobs, names the invoice as the reason, and says what is certain: **at least C$800 of the C$1,600 is unbilled, whichever job the invoice was for.**

Every run also checks that nothing fell out on the way: all invoice money read equals all invoice money placed, and every row read is counted once. If either check fails, no report is written. This shows that nothing was lost, not that every dollar is on the right job.

---

## 🧾 What your billing software may already show

Look there first. These reports exist today, according to each vendor's own help pages (read on 31 December 2026):

| Software | What it has |
|---|---|
| Jobber | A ["Requires Invoicing"](https://help.getjobber.com/en/articles/jobs-list-page-and-key-metrics) status for jobs with an overdue invoice reminder, and a [one-off jobs report](https://help.getjobber.com/en/articles/one-off-jobs-report/) with a column for invoice numbers |
| Housecall Pro | A ["Completed" column](https://help.housecallpro.com/en/articles/6185127-getting-started-with-pipeline) on the jobs board for finished jobs with no invoice sent and no payment |
| ServiceTitan | A ["Jobs with Empty Invoices"](https://help.servicetitan.com/docs/jobs-with-empty-invoices-report) report for completed jobs whose invoice has nothing on it |
| QuickBooks Online | [Unbilled charges and unbilled time reports](https://quickbooks.intuit.com/learn-support/en-global/help-article/purchase-orders/reports-included-quickbooks-online-subscription/L0s4KrGgr_ROW_en), and an [estimates and progress invoicing summary](https://quickbooks.intuit.com/learn-support/en-us/help-article/invoicing/set-send-progress-invoices-quickbooks-online/L0Ymm6WjR_US_en_US) that shows what is left to invoice |

If jobs and invoices live in one of these, its own report is probably enough. A check like this one is for when they live in two systems, when several companies are kept side by side, or when you want totals that tie back to the exported files.

---

## 🎯 Where is the AI?

There is none inside. The same files and the same date always give the same answer.

| # | Step | Decided by |
|---|---|---|
| 1 | Read the files, set aside rows that cannot be used | fixed rules |
| 2 | Tie invoice money to jobs by number | fixed rules |
| 3 | Split each job's price into the five amounts | arithmetic |
| 4 | Settle what is in check first | **a person** |

I kept AI out of the matching for three reasons:

1. **A wrong match hides an unbilled job.** If a model decides that a loose invoice "probably" belongs to job 112, job 113 is the only one left on the list, and nobody looks again. An open question is safer than a likely answer.
2. **Every amount has to be explained.** Each figure here comes from a numbered rule in [docs/RULES.md](docs/RULES.md) that an accountant can read and argue with.
3. **There is little left for it to do.** Job numbers, dates and amounts are exact. Where they are missing, the answer is in someone's head or inbox, not in the files.

AI could help one step later, by reading invoice descriptions and suggesting a job number for a loose invoice, with a person confirming it. That is not built.

AI coding assistants (Claude and Codex) helped build the tool: the rules, the code, the tests and this text.

---

## 🧪 Does it work?

On invented data, yes. It has not been tried on real data. Details and how to repeat each check: [docs/TESTING.md](docs/TESTING.md).

| Check | Result |
|---|---|
| The sample, against answers worked out by hand at two cut-off dates | all amounts and reasons match |
| A second version of the rules in SQL, compared on 40,000 random datasets | same answer on all of them, after unclear rules were rewritten |
| Rules broken on purpose, one at a time, to see whether the tests notice | 41 of 45 breaks noticed on the first run, all written in a separate session that had not seen the tests; the 4 misses now have tests |
| Reviews before publishing: logic, privacy and security, wording, first-time use, overall | nine serious faults, all changed, [listed here](docs/TESTING.md#what-the-reviews-found) |
| A review of the published version 0.1.0 by another vendor's AI model | two more serious faults, which every check above had missed, and several smaller ones; all changed in 0.1.1, [listed here](docs/TESTING.md#what-a-review-after-publishing-found) |
| Every test, on Python 3.10 to 3.14 | pass, on Windows and Linux; Mac not tried |

The reviews before publishing, the second version and the 45 breaks came from separate Claude sessions, and the later review from GPT, an OpenAI model. None came from a person. The one that wrote the second version saw only the rules and the file layout. That catches slips and unclear rules. It does not prove the rules are the right ones, because the same family of models wrote both. The reviews showed why that matters: most of the serious faults were in the rules themselves, so both versions had them and agreed.

---

## 🚧 Limitations

- **Invented data only.** The sample was made to contain awkward cases. Real exports will have some I did not think of.
- **It cannot find a job that nobody marked as finished.** Calendars, time sheets and stock used are the places to look for those.
- **It trusts the job number.** An invoice with the wrong number that belongs to the same customer looks right to it.
- **It notices few near matches.** Job numbers that differ only in capitals, signs or leading zeros become a question. `Gem` and `Gem Ltd` are two customers until you say otherwise in the mapping file.
- **It can ask too much.** One old invoice with no job number puts every open job of that customer in check first. There is no age limit.
- **Deposits have to be on invoices.** A deposit that was booked only as a payment cannot be seen. If the lines file shows that it was taken off the final invoice, the job lands in check first. Without a lines file the tool cannot see that either, and an amount equal to the deposit shows as ready to bill.
- **A date in the past is only partly rebuilt.** Rows recorded later are left out, but invoice states, prices and sign-offs are as they were exported.
- **CSV files only, one currency per run.** It does not connect to any software and does not send or change invoices.
- **No savings claim.** I have not measured what it finds in a real company.

---

## 📖 How to read this repo

| File | What it is | Minutes |
|---|---|---|
| [docs/RULES.md](docs/RULES.md) | The definition: every rule in plain language, numbered | 10 |
| [unbilled_jobs/rules.py](unbilled_jobs/rules.py) | The same rules in Python, with the rule numbers beside them | 15 |
| [tests/test_sample.py](tests/test_sample.py) | The sample with answers worked out by hand | 3 |
| [docs/TESTING.md](docs/TESTING.md) | What was tested, how, and what was missed | 5 |
| [docs/FILES.md](docs/FILES.md) | Columns, mapping file, outputs, exit codes | 5 |

---

## 🛠️ Build decisions

**The rules came first.** The plain-language rules were written before the code, so that a second version could be written from them alone. Comparing the two showed where the rules could be read two ways, and those rules were rewritten.

**One question holds the whole open amount.** It would be possible to split a C$1,000 job into "C$700 sure" and "C$300 unsure". But a missing purchase order or a loose invoice can change all of it, and a person has to look at the job once either way.

**An invoice is used whole or not at all.** If the lines do not add up to the total, the tool does not pick which one is right. The job is held until someone fixes the invoice.

**A draft is not billed, and not forgotten.** Counting drafts as billed hides them. Ignoring them invites a second invoice.

**Python's standard library only.** Nothing to install or keep up to date, which also makes the tool easier to check before it gets near customer data.

---

## 🗺️ Roadmap

- [ ] Try it on a real export, with the owner's permission and the names removed
- [ ] Ready-made mapping files for common export layouts, once I have seen real ones

---

## 🧭 Why I built this

I am an accountant by training, and I build systems where code does the checking and people make the decisions. Unbilled work is a good small test of that idea: it sounds like a five-minute comparison of two lists, and most of the work is in deciding what to do when the lists do not agree.

The approach is the same as in my other projects: [FinAgent OS](https://github.com/RZ-Logic/finagent-os), where approval rules are enforced by the database and the AI tools have no way to approve anything, and [RegisterBench](https://github.com/RZ-Logic/RegisterBench), which tests public rule sets for AI-sounding writing instead of trusting them.

---

## 📜 License

MIT, see [LICENSE](LICENSE). Keep the copyright and permission notice; a link back is appreciated.

## 💬 Contact

**Rizwan Ahmed**
<br>
Founder, Velocyt Consulting

- Website: [velocyt.ca](https://velocyt.ca)
- GitHub: [@RZ-Logic](https://github.com/RZ-Logic)
