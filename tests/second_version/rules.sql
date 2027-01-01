-- The rules in RULES.md, written a second time in SQL.
--
-- second.py fills three tables and then runs this file from top to bottom:
--   setting(as_of, grace_days)        one row
--   heading(file, col, name)          the columns of each CSV, by the names in FILES.md;
--                                     no rows for a file that is not there
--   cell(file, row_no, col, value)    every other cell, trimmed of white space at both ends
--                                     and in Unicode form NFC; the header is row 1
--
-- It also provides six functions that read one cell:
--   read_cents(text)   whole cents, or NULL if the text is not an amount
--   read_date(text)    YYYY-MM-DD, or NULL if the text is not a date; a time is ignored
--   read_yes_no(text)  1, 0, or NULL if it is neither
--   read_name(text)    customer or firm name without capitals or extra white space
--   short_form(text)   the short form of a job number (section 1)
--   short_forms(text)  the short forms of a cell and of each of its parts, with a space
--                      between them
--
-- The results are the tables whose names start with out_.
--
-- A column that is not in the file is NULL on every row. A blank cell is ''.
-- The column firm holds the name as it is compared (section 1), or '' without firms.
-- Every row ends up with a code. NULL means used, AFTER_CUT_OFF and
-- DUPLICATE_DROPPED say what they are, and anything else is a problem.


-- ===================================================================
-- Reading the rows
-- ===================================================================

-- Rule 2.6: rows that are completely blank are skipped. The others keep their number.
CREATE TEMP TABLE record AS
SELECT file,
       row_no,
       COUNT(*) AS cells,
       (SELECT COUNT(*) FROM heading h WHERE h.file = cell.file) AS headings
FROM cell
GROUP BY file, row_no
HAVING MAX(value <> '') = 1;

-- Rule 3.1: a cell only gets a column name when its row has the right number of cells.
CREATE TEMP TABLE named_cell AS
SELECT r.file, r.row_no, h.name, c.value
FROM record r
JOIN cell c    ON c.file = r.file AND c.row_no = r.row_no
JOIN heading h ON h.file = c.file AND h.col = c.col
WHERE r.cells = r.headings;

CREATE TEMP TABLE has_lines AS
SELECT EXISTS (SELECT 1 FROM heading WHERE file = 'lines') AS yes;


-- ===================================================================
-- Jobs
-- ===================================================================

CREATE TEMP TABLE job_row AS
WITH t AS (
    SELECT row_no,
           MAX(CASE WHEN name = 'firm'        THEN value END) AS firm_text,
           MAX(CASE WHEN name = 'job'         THEN value END) AS job,
           MAX(CASE WHEN name = 'customer'    THEN value END) AS customer,
           MAX(CASE WHEN name = 'finished'    THEN value END) AS finished_text,
           MAX(CASE WHEN name = 'recorded'    THEN value END) AS recorded_text,
           MAX(CASE WHEN name = 'price'       THEN value END) AS price_text,
           MAX(CASE WHEN name = 'kind'        THEN value END) AS kind_text,
           MAX(CASE WHEN name = 'po_required' THEN value END) AS po_required,
           MAX(CASE WHEN name = 'po_on_file'  THEN value END) AS po_on_file,
           MAX(CASE WHEN name = 'signed_off'  THEN value END) AS signed_off
    FROM named_cell
    WHERE file = 'jobs'
    GROUP BY row_no
)
SELECT t.*,
       read_name(firm_text)                  AS firm,
       read_name(customer)                   AS customer_key,
       read_date(finished_text)              AS finished,
       read_date(recorded_text)              AS recorded,
       LOWER(COALESCE(kind_text, ''))        AS kind,
       CASE
           -- Rule 2.1 is decided first. Rule 2.2: without a recorded column every row is
           -- taken as recorded in time.
           WHEN read_date(recorded_text) > (SELECT as_of FROM setting) THEN 'AFTER_CUT_OFF'
           WHEN job = '' OR firm_text = '' THEN 'MISSING_ID'                      -- rule 3.2
       END AS first_code
FROM t;

CREATE INDEX temp.job_row_id ON job_row (firm, job);

-- Rule 3.3: rows with the same firm and job number. Every other column the tool knows
-- is compared as text, so even a capital letter is a difference.
CREATE TEMP TABLE job_repeat AS
SELECT a.row_no,
       MIN(b.row_no) AS first_row,
       MAX((a.customer, a.finished_text, a.recorded_text, a.price_text, a.kind_text,
            a.po_required, a.po_on_file, a.signed_off)
           IS NOT
           (b.customer, b.finished_text, b.recorded_text, b.price_text, b.kind_text,
            b.po_required, b.po_on_file, b.signed_off)) AS differs
FROM job_row a
JOIN job_row b ON b.firm = a.firm AND b.job = a.job
WHERE a.first_code IS NULL AND b.first_code IS NULL
GROUP BY a.row_no;

CREATE TEMP TABLE job_checked AS
SELECT j.row_no,
       j.firm,
       j.job,
       j.customer_key,
       j.finished,
       COALESCE(j.finished <= s.as_of, 0) AS is_finished,                    -- rule 2.3
       j.kind <> 'no_charge'              AS billable,
       read_cents(j.price_text)           AS price,
       j.po_required,
       j.po_on_file,
       j.signed_off,
       CASE
           WHEN j.first_code IS NOT NULL THEN j.first_code
           WHEN r.differs                THEN 'CONFLICTING_DUPLICATE'        -- rule 3.3
           WHEN j.row_no > r.first_row   THEN 'DUPLICATE_DROPPED'            -- rule 3.3
           -- Rule 3.4
           WHEN j.customer = ''          THEN 'MISSING_CUSTOMER'
           WHEN j.finished_text <> '' AND j.finished IS NULL   THEN 'BAD_DATE'
           WHEN j.recorded_text <> '' AND j.recorded IS NULL   THEN 'BAD_DATE'
           WHEN j.finished_text <> '' AND j.recorded_text = '' THEN 'BAD_DATE'
           WHEN j.finished <= s.as_of AND j.kind NOT IN ('', 'billable', 'no_charge')
                                         THEN 'BAD_KIND'
           WHEN j.finished <= s.as_of AND j.kind <> 'no_charge'
                AND COALESCE(read_cents(j.price_text), -1) < 0
                                         THEN 'BAD_AMOUNT'
       END AS code
FROM job_row j
CROSS JOIN setting s
LEFT JOIN job_repeat r ON r.row_no = j.row_no;

-- The jobs money can be matched to, finished or not.
CREATE TEMP TABLE listed_job AS
SELECT firm, job, customer_key, finished, is_finished, billable,
       CASE WHEN billable THEN price ELSE 0 END AS should_be_billed,         -- section 1
       po_required, po_on_file, signed_off
