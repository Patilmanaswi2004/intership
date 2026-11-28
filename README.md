# CareerBridge - student internship and fresher-job finder

Django 5.2 + Bootstrap 5. **Flat project: every file sits in this one folder, no sub-folders.**
Roles: students, companies, admins. Core idea: *eligibility first, then transparent skill matching,
skill-gap analysis and application tracking.*

> **Read this first - verification status.** The code was written and statically checked
> (syntax, undefined names, unused imports, template tag balance, URL names, template files) in an
> environment that could not install Django, so **it has not been executed**. A 45-test suite is included.
> Run `python manage.py test` before anything else. If a test fails, that is a bug in my work - send me the output.
> MySQL/PostgreSQL paths are untested (SQLite is the default).

## 1. Run it locally (5 minutes)

Needs Python 3.10+.

```bash
python -m venv venv
venv\Scripts\activate            # Windows      (Mac/Linux: source venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env           # Mac/Linux: cp .env.example .env   (DEBUG=1 is already set)
python manage.py test            # should print OK
python setup_db.py               # creates the database (NOT plain "manage.py migrate", see section 6)
python manage.py createsuperuser # your admin account (log in on the site with its username or email)
python seed_demo.py              # optional: 14 clearly-labelled DEMO listings + 2 demo accounts
python manage.py runserver
```
Open http://127.0.0.1:8000 . Admin panel: log in, then use **Admin panel** in the menu
(approve companies/listings, reports, users). The Django admin at `/django-admin/` is for adding
**external** listings (source type "external" + official URL).

## 2. Deploy

Production checklist (all of these matter):
1. `DEBUG=0`, a long random `SECRET_KEY`, `ALLOWED_HOSTS=yourdomain.com`,
   `CSRF_TRUSTED_ORIGINS=https://yourdomain.com`, `FORCE_HTTPS=1`, a non-obvious `ADMIN_URL`.
2. Use a real database (`DB_ENGINE=mysql`) or a persistent disk for SQLite. Put `MEDIA_ROOT` (resumes) on persistent storage.
   Free hosts with ephemeral disks **will delete your SQLite file and every resume on each deploy.**
3. Build: `./build.sh`  (installs, collects static files, creates tables). Start: `gunicorn wsgi:application`.
4. Do **not** run `seed_demo.py` on a public site, or delete the demo users/listings afterwards.
5. Set a request-size limit at the proxy (e.g. nginx `client_max_body_size 3m`) - Django checks the 2 MB resume limit only after upload.

