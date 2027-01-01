# How it was tested

All of this was done on invented data. No real company's files have been through the tool, so nothing here says how often real exports contain these cases, or what they look like when they do.

## Run the tests

```
python -m unittest
```

Nothing to install. It takes about 20 seconds.

## What is checked

| Check | Where | What it covers |
|---|---|---|
| Answers worked out by hand | [test_sample.py](../tests/test_sample.py) | Every finished job in the sample, at two cut-off dates, with amounts and reasons |
| Small cases for the rules | [test_rules.py](../tests/test_rules.py) | The rules in [RULES.md](RULES.md), including 10 cases that an earlier draft of this check got wrong and the faults that the reviews found |
| Files and command line | [test_files.py](../tests/test_files.py) | Broken files, amounts and dates, the mapping file, exit codes, a write that fails at every step, control totals that fail, harmful text in cells, the tables of the report |
| Things that must always hold | [test_properties.py](../tests/test_properties.py) | 300 random datasets: amounts add back to the price, no money or row is lost, row order does not matter, later records never change a past answer (on the 239 sets with recorded dates), a second firm changes nothing (on the 165 sets this can be tried on), an invoice whose state, date or total becomes unreadable frees no job (684 invoices), draft above price is what posting the drafts adds |
| A second version | [test_second_version.py](../tests/test_second_version.py) | The same answers from a separate SQL version, on the sample, 300 random datasets, dates and job numbers written in many ways, and a few cases that are too rare in the random data |
| Breaking the rules on purpose | [break_rules.py](../tests/break_test/break_rules.py) | Whether the tests notice when a rule is changed |

## The second version

The rules exist twice: in Python, and in SQL in [tests/second_version](../tests/second_version). The SQL was written from RULES.md and FILES.md alone. Its author did not see the Python code, the tests or the sample.

**How independent is it?** Not fully. Both were written by Claude models in separate sessions, so both could misread a sentence in the same way. It catches slips and unclear rules. It does not prove that the rules are the right ones.

What the comparison showed:

- **First run:** 3,198 of 3,200 random datasets gave the same answer, and so did the sample at both cut-off dates. The two differences had one cause: the rules did not say whether a tax cell that is blank or cannot be read matters when there is no lines file.
- The author of the SQL version also listed the places where the rules could be read two ways. I rewrote those, and two of them changed the tool. An invoice that does not add up now holds all of that customer's jobs, not only the job it names, because the missing money may be for another one.
- **After that:** the same answer on all 40,000 new random datasets and on the sample.
- **After the reviews** (below) had changed the rules, both versions were changed and the random data was widened to reach the new rules. First comparison: 41 of 2,400 datasets differed, because three new sentences could be read two ways. With those settled: the same answer on all 40,000 new datasets and on the sample.
- **For version 0.1.1** the rules changed again, and so did both versions and the random data. The random datasets showed no difference. A case written by hand did: an invoice that cannot be used, shows no customer and names jobs of two customers. The rules could be read two ways there. With that settled: the same answer on all 40,000 new datasets (`RANDOM_START=5000000`) and on the sample.

To compare more datasets, set how many and where to start (this is for a Linux or Mac terminal):

```
RANDOM_START=1000 RANDOM_SETS=5000 python -m unittest tests.test_second_version
```

## Breaking the rules on purpose

Passing tests say little if they would also pass on wrong code. So [breaks.json](../tests/break_test/breaks.json) lists small, wrong changes to the code, such as "tax counts as billed work". Each is applied alone to a copy, and the tests should fail.

Some of the breaks were written together with the tests. The others came from a separate Claude session that saw the rules and the code but not the tests.

| Breaks written by | Number | Noticed, first run | Noticed now |
|---|---|---|---|
| a separate session, without seeing the tests | 45 | **41** | 45 |
| the author of the tests | 21 | 21 | 21 |

The first number is the one to judge the tests by. Four of the 45 breaks got past every test, and only 27 were noticed by the hand-written cases alone:

- a late invoice in one firm made the tool overlook a line with the same invoice number in another firm;
- an invoice line with a blank firm was no longer held against the job it named;
- two copies of an invoice that differ only in a column the tool does not read counted as conflicting;
- a mapping file stopped the tool from reading files that start with a byte order mark, as Excel saves them.

After that I wrote a case for each break that the hand-written cases had missed, so the last column shows only that those cases work. The first run is kept in [first_run.json](../tests/break_test/first_run.json).

The same session also found two real faults in the code: a row with a cell too many did not hold its job if the mapping file translated job numbers, and a date such as `1112026` was guessed. Both are fixed and have tests.

These 45 breaks were nearly all in the rules. None was in the report page, and that turned out to be a gap. A later reviewer made 11 more breaks, mostly in the page and its wording, and the tests missed **7** of them. Each of those 7 now has a test and is in the list. So are 13 breaks for the rules that were added after the reviews, and 31 for what was changed after the review of version 0.1.0. All 117 are noticed by the hand-written cases alone.