FROM job_checked
WHERE code IS NULL;

CREATE INDEX temp.listed_job_id ON listed_job (firm, job);

-- Section 1: a firm is shown the way it is first written, also if that row is left out
-- later. A firm in the results always has a job that is used, so the jobs file decides
-- and the other files are never needed.
CREATE TEMP TABLE firm_name AS
SELECT j.firm, COALESCE(j.firm_text, '') AS shown
FROM job_row j
JOIN (SELECT firm, MIN(row_no) AS row_no
      FROM job_row
      GROUP BY firm) f ON f.row_no = j.row_no;


-- ===================================================================
-- Invoices, one row at a time
-- ===================================================================

CREATE TEMP TABLE invoice_row AS
WITH t AS (
    SELECT row_no,
           MAX(CASE WHEN name = 'firm'     THEN value END) AS firm_text,
           MAX(CASE WHEN name = 'invoice'  THEN value END) AS invoice,
           MAX(CASE WHEN name = 'customer' THEN value END) AS customer,
           MAX(CASE WHEN name = 'date'     THEN value END) AS date_text,
           MAX(CASE WHEN name = 'recorded' THEN value END) AS recorded_text,
           MAX(CASE WHEN name = 'status'   THEN value END) AS status_text,
           MAX(CASE WHEN name = 'total'    THEN value END) AS total_text,
           MAX(CASE WHEN name = 'job'      THEN value END) AS job,
           MAX(CASE WHEN name = 'tax'      THEN value END) AS tax_text
    FROM named_cell
    WHERE file = 'invoices'
    GROUP BY row_no
),
dated AS (
    SELECT t.*,
           read_name(firm_text)     AS firm,
           read_name(customer)      AS customer_key,
           read_date(date_text)     AS invoice_date,
           read_date(recorded_text) AS recorded
    FROM t
)
SELECT dated.*,
       CASE
           -- Rule 2.1 is decided first. Rule 2.2 as for the jobs.
           WHEN recorded > (SELECT as_of FROM setting) THEN 'AFTER_CUT_OFF'
           WHEN invoice = '' OR firm_text = ''         THEN 'MISSING_ID'     -- rule 3.2
       END AS first_code
FROM dated;

CREATE INDEX temp.invoice_row_id ON invoice_row (firm, invoice);

-- Rule 3.3: rows with the same firm and invoice number.
CREATE TEMP TABLE invoice_repeat AS
SELECT a.row_no,
       MIN(b.row_no) AS first_row,
       MAX((a.customer, a.date_text, a.recorded_text, a.status_text,
            a.total_text, a.job, a.tax_text)
           IS NOT
           (b.customer, b.date_text, b.recorded_text, b.status_text,
            b.total_text, b.job, b.tax_text)) AS differs
FROM invoice_row a
JOIN invoice_row b ON b.firm = a.firm AND b.invoice = a.invoice
WHERE a.first_code IS NULL AND b.first_code IS NULL
GROUP BY a.row_no;

CREATE TEMP TABLE invoice_checked AS
WITH coded AS (
    SELECT i.row_no,
           i.firm,
           COALESCE(i.firm_text = '', 0) AS firm_is_blank,
           i.invoice,
           i.customer_key,
           i.invoice_date,
           LOWER(i.status_text)     AS status,
           COALESCE(i.job, '')      AS job,
           read_cents(i.total_text) AS total,
           read_cents(i.tax_text)   AS tax,
           i.tax_text IS NOT NULL AND read_cents(i.tax_text) IS NULL AS tax_unread,
           r.first_row,
           CASE
               WHEN i.first_code IS NOT NULL THEN i.first_code
               WHEN r.differs                THEN 'CONFLICTING_DUPLICATE'    -- rule 3.3
               WHEN i.row_no > r.first_row   THEN 'DUPLICATE_DROPPED'        -- rule 3.3
               -- Rule 3.5
               WHEN i.customer = ''          THEN 'MISSING_CUSTOMER'
               WHEN i.invoice_date IS NULL   THEN 'BAD_DATE'
               WHEN i.recorded_text IS NOT NULL AND i.recorded IS NULL
                                             THEN 'BAD_DATE'
               WHEN LOWER(i.status_text) NOT IN ('posted', 'draft', 'void')
                                             THEN 'BAD_STATUS'
               -- Rule 3.8: the amounts of a void invoice are not checked.
               WHEN LOWER(i.status_text) = 'void'
                                             THEN NULL
               WHEN read_cents(i.total_text) IS NULL
                                             THEN 'BAD_AMOUNT'
               WHEN NOT (SELECT yes FROM has_lines)
                    AND i.tax_text IS NOT NULL
                    AND read_cents(i.tax_text) IS NULL
                                             THEN 'BAD_AMOUNT'
           END AS code
    FROM invoice_row i
    LEFT JOIN invoice_repeat r ON r.row_no = i.row_no
)
SELECT coded.*,
       -- The rows of one invoice share an id. Rule 3.2: a row without an invoice number
       -- is an invoice of its own. Rows that are left out, or whose firm is blank, have none.
       CASE
           WHEN code IN ('AFTER_CUT_OFF', 'DUPLICATE_DROPPED') OR firm_is_blank THEN NULL
           WHEN code = 'MISSING_ID' THEN row_no
           ELSE first_row
       END AS invoice_id
FROM coded;

CREATE INDEX temp.invoice_checked_id     ON invoice_checked (invoice_id);
CREATE INDEX temp.invoice_checked_number ON invoice_checked (firm, invoice);

CREATE TEMP TABLE invoice AS
SELECT invoice_id,
       firm,
       MIN(invoice)          AS invoice,
       COUNT(*)              AS row_count,     -- more than one means conflicting rows
       MIN(total)            AS total,
       MIN(tax)              AS tax,
       MAX(job <> '')        AS has_job,
       MAX(code IS NOT NULL) AS row_problem,
       -- Rule 3.8 is for a void invoice with nothing wrong on its own row.
       -- Any other void invoice is held back, and its lines are checked as usual.
       MIN(status = 'void') AND NOT MAX(code IS NOT NULL) AS is_void
FROM invoice_checked
WHERE invoice_id IS NOT NULL
GROUP BY invoice_id, firm;

CREATE INDEX temp.invoice_number ON invoice (firm, invoice);


-- ===================================================================
-- Invoice lines
-- ===================================================================