| Platform | How |
|---|---|
| Render / Railway | Build command `./build.sh`, start command `gunicorn wsgi:application`, add the env vars above. Add a disk or a managed DB. |
| Heroku-style | `Procfile` is included (release step creates tables). |
| Docker | `docker build -t careerbridge .` then `docker run -p 8000:8000 -v cb-data:/data -e SECRET_KEY=... -e ALLOWED_HOSTS=localhost careerbridge` |
| VPS | gunicorn behind nginx with HTTPS (Let's Encrypt); run `python setup_db.py` after each update. |

Supabase / PostgreSQL: set `DB_ENGINE=postgres` plus the DB_* values from Supabase > Project Settings > Database (see `.env.example`); SSL is on automatically. Supabase only hosts the database here - resumes are still stored in `MEDIA_ROOT`, so that needs persistent disk too. Untested by me.

Connection test: `python check_supabase.py` pings your Supabase URL with the publishable key and tests the database login.
IMPORTANT: Django tables live in Supabase's `public` schema; enable Row Level Security on all of them (SQL in the chat notes: `alter table public.<name> enable row level security`) or anyone holding the publishable key can read them through the Data API.

MySQL: create an empty database with `utf8mb4`, set `DB_ENGINE=mysql DB_NAME DB_USER DB_PASSWORD DB_HOST DB_PORT`
(MySQL 8+/MariaDB 10.5+). PyMySQL is used, so no C compiler is needed.

## 3. What is built (mapped to your requirements)

| Requirement | Status |
|---|---|
| Student registration/login, profile, education, skills, resume upload, preferred location | Done |
| Internship + job listings, structured requirements, search and filters (title, skill, company, location, category, type, work mode, qualification, pay, freshers-only) | Done |
| Skill-based recommendations, **match %**, **skill gap analysis**, fresher-friendly filter | Done (see section 4) |
| Apply, duplicate-application prevention, application tracking with status history | Done |
| Applying on an external site, then tracking it here | Done ("I applied - track it") |
| Saved jobs, deadline alerts (7-day list on dashboard), in-site notifications | Done |
| Company module: register, profile, post, edit, close, view applicants, download resumes, update status | Done |
| Admin: verify companies, approve/reject/remove listings, expire old listings, reports, users, statistics | Done |
| Verified badge, DEMO badge, EXTERNAL badge | Done - the badge shows only what was really checked |
| Fake-listing defences: admin review, company verification hints (free-mail / domain mismatch), fee/WhatsApp/Telegram text blocked, user reports | Done |
| TF-IDF + cosine similarity | Done (pure Python, used as ranking tie-breaker) |
| Resume analyzer, chatbot, aptitude tests, email/WhatsApp alerts, mobile app, multilingual | **Not built** - deliberately out of MVP |
| Password-reset by email, email verification | **Not built** - needs an email provider. Add before real launch. |

## 4. How matching works (be able to explain this)

1. **Eligibility (mandatory, checked first):** qualification allowed? experience >= minimum? deadline open? A failure marks the listing *Not eligible*; skills cannot override it.
2. **Skill match %** = matched required skills / required skills x 100.
3. **Overall score** = 0.60 x skill + 0.20 x qualification + 0.10 x location + 0.10 x experience. The weights are design choices, not scientific values - tune them with real test profiles.
4. **Ranking:** eligible first, then score, then TF-IDF cosine similarity between profile text and listing text, then newest.
5. **Skill gap:** among the 30 best eligible listings, how often each missing skill is requested.
Short forms (JS, py, ReactJS, postgres...) are normalised to one canonical skill.

## 5. Security built in

CSRF on every form; POST-only logout and state changes; every object lookup scoped to its owner (no IDOR);
private resumes served only through a permission-checked view (owner, the company that received the application, staff);
resume extension + size + file-signature check, random stored names; Django password hashing + 10-char/common/numeric password rules;
login throttle (5 failures / 15 min per IP+username); safe `next` redirects; http/https-only external links with `rel=noopener noreferrer nofollow`;
CSP, X-Frame-Options DENY, nosniff, Referrer-Policy, Permissions-Policy, no-store caching on logged-in pages; HTTPS/HSTS/secure cookies when `FORCE_HTTPS=1`;
auto-escaped templates; ORM only (no raw SQL); contact-form honeypot + rate limit; verified companies drop back to pending if they change name/website.

**You still must:** use HTTPS, back up the database and `MEDIA_ROOT`, keep dependencies updated, consider antivirus scanning of uploads (ClamAV),
add email verification/password reset, use a shared cache (Redis) if you run several workers (the login throttle uses Django's cache; the default cache is per-process),
and review the Privacy page with a legal professional.
Run `python manage.py check --deploy` with production env vars set and fix what it reports.

## 6. Honest limitations of the flat layout

- Tables are created by `setup_db.py` (Django "syncdb" mode). It **creates missing tables but never alters existing ones**.
  If you change `models.py` later, either recreate the database (development) or run `python manage.py makemigrations careers`
  (this creates a `migrations/` folder), use `migrate --fake-initial` once, and carry on with normal migrations.
- Do not run plain `python manage.py migrate` on a fresh database - it skips the CareerBridge tables. Use `python setup_db.py`.
- The folder is exposed to Python as the package `careers` by a small shim at the top of `settings.py`. Do not delete it.
- For a long-lived product, move to the standard Django layout (project package + app package).

## 7. The part no code can fix

A job portal with no genuine, fresh listings is dead. Decide **who supplies listings** (company self-service, college placement cell, curated external links to
official career pages) and **who verifies them** before you demo. Never present sample data as real - the DEMO badge exists for that reason.
