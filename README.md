# Week2Score – PDF to practice exams

Upload assignment solution PDFs (or a ZIP of a whole course). Week2Score reads the
questions, options, marked answers, explanations, figures and tables, lets you check and
fix what it found, then gives you practice sessions and timed exams with the answers kept
on the server until you commit.

Week2Score is an independent study tool. It is not affiliated with or endorsed by
NPTEL, the IITs or SWAYAM.

---

## What it does

| Area | Details |
|---|---|
| Upload | Single PDFs, several PDFs, ZIPs (nested folders fine). `__MACOSX`, `._*`, hidden files and nested ZIPs are skipped. Upload progress + processing progress. |
| Reading PDFs | Red-marked options; `Answer:` / `Answer.` / `Correct answer:` / `Accepted answer is …` lines; letter lists (`A and D`, `A, B, and C`); numeric answers and ranges (`1.47 to 1.48`); green explanations (or `Explanation:` text); embedded images; tables drawn with text become figures; superscripts kept (`2^12`). Numbering as `1.`, `1)`, `Q1`, `Q.1`, `Question 1:` with no fixed question count. |
| Checking | Every question gets a status: Verified, Needs review, Missing answer, Unsupported format, Extraction failed. Edit text, options, answer key, type, explanation; exclude; reorder; compare with the original PDF page. Questions without an answer are held back until fixed. |
| Practice | Instant checking (one check per question per attempt), explanations and figures after answering, mark for review, bookmarks, previous/next, answer-sheet navigator, resume after refresh. |
| Exam | No feedback until submit, optional timer with automatic submission (enforced on the server), review of unanswered/marked before submitting. |
| Shuffling | Fisher-Yates with a cryptographic RNG, new order per attempt, fixed within an attempt. "All/None of the above" stays in place; "Both A and C" is rewritten to the shuffled letters; options that refer to others in ways that can't be rewritten keep the original order. Answers are checked by stable option IDs. |
| Results | Total, attempted, correct, incorrect, unanswered, accuracy (of attempted), score (of all), time, per assignment. Retry incorrect / skipped / marked / everything. History across attempts. |
| Security | Answer key never sent before evaluation, anonymous per-browser ownership (other visitors get 404), CSRF tokens, strict Content-Security-Policy, rate limits, ZIP-bomb and path-traversal protection, encrypted/corrupt PDF handling, page/size/file limits, original PDFs deleted after reading, automatic expiry. |

## Project layout

```
app/
  __init__.py          app factory, error handling, health check, cleanup
  config.py            settings from environment variables
  models.py            database tables
  api.py               JSON REST API (/api/...)
  views.py             HTML pages
  security.py          owner id, CSRF, rate limiting, security headers
  processing/          the PDF engine (ported from the Colab notebook)
    archive.py         safe ZIP/PDF intake
    reader.py          PyMuPDF line reader (text, colour, position)
    parser.py          questions, options, answers, explanations, figures
    references.py      "All of the above" / "Both A and C" handling
    pipeline.py        one PDF -> structured questions + statuses
  services/
    processing.py      upload job (background thread) -> database
    quiz.py            attempts, shuffling, evaluation, results
    review.py          verification screen data and edits
  templates/  static/  pages, one CSS file, small vanilla JS per page
tests/                 pytest suite (generates its own test PDFs)
wsgi.py  gunicorn.conf.py  render.yaml  Dockerfile  requirements*.txt
```

### Where the notebook code went

| Notebook cell | Now |
|---|---|
| 2a `natural_key`, `is_junk`, `find_pdfs` | `processing/archive.py` (plus safe extraction) |
| 3a line reader, colour classes, header removal | `processing/reader.py` |
| 3b question split, labelled/unlabelled options, stray "O" fix | `processing/parser.py` (adds `Q1` numbering, gap detection) |
| 3c answer detection, numeric ranges, fuzzy matching | `processing/parser.py` (adds letter lists, `Answer.`, conflict warnings) |
| 3d explanations, tables, figures, embedded images, `reveals_answer` | `processing/parser.py` (figures stored as PNG in the database) |
| 4 manual `CORRECTIONS` | review screen (edits saved per question); `apply_corrections` kept |
| 5 build `questions.json` | `processing/pipeline.py` + `services/processing.py` |
| 6 review against PDF pages | review screen "Compare with PDF page" |
| 7 practice app | quiz screen, practice and exam modes |

---

## Run it on your Mac

Open **Terminal** and run these one at a time.

```bash
cd ~/Projects/pdf-practice-platform
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
python wsgi.py
```

Open http://127.0.0.1:5000 in your browser. Press `Ctrl+C` in Terminal to stop.
Data is stored in `instance/app.db` (SQLite). Next time you only need:

```bash
cd ~/Projects/pdf-practice-platform && source .venv/bin/activate && python wsgi.py
```

### Tests