CREATE TEMP TABLE line_row AS
WITH t AS (
    SELECT row_no,
           MAX(CASE WHEN name = 'firm'    THEN value END) AS firm_text,
           MAX(CASE WHEN name = 'invoice' THEN value END) AS invoice,
           MAX(CASE WHEN name = 'type'    THEN value END) AS type_text,
           MAX(CASE WHEN name = 'amount'  THEN value END) AS amount_text,
           MAX(CASE WHEN name = 'job'     THEN value END) AS job,
           MAX(CASE WHEN name = 'line'    THEN value END) AS line_no
    FROM named_cell
    WHERE file = 'lines'
    GROUP BY row_no
)
SELECT t.row_no,
       read_name(t.firm_text)    AS firm,
       COALESCE(t.firm_text = '', 0) AS firm_is_blank,
       t.invoice,
       COALESCE(t.job, '')       AS job,
       COALESCE(t.line_no, '')   AS line_no,
       t.type_text,
       LOWER(t.type_text)        AS type,
       t.amount_text,
       read_cents(t.amount_text) AS amount,
       i.invoice_id,
       COALESCE(i.is_void, 0)    AS on_void,
       CASE
           WHEN t.invoice = '' OR t.firm_text = '' THEN 'MISSING_ID'         -- rule 3.2
           -- Rule 2.1: a line follows its invoice, and a row recorded in time comes first.
           WHEN i.invoice_id IS NULL
                AND EXISTS (SELECT 1 FROM invoice_checked late
                            WHERE late.firm = read_name(t.firm_text)
                              AND late.invoice = t.invoice
                              AND late.code = 'AFTER_CUT_OFF')
                                              THEN 'AFTER_CUT_OFF'
       END AS first_code
FROM t
LEFT JOIN invoice i ON i.firm = read_name(t.firm_text) AND i.invoice = t.invoice
                   AND t.invoice <> '' AND t.firm_text IS NOT '';

CREATE INDEX temp.line_row_id ON line_row (firm, invoice, line_no);

-- Rule 3.3: rows with the same firm, invoice number and line number.
-- A blank line number is never a duplicate. Rule 3.8: nor is a line on a void invoice.
CREATE TEMP TABLE line_repeat AS
SELECT a.row_no,
       MIN(b.row_no) AS first_row,
       MAX((a.type_text, a.amount_text, a.job)
           IS NOT
           (b.type_text, b.amount_text, b.job)) AS differs
FROM line_row a
JOIN line_row b ON b.firm = a.firm AND b.invoice = a.invoice AND b.line_no = a.line_no
WHERE a.first_code IS NULL AND b.first_code IS NULL
  AND a.line_no <> ''
  AND NOT a.on_void
GROUP BY a.row_no;

CREATE TEMP TABLE line_checked AS
SELECT l.row_no, l.firm, l.firm_is_blank, l.invoice_id, l.job, l.type, l.amount,
       CASE
           WHEN l.first_code IS NOT NULL THEN l.first_code
           WHEN r.differs                THEN 'CONFLICTING_DUPLICATE'        -- rule 3.3
           WHEN l.row_no > r.first_row   THEN 'DUPLICATE_DROPPED'            -- rule 3.3
           -- Rule 3.6
           WHEN l.invoice_id IS NULL     THEN 'NO_INVOICE'
           WHEN l.on_void                THEN NULL                           -- rule 3.8
           WHEN l.type NOT IN ('work', 'deposit', 'deposit_applied', 'credit', 'tax')
                                         THEN 'BAD_TYPE'
           WHEN l.amount IS NULL         THEN 'BAD_AMOUNT'
           WHEN l.type IN ('work', 'deposit') AND l.amount < 0
                                         THEN 'BAD_SIGN'
           WHEN l.type IN ('deposit_applied', 'credit') AND l.amount > 0
                                         THEN 'BAD_SIGN'
       END AS code
FROM line_row l
LEFT JOIN line_repeat r ON r.row_no = l.row_no;

-- The lines that hang on an invoice, without the dropped duplicates.
CREATE TEMP TABLE invoice_line AS
SELECT row_no, invoice_id, job, type, amount, code
FROM line_checked
WHERE invoice_id IS NOT NULL
  AND code IS NOT 'DUPLICATE_DROPPED';

CREATE INDEX temp.invoice_line_id ON invoice_line (invoice_id);


-- ===================================================================
-- Rule 3.7: an invoice is used whole or not at all
-- ===================================================================

CREATE TEMP TABLE line_sum AS
SELECT invoice_id,
       MAX(type = 'tax')   AS has_tax_line,
       MAX(amount IS NULL) AS unread,
       SUM(amount)         AS amount,
       SUM(CASE WHEN type = 'tax' THEN amount END) AS tax_amount,
       SUM(MAX(amount, 0)) AS above_zero
FROM invoice_line
GROUP BY invoice_id;

CREATE INDEX temp.line_sum_id ON line_sum (invoice_id);

-- Tax kept on the invoice row: there are lines, none of them tax, the invoice has one row,
-- and the tax column is exactly what the lines and the total differ by. It then counts as
-- a tax line of the invoice, but not as a row of the lines file.
CREATE TEMP TABLE row_tax AS
SELECT i.invoice_id, c.tax AS amount
FROM invoice i
JOIN invoice_checked c ON c.invoice_id = i.invoice_id
JOIN line_sum l        ON l.invoice_id = i.invoice_id
WHERE i.row_count = 1
  AND NOT l.has_tax_line
  AND NOT l.unread
  AND c.total - l.amount = c.tax;

CREATE INDEX temp.row_tax_id ON row_tax (invoice_id);

CREATE TEMP TABLE invoice_verdict AS
WITH tested AS (
    SELECT i.*,
           EXISTS (SELECT 1 FROM invoice_line l
                   WHERE l.invoice_id = i.invoice_id
                     AND l.code IS NOT NULL) AS line_problem,
           -- A line that is not tax names another job than the invoice does.
           EXISTS (SELECT 1
                   FROM invoice_checked c
                   JOIN invoice_line l ON l.invoice_id = c.invoice_id
                   WHERE c.invoice_id = i.invoice_id
                     AND c.job <> '' AND l.job <> '' AND l.job <> c.job
                     AND l.type <> 'tax') AS job_conflict,
           -- Does the invoice clearly add up (rule 6.2): one row, every amount readable,
           -- and the lines, tax included, equal to the total? No lines add up to zero.
           -- Without a lines file there are no lines to compare with the total, but rows
           -- that conflict and a total that cannot be read still count.
           i.row_count = 1
           AND i.total IS NOT NULL
           AND (NOT (SELECT yes FROM has_lines)
                OR (COALESCE(s.unread, 0) = 0
                    AND i.total = COALESCE(s.amount, 0) + COALESCE(x.amount, 0))) AS adds_up,
           -- Do the tax lines differ from the tax column? No tax lines add up to zero. A
           -- column that is missing, blank or unreadable gives nothing to compare. Tax kept
           -- on the invoice row counts as a tax line here too.
           (SELECT yes FROM has_lines)
           AND i.tax IS NOT NULL
           AND i.tax <> COALESCE(s.tax_amount, 0) + COALESCE(x.amount, 0) AS tax_differs
    FROM invoice i
    LEFT JOIN line_sum s ON s.invoice_id = i.invoice_id
    LEFT JOIN row_tax x  ON x.invoice_id = i.invoice_id
)
SELECT invoice_id, firm, row_count, is_void, has_job, adds_up,
       -- The last three are tested only when nothing else is wrong. The first of them can
       -- apply together with either of the others, and then only the first is shown here.
       CASE
           WHEN row_problem  THEN 'OWN_PROBLEM'
           WHEN is_void      THEN NULL                                       -- rule 3.8
           WHEN line_problem THEN 'LINE_HAS_PROBLEM'
           WHEN job_conflict THEN 'JOB_CONFLICT'
           WHEN NOT adds_up  THEN 'NOT_TIED'
           WHEN tax_differs  THEN 'TAX_DIFFERS'
       END AS held_code