To repeat it (35 to 55 seconds here, longer on a small computer):

```
python tests/break_test/break_rules.py
```

## What the reviews found

Five separate Claude sessions reviewed the tool before it was finished: one tried to break the logic, one looked at privacy and security, one used it as a first-time user, one checked every claim in the text, and one argued against publishing it. No person outside the project has reviewed it.

The logic review found nine serious faults. In each, the tool gave an answer that looked settled while the files held a hint against it:

1. Two jobs billed on one job number left the second job ready to bill.
2. An optional column with its heading in other capitals, such as `Job`, was ignored without a word.
3. `0101` and `101`, or two job numbers in one cell, did not raise a question.
4. Without a recorded date, an invoice dated after the cut-off vanished.
5. Firm names had to match in capitals.
6. A broken invoice row that showed the customer but no job number held nothing.
7. The minimum per customer ignored the tool's own open questions, such as a possible price cut.
8. A credit with no job number left the job looking fully billed.
9. An invoice for a customer with no job in the file was not pointed out, and two ways of storing the same accented letter made two customers.

All nine were in the tool when both versions agreed on the first 40,000 datasets. Agreement shows that the code follows the rules, not that the rules are right. The rules, both versions and the tests were changed, and the comparison was run again.

The last review found that the top line of the sample report was a job with an invoice recorded two days after the cut-off. The amount was right for that date, but nothing said so. The report now names such invoices.

**Known gaps, left as they are.** A void invoice for `0101` raises no question on job `101`. If a void invoice names a job only on a tax line and its own row cannot be used, that job is not held. A held-back invoice for a job number that is not listed is on the list of rows to look at and lowers the customer's minimum, but it puts no note on the customer's jobs. If an invoice is held back because its tax column and its tax lines differ, only the jobs it names are held, although part of the money may be for another job. A void invoice that cannot be used counts as money, so it can hold more jobs than it should.

## What a review after publishing found

Version 0.1.0 was then reviewed by GPT, a model from another vendor (OpenAI), which wrote its own test scripts. I ran those and my own, and could reproduce every fault it reported. Two were serious, and all of the checks above had missed them:

1. **An invoice that could not be used could release a job.** An invoice made out to the wrong customer, or for more than the price of its job, puts other jobs in check first. If the same invoice also had a status the tool does not know, those jobs went to ready to bill. I broke 8,623 invoices in random datasets one at a time: 65 of them released a job, mostly without a note. With version 0.1.1 none of the same 8,623 does. The author of the SQL version then pointed out one more way, an invoice with no customer on it. That is closed too, as far as the invoice shows whose job it names.
2. **Tax could count as billed work.** If the tax column and the tax lines of an invoice showed different tax, the tool used the lines without a word. Such an invoice is now held back.

The smaller ones:

- Draft above price left out a credit that was already posted. It was too high for 93 of the 2,523 jobs on which this could be tried in 40,000 random datasets, and should have been zero for 51 of them.
- The minimum per customer could be too high if a held-back invoice had tax below zero.
- The mapping file did not treat accents the way the cells are treated, and of two entries that contradict each other the last one won.
- A run that failed while writing could leave files from two runs in the folder.
- Invoices recorded after the cut-off were not always named: those without a number, those without a job number, and those for a job that was already billed in full.
- The README said that a deposit booked as a payment always ends in check first. Without a lines file it does not.
- A few sentences in the report were wrong or missing.

**Why the earlier checks missed the two serious ones.** Both versions followed the same rules, and the rules were wrong, so they agreed. The random data had a hole as well: it always put the same tax in both places, so no number of datasets could have shown the second fault. It now has invoices whose tax differs, more invoices that cannot be used, invoices on which only some lines have a job number, and dates and job numbers written in more ways. I then broke each new rule and ran the random datasets alone, to see whether they reach it. Three cases came up at most twice in 16,000 datasets: a credit that cannot be used next to an invoice that is too large, lines without an invoice that are too much for their job, and an invoice without a customer. Both versions are compared on those directly.

Two checks were added for all random datasets: an invoice whose state, date or total becomes unreadable never moves a job out of check first, and draft above price is exactly what posting the drafts adds.

## Python versions

Every test passes on Python 3.10.19, 3.11.14, 3.12.11, 3.13.10 and 3.14.9 on Windows 11.

The workflow in `.github/workflows/tests.yml` runs the tests and both examples on Linux (Ubuntu, Python 3.10 to 3.14) and Windows (3.14) after each push to `main` and on pull requests. Its first run, on 1 January 2027, passed on all six. Mac is untested.

## What is not tested

- Real exports from any billing software.
- Very large files. The largest try was 50,000 jobs with about 45,000 invoices: about 4 seconds on a desktop computer and a 15 MB report page.
- How well people understand the report. Nobody outside the project has used it yet.
- Whether the rules fit a given company. Holdbacks, billing by stage and hourly work need other rules.