```bash
pytest                                   # whole suite, uses generated PDFs
SAMPLES_DIR=~/path/to/samples pytest     # also checks real course PDFs (see tests/test_real_samples.py)
```

The real-sample test expects `mca.zip` and an `acn/` folder of PDFs inside `SAMPLES_DIR`.
Course PDFs are copyrighted, so they are excluded from Git by `.gitignore`.

---

## Put it on GitHub

1. Create an empty repository on https://github.com/new (for example `pdf-practice-platform`).
   Don't add a README or licence there.
2. In Terminal:

```bash
cd ~/Projects/pdf-practice-platform
git remote add origin https://github.com/YOUR-USERNAME/pdf-practice-platform.git
git push -u origin main
```

GitHub Actions runs the test suite on every push (`.github/workflows/tests.yml`).

## Deploy on Render (public HTTPS URL)

1. Create a free PostgreSQL database at https://neon.tech (region close to your users, e.g.
   AWS Asia Pacific (Singapore)) and copy its connection string (`postgresql://…?sslmode=require`,
   connection pooling off). Neon's free databases do not expire.
2. Sign in at https://render.com with your GitHub account (a private repository works; grant Render access to it).
3. **New → Blueprint**, pick the repository. Render reads `render.yaml` and creates a Python web
   service (Singapore region) running `gunicorn wsgi:app` with a random `SECRET_KEY`. It asks for
   `DATABASE_URL`: paste the Neon connection string.
4. Press **Apply**. The first build takes a few minutes. Your site is at
   `https://week2score-XXXX.onrender.com` (shown on the service page).
5. Check `https://…onrender.com/healthz` returns `{"status": "ok"}`.

Every `git push` to `main` redeploys automatically.

### Free plan limits to know about

- A free web service sleeps after 15 minutes without visitors; the next visit takes about a minute to wake it.
- The database is external (Neon) because a free Render PostgreSQL database expires 30 days after creation. Neon's free plan has a storage cap (check your Neon dashboard); figures and page previews are stored in the database, and expired uploads are deleted automatically after `UPLOAD_RETENTION_DAYS`.
- Free web services have no persistent disk. That's fine: the app keeps everything (including figure images) in the database and only uses temporary files while reading an upload.

### Settings (environment variables)

All are optional except `SECRET_KEY` and `DATABASE_URL` in production. See `.env.example` for the full list.

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | random per start | Signs the session cookie. Must be fixed in production. |
| `DATABASE_URL` | SQLite file | PostgreSQL URL (`postgres://` and `postgresql://` both work). |
| `SESSION_COOKIE_SECURE`, `TRUST_PROXY` | `0` | Set to `1` behind HTTPS/a proxy (done in `render.yaml`). |
| `MAX_UPLOAD_MB` | 60 | Total upload size per request. |
| `MAX_PDFS_PER_UPLOAD`, `MAX_PAGES_PER_PDF`, `MAX_TOTAL_PAGES` | 40, 80, 600 | Processing limits. |
| `MAX_ZIP_UNCOMPRESSED_MB`, `MAX_COMPRESSION_RATIO`, `MAX_ZIP_MEMBERS` | 250, 120, 500 | ZIP bomb protection. |
| `UPLOAD_RETENTION_DAYS` | 30 | Uploads, attempts and bookmarks are deleted after this. |
| `RATE_UPLOADS_PER_HOUR`, `RATE_API_PER_MINUTE` | 12, 240 | Per-IP limits. |
| `NUMERIC_ABS_TOLERANCE`, `NUMERIC_REL_TOLERANCE` | 1e-9, 0 | Extra tolerance around a numeric answer's range. |

## Maintenance

- **Cleanup** of expired uploads runs automatically (at most every 10 minutes while the site gets traffic). Run it manually with `flask --app wsgi cleanup`.
- **Database schema**: tables are created automatically on start (`db.create_all()`). It adds new tables but does not change existing ones. If you later change a column, either reset the database (fine on the free plan) or add Flask-Migrate (`pip install Flask-Migrate`, `flask db init`, `flask db migrate`, `flask db upgrade`).
- **Backups**: Neon keeps a short restore history; for your own copy export with `pg_dump "$DATABASE_URL" > backup.sql`.
- **Logs**: Render service → Logs. Errors are logged without request bodies or answer data.
- **Scaling**: rate limits and the background processing thread live in each worker process. On a single instance this is fine; for several instances, move rate limiting to Redis and processing to a job queue.
- **Renaming the app**: change `APP_NAME` in `app/__init__.py` and the service name in `render.yaml`.

## Known limits

- Scanned PDFs (photos of pages, no selectable text) are reported as unsupported. OCR can be added as another reader in `app/processing/reader.py` without touching the parser.
- PDFs that mark answers in ways not listed above will show up as "Missing answer" on the review screen, where the answer can be set by hand.
- Uploads are tied to one browser (no accounts yet). `owner_id` on every table is where user accounts would attach.