FROM tested;

CREATE INDEX temp.invoice_verdict_id ON invoice_verdict (invoice_id);


-- ===================================================================
-- What happened to every row in every file
-- ===================================================================

CREATE TEMP TABLE row_code AS
SELECT file, row_no, 'WRONG_CELL_COUNT' AS code                              -- rule 3.1
FROM record
WHERE cells <> headings
UNION ALL
SELECT 'jobs', row_no, code
FROM job_checked
UNION ALL
SELECT 'invoices', c.row_no, COALESCE(c.code, v.held_code)                   -- rule 3.7
FROM invoice_checked c
LEFT JOIN invoice_verdict v ON v.invoice_id = c.invoice_id
UNION ALL
SELECT 'lines', l.row_no,
       COALESCE(l.code, CASE WHEN v.held_code IS NOT NULL
                             THEN 'INVOICE_HAS_PROBLEM' END)                 -- rule 3.7
FROM line_checked l
LEFT JOIN invoice_verdict v ON v.invoice_id = l.invoice_id;

CREATE TEMP TABLE row_result AS
SELECT file, row_no, code,
       CASE
           WHEN code IS NULL               THEN 'used'
           WHEN code = 'AFTER_CUT_OFF'     THEN 'after_cut_off'
           WHEN code = 'DUPLICATE_DROPPED' THEN 'duplicate'
           ELSE 'problem'
       END AS result
FROM row_code;

CREATE INDEX temp.row_result_file ON row_result (file, row_no);


-- ===================================================================
-- Section 4: tying invoice money to jobs
-- ===================================================================

-- Posted and draft invoices that can be used. Each has exactly one row left.
CREATE TEMP TABLE live_invoice AS
SELECT c.invoice_id, c.firm, c.customer_key, c.job, c.total, c.tax,
       CASE WHEN c.status = 'posted' AND c.invoice_date <= s.as_of
            THEN 'posted' ELSE 'draft' END                 AS state,         -- rule 2.4
       c.status = 'posted' AND c.invoice_date > s.as_of    AS dated_later    -- rule 2.4
FROM invoice_checked c
JOIN invoice_verdict v ON v.invoice_id = c.invoice_id
CROSS JOIN setting s
WHERE v.held_code IS NULL AND NOT v.is_void;

CREATE INDEX temp.live_invoice_id ON live_invoice (invoice_id);

CREATE TEMP TABLE live_line (
    line_id INTEGER PRIMARY KEY, invoice_id, firm, customer_key, state, dated_later, job, type,
    amount, job_customer_key, place
);

INSERT INTO live_line (invoice_id, firm, customer_key, state, dated_later, job, type,
                       amount, job_customer_key, place)
WITH part AS (
    SELECT i.invoice_id, i.firm, i.customer_key, i.state, i.dated_later,
           CASE WHEN l.job <> '' THEN l.job ELSE i.job END AS job,           -- rule 4.1
           l.type, l.amount
    FROM live_invoice i
    JOIN invoice_line l ON l.invoice_id = i.invoice_id
    UNION ALL
    -- Rule 3.7: tax kept on the invoice row.
    SELECT i.invoice_id, i.firm, i.customer_key, i.state, i.dated_later, i.job, 'tax', x.amount
    FROM live_invoice i
    JOIN row_tax x ON x.invoice_id = i.invoice_id
    UNION ALL
    -- Rule 4.3: without a lines file the invoice is one line, total less tax.
    SELECT invoice_id, firm, customer_key, state, dated_later, job,
           CASE WHEN total - COALESCE(tax, 0) < 0 THEN 'credit' ELSE 'work' END,
           total - COALESCE(tax, 0)
    FROM live_invoice
    WHERE NOT (SELECT yes FROM has_lines)
    UNION ALL
    SELECT invoice_id, firm, customer_key, state, dated_later, job, 'tax', tax
    FROM live_invoice
    WHERE NOT (SELECT yes FROM has_lines) AND tax IS NOT NULL
)
SELECT p.*,
       j.customer_key AS job_customer_key,
       CASE
           WHEN p.type = 'tax' THEN 'tax'                                    -- rule 4.2
           WHEN p.job = ''     THEN 'no_job_number'                          -- rule 4.4
           WHEN j.job IS NULL  THEN 'unlisted_jobs'
           WHEN j.is_finished  THEN 'finished_jobs'
           ELSE                     'unfinished_jobs'
       END AS place
FROM part p
LEFT JOIN listed_job j ON j.firm = p.firm AND j.job = p.job;

CREATE INDEX temp.live_line_job      ON live_line (firm, job);
CREATE INDEX temp.live_line_customer ON live_line (firm, customer_key);


-- ===================================================================
-- Section 5: the amounts of each finished job
-- ===================================================================

CREATE TEMP TABLE job_money AS
WITH net AS (
    SELECT j.*,
           COALESCE((SELECT SUM(l.amount) FROM live_line l
                     WHERE l.firm = j.firm AND l.job = j.job
                       AND l.place = 'finished_jobs' AND l.state = 'posted'), 0) AS net_posted,
           COALESCE((SELECT SUM(l.amount) FROM live_line l
                     WHERE l.firm = j.firm AND l.job = j.job
                       AND l.place = 'finished_jobs' AND l.state = 'draft'), 0) AS net_draft
    FROM listed_job j
    WHERE j.is_finished
),
step_1 AS (
    SELECT net.*,
           MAX(0, MIN(net_posted, should_be_billed)) AS billed               -- rule 5.1
    FROM net
),
step_2 AS (
    SELECT step_1.*,
           should_be_billed - billed AS left_to_post,
           MAX(0, MIN(net_draft, should_be_billed - billed)) AS in_draft     -- rule 5.2
    FROM step_1
)
SELECT step_2.*,
       left_to_post - in_draft               AS open_amount,                 -- rule 5.3
       MAX(0, net_posted - should_be_billed) AS billed_above_price,          -- rule 5.4
       -- Rule 5.5: how much 5.4 would grow if the drafts were posted. A posted credit keeps
       -- its minus sign, so a draft that only bills it again is not too much.
       MAX(0, MAX(0, net_posted + net_draft - should_be_billed)
              - MAX(0, net_posted - should_be_billed)) AS draft_above_price,
       short_form(job)                       AS short_number                 -- section 1
FROM step_2;

CREATE INDEX temp.job_money_id       ON job_money (firm, job);
CREATE INDEX temp.job_money_number   ON job_money (job);
CREATE INDEX temp.job_money_short    ON job_money (firm, short_number);
CREATE INDEX temp.job_money_customer ON job_money (customer_key, firm);


-- ===================================================================
-- Rule 6.2: which jobs a problem can touch
-- ===================================================================

-- The jobs a held-back invoice names: on its rows, or on its lines that are not tax.
CREATE TEMP TABLE held_name AS
SELECT v.invoice_id, v.firm, c.job
FROM invoice_verdict v
JOIN invoice_checked c ON c.invoice_id = v.invoice_id
WHERE v.held_code IS NOT NULL AND c.job <> ''
UNION
SELECT v.invoice_id, v.firm, l.job
FROM invoice_verdict v
JOIN invoice_line l ON l.invoice_id = v.invoice_id
WHERE v.held_code IS NOT NULL AND l.job <> '' AND l.type <> 'tax';

-- Lines with no invoice to hang on. They touch the job they name, unless they are tax.
CREATE TEMP TABLE stray_line AS
SELECT row_no, firm, job, amount
FROM line_checked
WHERE invoice_id IS NULL
  AND code NOT IN ('AFTER_CUT_OFF', 'DUPLICATE_DROPPED')
  AND NOT firm_is_blank
  AND job <> ''
  AND type <> 'tax';

-- Section 1: the finished jobs with a number similar to one that is not listed. The cell,
-- or one of its parts, must give the short form of the whole job number.
CREATE TEMP TABLE similar_job AS
WITH RECURSIVE
unlisted (firm, cell) AS (
    SELECT firm, job FROM live_line WHERE place = 'unlisted_jobs'
    UNION
    SELECT firm, job FROM held_name
    UNION
    SELECT firm, job FROM stray_line
),
form (firm, cell, short, rest) AS (
    SELECT u.firm, u.cell, '', short_forms(u.cell) || ' '
    FROM unlisted u
    WHERE NOT EXISTS (SELECT 1 FROM listed_job j WHERE j.firm = u.firm AND j.job = u.cell)
    UNION ALL
    SELECT firm, cell, SUBSTR(rest, 1, INSTR(rest, ' ') - 1), SUBSTR(rest, INSTR(rest, ' ') + 1)
    FROM form
    WHERE rest <> ''
)
SELECT DISTINCT f.firm, f.cell, j.job, j.customer_key
FROM form f
JOIN job_money j ON j.firm = f.firm AND j.short_number = f.short
WHERE f.short <> '';

CREATE INDEX temp.similar_job_cell ON similar_job (firm, cell);

-- The finished jobs a held-back invoice touches by number, exact or similar.
CREATE TEMP TABLE held_touch AS
SELECT h.invoice_id, j.firm, j.job, j.customer_key
FROM held_name h
JOIN job_money j ON j.firm = h.firm AND j.job = h.job
UNION
SELECT h.invoice_id, s.firm, s.job, s.customer_key
FROM held_name h
JOIN similar_job s ON s.firm = h.firm AND s.cell = h.job;

-- The same for lines with no invoice to hang on.
CREATE TEMP TABLE stray_touch AS
SELECT l.row_no, l.amount, j.firm, j.job, j.customer_key
FROM stray_line l
JOIN job_money j ON j.firm = l.firm AND j.job = l.job
UNION
SELECT l.row_no, l.amount, s.firm, s.job, s.customer_key
FROM stray_line l
JOIN similar_job s ON s.firm = l.firm AND s.cell = l.job;

-- Too much for one job: what the unusable rows show for each job, by its exact number.
CREATE TEMP TABLE shown_money AS
WITH held_part (invoice_id, firm, job, amount) AS (
    SELECT v.invoice_id, v.firm,
           CASE WHEN l.job <> '' THEN l.job ELSE c.job END,                  -- rule 4.1
           l.amount
    FROM invoice_verdict v
    JOIN invoice_checked c ON c.invoice_id = v.invoice_id
    JOIN invoice_line l    ON l.invoice_id = v.invoice_id
    WHERE v.held_code IS NOT NULL AND v.row_count = 1 AND l.type <> 'tax'
    UNION ALL
    -- Rule 4.3: without a lines file the invoice is one line. If its tax cannot be read,
    -- the whole total counts.
    SELECT v.invoice_id, v.firm, c.job, c.total - COALESCE(c.tax, 0)
    FROM invoice_verdict v
    JOIN invoice_checked c ON c.invoice_id = v.invoice_id
    WHERE v.held_code IS NOT NULL AND v.row_count = 1
      AND NOT (SELECT yes FROM has_lines)
),
shown (firm, job, amount) AS (
    -- Negative lines count, but one invoice never takes away from what another one shows.
    -- SUM leaves out the amounts that cannot be read.
    SELECT firm, job, MAX(0, SUM(amount))
    FROM held_part
    GROUP BY invoice_id, firm, job
    UNION ALL
    SELECT firm, job, amount
    FROM stray_line
    WHERE amount > 0
)
SELECT firm, job, SUM(amount) AS amount
FROM shown
GROUP BY firm, job;

-- The customers a held-back invoice is made out to. If none of its rows shows one, the
-- customers of the finished jobs it touches by number stand in, because nobody else is known.
CREATE TEMP TABLE held_made_out_to AS
SELECT v.invoice_id, v.firm, c.customer_key
FROM invoice_verdict v
JOIN invoice_checked c ON c.invoice_id = v.invoice_id
WHERE v.held_code IS NOT NULL AND c.customer_key <> ''
UNION
SELECT t.invoice_id, t.firm, t.customer_key
FROM held_touch t
WHERE NOT EXISTS (SELECT 1 FROM invoice_checked c
                  WHERE c.invoice_id = t.invoice_id AND c.customer_key <> '');

-- The customers for whom a held-back invoice or an unusable line touches every finished job.
CREATE TEMP TABLE any_job_of AS
-- Money on an invoice to this customer may be for another job: the invoice does not clearly
-- add up, or names no job at all, or has a line that is not tax without a job number, or
-- names a listed job, finished or not, of a customer other than this one.
SELECT m.firm, m.customer_key
FROM held_made_out_to m
JOIN invoice_verdict v ON v.invoice_id = m.invoice_id
WHERE NOT v.adds_up
   OR NOT EXISTS (SELECT 1 FROM held_name h WHERE h.invoice_id = m.invoice_id)
   OR (NOT v.has_job
       AND EXISTS (SELECT 1 FROM invoice_line l
                   WHERE l.invoice_id = m.invoice_id
                     AND l.job = '' AND l.type <> 'tax'))
   OR EXISTS (SELECT 1
              FROM held_name h
              JOIN listed_job j ON j.firm = h.firm AND j.job = h.job
              WHERE h.invoice_id = m.invoice_id
                AND j.customer_key <> m.customer_key)
UNION
-- What is missing on an invoice that does not add up may be for any job of the customers
-- whose jobs it names, also if it is made out to somebody else.
SELECT t.firm, t.customer_key
FROM held_touch t
JOIN invoice_verdict v ON v.invoice_id = t.invoice_id
WHERE NOT v.adds_up
UNION
-- More than the job has room for. A draft credit makes no room, because it may never be
-- posted. The rows behind it touch the job by its number, so rule 7.2 has their money.
SELECT j.firm, j.customer_key
FROM shown_money s
JOIN job_money j ON j.firm = s.firm AND j.job = s.job
WHERE s.amount > 0
  AND j.net_posted + MAX(j.net_draft, 0) + s.amount > j.should_be_billed;

-- Rows with the wrong number of cells or a blank firm: any cell may be a job number,
-- or the name of a customer, and the job may be in any firm.
CREATE TEMP TABLE broken_touch AS
WITH broken_row AS (
    SELECT file, row_no FROM record
    WHERE cells <> headings AND file IN ('invoices', 'lines')
    UNION ALL
    SELECT 'invoices', row_no FROM invoice_checked
    WHERE firm_is_blank AND code <> 'AFTER_CUT_OFF'
    UNION ALL
    SELECT 'lines', row_no FROM line_checked
    WHERE firm_is_blank
),
broken_cell AS (
    SELECT DISTINCT c.value
    FROM broken_row b
    JOIN cell c ON c.file = b.file AND c.row_no = b.row_no
    WHERE c.value <> ''
)
SELECT j.firm, j.job, j.customer_key, 1 AS by_number
FROM broken_cell b
JOIN job_money j ON j.job = b.value
UNION
SELECT j.firm, j.job, j.customer_key, 0
FROM broken_cell b
JOIN job_money j ON j.customer_key = read_name(b.value);


-- ===================================================================
-- Section 6: reasons
-- ===================================================================

-- Lines for a job that is not listed, with the finished jobs that have a similar number.
CREATE TEMP TABLE similar_line AS
SELECT l.line_id, l.amount, l.customer_key AS invoice_customer_key,
       j.firm, j.job, j.customer_key, j.open_amount
FROM live_line l
JOIN similar_job s ON s.firm = l.firm AND s.cell = l.job
JOIN job_money j   ON j.firm = s.firm AND j.job = s.job
WHERE l.place = 'unlisted_jobs' AND l.amount <> 0;

-- The holding reasons. Any of them sends the open amount to check first.
CREATE TEMP TABLE holding_reason AS

-- Rule 6.1: run only with both columns. Anything but a clear answer holds the job.
SELECT firm, job, 'PO_MISSING' AS code
FROM job_money
WHERE billable AND left_to_post > 0
  AND po_required IS NOT NULL AND po_on_file IS NOT NULL
  AND read_yes_no(po_required) IS NOT 0
  AND read_yes_no(po_on_file)  IS NOT 1
UNION
SELECT firm, job, 'SIGNOFF_MISSING'
FROM job_money
WHERE billable AND left_to_post > 0
  AND signed_off IS NOT NULL
  AND read_yes_no(signed_off) IS NOT 1
UNION
SELECT j.firm, j.job, 'CREDITED'
FROM job_money j
JOIN live_line l ON l.firm = j.firm AND l.job = j.job
WHERE j.left_to_post > 0 AND l.type = 'credit' AND l.amount <> 0
UNION
-- Rule 6.1: only a lines file has these two types, so without one the check never runs.
SELECT j.firm, j.job, 'DEPOSIT_NOT_FOUND'
FROM job_money j
JOIN live_line l ON l.firm = j.firm AND l.job = j.job
WHERE j.left_to_post > 0 AND l.type IN ('deposit', 'deposit_applied')
GROUP BY j.firm, j.job
HAVING SUM(l.amount) < 0
UNION
-- Rule 3.8: the job on a void invoice and on each of its lines counts as named.
SELECT j.firm, j.job, 'VOID_NOT_REPLACED'
FROM invoice_verdict v
JOIN invoice_checked c ON c.invoice_id = v.invoice_id
JOIN job_money j       ON j.firm = v.firm AND j.job = c.job
WHERE v.is_void AND j.open_amount > 0
UNION
SELECT j.firm, j.job, 'VOID_NOT_REPLACED'
FROM invoice_verdict v
JOIN invoice_line l ON l.invoice_id = v.invoice_id
JOIN job_money j    ON j.firm = v.firm AND j.job = l.job
WHERE v.is_void AND j.open_amount > 0
UNION
-- A problem that touches the job by its number: always listed.
SELECT firm, job, 'PROBLEM_INVOICE' FROM held_touch
UNION
SELECT firm, job, 'PROBLEM_INVOICE' FROM stray_touch
UNION
SELECT firm, job, 'PROBLEM_INVOICE' FROM broken_touch WHERE by_number
UNION
-- A problem that touches the job through its customer: listed while something is open.
SELECT j.firm, j.job, 'PROBLEM_INVOICE'
FROM broken_touch b
JOIN job_money j ON j.firm = b.firm AND j.job = b.job
WHERE j.open_amount > 0
UNION
SELECT j.firm, j.job, 'PROBLEM_INVOICE'
FROM any_job_of a
JOIN job_money j ON j.firm = a.firm AND j.customer_key = a.customer_key
WHERE j.open_amount > 0
UNION
-- This job is on an invoice to another customer: always listed.
SELECT j.firm, j.job, 'CUSTOMER_DIFFERS'
FROM job_money j
JOIN live_line l ON l.firm = j.firm AND l.job = j.job
WHERE l.place = 'finished_jobs' AND l.amount <> 0
  AND l.customer_key <> j.customer_key
UNION
-- An invoice to this customer names a job of another customer.
SELECT j.firm, j.job, 'CUSTOMER_DIFFERS'
FROM job_money j
JOIN live_line l ON l.firm = j.firm AND l.customer_key = j.customer_key
WHERE j.open_amount > 0
  AND l.place IN ('finished_jobs', 'unfinished_jobs') AND l.amount <> 0
  AND l.job_customer_key <> j.customer_key
UNION
SELECT j.firm, j.job, 'UNLINKED_INVOICE'
FROM job_money j
JOIN live_line l ON l.firm = j.firm AND l.customer_key = j.customer_key
WHERE j.open_amount > 0
  AND l.place = 'no_job_number' AND l.amount <> 0
UNION
-- A line for a job that is not listed, with a number like this one, to any customer.
SELECT firm, job, 'SIMILAR_NUMBER'
FROM similar_line
WHERE open_amount > 0
UNION
SELECT j.firm, j.job, 'BILLED_ELSEWHERE'
FROM job_money j
JOIN job_money other ON other.firm = j.firm AND other.customer_key = j.customer_key
                    AND other.job <> j.job
WHERE j.open_amount > 0
  AND (other.billed_above_price > 0 OR other.draft_above_price > 0);

CREATE INDEX temp.holding_reason_id ON holding_reason (firm, job);

-- Rule 5.3: the whole open amount goes to one bucket.
CREATE TEMP TABLE job_bucket AS
SELECT j.*,
       CASE
           WHEN EXISTS (SELECT 1 FROM holding_reason h
                        WHERE h.firm = j.firm AND h.job = j.job) THEN 'check_first'
           WHEN julianday(s.as_of) - julianday(j.finished) < s.grace_days THEN 'waiting'
           ELSE 'ready'
       END AS bucket
FROM job_money j
CROSS JOIN setting s;

-- The notes. They hold nothing.
CREATE TEMP TABLE note AS
SELECT j.firm, j.job, 'UNLISTED_JOB' AS code
FROM job_money j
JOIN live_line l ON l.firm = j.firm AND l.customer_key = j.customer_key
WHERE j.open_amount > 0
  AND l.place = 'unlisted_jobs' AND l.amount <> 0
UNION
SELECT j.firm, j.job, 'LOOSE_CREDIT'
FROM job_money j
JOIN live_line l ON l.firm = j.firm AND l.customer_key = j.customer_key
WHERE j.billed > 0
  AND l.place IN ('no_job_number', 'unlisted_jobs') AND l.amount < 0
UNION
SELECT firm, job, 'PART_BILLED'
FROM job_money
WHERE billed > 0 AND billed < should_be_billed
UNION
SELECT firm, job, 'IN_DRAFT'
FROM live_line
WHERE place = 'finished_jobs' AND state = 'draft' AND amount <> 0
UNION
SELECT firm, job, 'DATED_LATER'
FROM live_line
WHERE place = 'finished_jobs' AND state = 'draft' AND amount <> 0 AND dated_later
UNION
SELECT firm, job, CASE WHEN billable THEN 'BILLED_ABOVE_PRICE' ELSE 'NO_CHARGE_BILLED' END
FROM job_money
WHERE billed_above_price > 0
UNION
SELECT firm, job, 'DRAFT_ABOVE_PRICE'
FROM job_money
WHERE draft_above_price > 0
UNION
SELECT firm, job, 'ZERO_PRICE'
FROM job_money
WHERE billable AND should_be_billed = 0
UNION
SELECT firm, job, 'WAITING'
FROM job_bucket
WHERE bucket = 'waiting' AND open_amount > 0;


-- ===================================================================
-- Section 7: how much is certain
-- ===================================================================

-- Rule 7.2: what a held-back invoice may be worth, the larger of its totals and its
-- lines, tax included, amounts above zero only. NULL if an amount on it cannot be read.
-- Without a lines file there are no lines to add. A tax cell that cannot be read then makes
-- it NULL too, because it might have been below zero.
CREATE TEMP TABLE held_value AS
WITH row_sum AS (
    SELECT invoice_id,
           -- Tax below zero means that the work is more than the total.
           SUM(MAX(total - MIN(COALESCE(tax, 0), 0), 0)) AS above_zero,
           MAX(total IS NULL
               OR (tax_unread AND NOT (SELECT yes FROM has_lines))) AS unread
    FROM invoice_checked
    WHERE invoice_id IS NOT NULL
    GROUP BY invoice_id
)
SELECT v.invoice_id,
       CASE
           WHEN r.unread OR l.unread THEN NULL
           ELSE MAX(r.above_zero, COALESCE(l.above_zero, 0) + MAX(COALESCE(x.amount, 0), 0))
       END AS amount
FROM invoice_verdict v
JOIN row_sum r       ON r.invoice_id = v.invoice_id
LEFT JOIN line_sum l ON l.invoice_id = v.invoice_id
LEFT JOIN row_tax x  ON x.invoice_id = v.invoice_id
WHERE v.held_code IS NOT NULL;

-- Rule 7.2: everything that might turn out to be for a customer's finished jobs.
-- A NULL amount means it cannot be known.
CREATE TEMP TABLE could_cover AS
WITH held_for AS (
    -- Each held-back invoice once per customer: made out to it, or touching its job by number.
    SELECT v.invoice_id, c.firm, c.customer_key
    FROM held_value v
    JOIN invoice_checked c ON c.invoice_id = v.invoice_id
    UNION
    SELECT invoice_id, firm, customer_key
    FROM held_touch
),
similar_for AS (
    -- Each line once per customer, whether or not the job has anything open. Lines on
    -- invoices to the customer itself are already in the first group below.
    SELECT DISTINCT line_id, firm, customer_key, amount
    FROM similar_line
    WHERE amount > 0 AND customer_key <> invoice_customer_key
),
stray_for AS (
    SELECT DISTINCT row_no, firm, customer_key, amount
    FROM stray_touch
)
SELECT firm, customer_key, amount
FROM live_line
WHERE amount > 0
  AND (place IN ('no_job_number', 'unlisted_jobs')
       OR (place IN ('finished_jobs', 'unfinished_jobs')
           AND job_customer_key <> customer_key))
UNION ALL
SELECT firm, customer_key, amount
FROM similar_for
UNION ALL
SELECT firm, customer_key, billed_above_price + draft_above_price
FROM job_money
UNION ALL
-- The price may have been cut by what was credited.
SELECT j.firm, j.customer_key, -SUM(l.amount)
FROM job_money j
JOIN holding_reason h ON h.firm = j.firm AND h.job = j.job AND h.code = 'CREDITED'
JOIN live_line l      ON l.firm = j.firm AND l.job = j.job AND l.type = 'credit'
GROUP BY j.firm, j.job
UNION ALL
-- The deposit that was taken off but never found.
SELECT j.firm, j.customer_key, -SUM(l.amount)
FROM job_money j
JOIN holding_reason h ON h.firm = j.firm AND h.job = j.job AND h.code = 'DEPOSIT_NOT_FOUND'
JOIN live_line l      ON l.firm = j.firm AND l.job = j.job
                     AND l.type IN ('deposit', 'deposit_applied')
GROUP BY j.firm, j.job
UNION ALL
SELECT f.firm, f.customer_key, v.amount
FROM held_for f
JOIN held_value v ON v.invoice_id = f.invoice_id
UNION ALL
SELECT firm, customer_key, MAX(amount, 0)
FROM stray_for
UNION ALL
SELECT firm, customer_key, NULL
FROM broken_touch;

CREATE TEMP TABLE out_customers AS
WITH open_sum AS (
    SELECT firm, customer_key, SUM(open_amount) AS open_amount               -- rule 7.1
    FROM job_money
    GROUP BY firm, customer_key
),
cover_sum AS (
    SELECT firm, customer_key,
           CASE WHEN MAX(amount IS NULL) THEN NULL ELSE SUM(amount) END AS amount
    FROM could_cover
    GROUP BY firm, customer_key
)
SELECT n.shown AS firm,
       o.customer_key,
       o.open_amount,
       c.amount AS could_cover,
       CASE WHEN c.amount IS NULL THEN 0
            ELSE MAX(0, o.open_amount - c.amount) END AS at_least            -- rule 7.3
FROM open_sum o
JOIN cover_sum c ON c.firm = o.firm AND c.customer_key = o.customer_key
JOIN firm_name n ON n.firm = o.firm
WHERE o.open_amount > 0
  AND (c.amount > 0 OR c.amount IS NULL);                                    -- rule 7.4


-- ===================================================================
-- Results for the jobs and the rows
-- ===================================================================

CREATE TEMP TABLE out_jobs AS
SELECT n.shown AS firm, j.job, j.should_be_billed, j.net_posted, j.billed, j.in_draft,
       CASE WHEN j.bucket = 'waiting'     THEN j.open_amount ELSE 0 END AS waiting,
       CASE WHEN j.bucket = 'check_first' THEN j.open_amount ELSE 0 END AS check_first,
       CASE WHEN j.bucket = 'ready'       THEN j.open_amount ELSE 0 END AS ready,
       j.billed_above_price,
       j.draft_above_price
FROM job_bucket j
JOIN firm_name n ON n.firm = j.firm;

CREATE TEMP TABLE out_reasons AS
WITH reason AS (
    SELECT firm, job, code FROM holding_reason
    UNION
    SELECT firm, job, code FROM note
)
SELECT n.shown AS firm, r.job, r.code
FROM reason r
JOIN firm_name n ON n.firm = r.firm;

CREATE TEMP TABLE out_not_used AS
SELECT file, row_no, result
FROM row_result
WHERE result IN ('duplicate', 'problem');


-- ===================================================================
-- Section 8: control totals
-- ===================================================================

-- Rule 8.1. The first figure comes straight from the file, the others from the results.
CREATE TEMP TABLE out_invoice_money AS
WITH file_total AS (
    SELECT read_cents(value) AS total
    FROM named_cell
    WHERE file = 'invoices' AND name = 'total'
),
posted AS (
    SELECT place, SUM(amount) AS amount
    FROM live_line
    WHERE state = 'posted'
    GROUP BY place
),
whole_row AS (
    SELECT CASE WHEN r.result <> 'used'  THEN r.result
                WHEN c.status = 'void'   THEN 'void'
                ELSE l.state END AS place,
           SUM(c.total) AS amount
    FROM invoice_checked c
    JOIN row_result r        ON r.file = 'invoices' AND r.row_no = c.row_no
    LEFT JOIN live_invoice l ON l.invoice_id = c.invoice_id
    GROUP BY 1
)
SELECT
    COALESCE((SELECT SUM(total) FROM file_total), 0)                            AS read,
    COALESCE((SELECT amount FROM posted WHERE place = 'finished_jobs'), 0)      AS finished_jobs,
    COALESCE((SELECT amount FROM posted WHERE place = 'unfinished_jobs'), 0)    AS unfinished_jobs,
    COALESCE((SELECT amount FROM posted WHERE place = 'unlisted_jobs'), 0)      AS unlisted_jobs,
    COALESCE((SELECT amount FROM posted WHERE place = 'no_job_number'), 0)      AS no_job_number,
    COALESCE((SELECT amount FROM posted WHERE place = 'tax'), 0)                AS tax,
    COALESCE((SELECT amount FROM whole_row WHERE place = 'draft'), 0)           AS draft,
    COALESCE((SELECT amount FROM whole_row WHERE place = 'void'), 0)            AS void,
    COALESCE((SELECT amount FROM whole_row WHERE place = 'problem'), 0)         AS problem,
    COALESCE((SELECT amount FROM whole_row WHERE place = 'duplicate'), 0)       AS duplicate,
    COALESCE((SELECT amount FROM whole_row WHERE place = 'after_cut_off'), 0)   AS after_cut_off,
    (SELECT COUNT(*) FROM file_total WHERE total IS NULL)
      + (SELECT COUNT(*) FROM record
         WHERE file = 'invoices' AND cells <> headings)                         AS unreadable_rows;

-- Rule 8.2
CREATE TEMP TABLE out_rows AS
SELECT f.file,
       (SELECT COUNT(*) FROM record r WHERE r.file = f.file) AS read,
       (SELECT COUNT(*) FROM row_result r
        WHERE r.file = f.file AND r.result = 'used')          AS used,
       (SELECT COUNT(*) FROM row_result r
        WHERE r.file = f.file AND r.result = 'duplicate')     AS duplicates,
       (SELECT COUNT(*) FROM row_result r
        WHERE r.file = f.file AND r.result = 'problem')       AS problems,
       (SELECT COUNT(*) FROM row_result r
        WHERE r.file = f.file AND r.result = 'after_cut_off') AS after_cut_off
FROM (SELECT DISTINCT file FROM heading) f;

-- This table must stay empty.
CREATE TEMP TABLE out_control_failure AS
SELECT 'invoice money' AS what
FROM out_invoice_money
WHERE read <> finished_jobs + unfinished_jobs + unlisted_jobs + no_job_number + tax
              + draft + void + problem + duplicate + after_cut_off
UNION ALL
SELECT 'rows in ' || file
FROM out_rows
WHERE read <> used + duplicates + problems + after_cut_off;
