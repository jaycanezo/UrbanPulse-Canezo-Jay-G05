# Urban Pulse — Crowdsourced Civic Infrastructure Prioritization Platform

Urban Pulse is a full-stack Django and PostgreSQL (Supabase) web application connecting urban residents with Local Government Units (LGUs) to report neighborhood infrastructure hazards, prioritize urgent repairs via community "Power-Up" voting, and track transparent dispatch resolutions.

## Tech Stack
- **Backend & Frontend:** Full-Stack Django 6.1 (Django Templates + CSS)
- **Database & Cloud Media:** PostgreSQL (Supabase) via `psycopg` & `dj-database-url`, plus Supabase Storage (`urbanpulse/storage.py`) for `profile_photo` and `report_attachment` uploads

## Local Setup

1. **Create and activate a virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
2. **Install dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```
3. **Configure environment variables:**
   Copy `.env.example` to `.env` and fill in your values (never commit `.env`):
   ```env
   SECRET_KEY=your-django-secret-key
   DEBUG=True
   ALLOWED_HOSTS=127.0.0.1,localhost
   DATABASE_URL=postgresql://postgres.[PROJECT-REF]:[PASSWORD]@aws-1-ap-northeast-1.pooler.supabase.com:5432/postgres
   SUPABASE_URL=https://[PROJECT-REF].supabase.co
   SUPABASE_KEY=your-supabase-service-role-or-secret-key
   SUPABASE_STORAGE_BUCKET=urbanpulse-media
   ```
4. **Configure Supabase Storage Bucket (Cloud Media):**
   - In the Supabase Dashboard, go to **Storage → New bucket**, name it `urbanpulse-media` (matching `SUPABASE_STORAGE_BUCKET`), and toggle **Public bucket** ON so profile photos and hazard attachments render in the browser.
   - Paste your project URL into `SUPABASE_URL` and your server-side **service_role / secret** key (from **Project Settings → API Keys**) into `SUPABASE_KEY` in `.env` (never commit `.env`).
   - To migrate any existing local files from `media/` into Supabase Storage, run:
     ```powershell
     py manage.py migrate_media_to_supabase --dry-run
     py manage.py migrate_media_to_supabase
     ```
   *(If `SUPABASE_URL` or `SUPABASE_KEY` is left blank, Django safely falls back to local `FileSystemStorage`.)*
5. **Apply migrations and run the development server:**
   ```powershell
   py manage.py migrate
   py manage.py createsuperuser
   py manage.py runserver
   ```
   *(If testing custom `404` / `500` error pages locally with `DEBUG=False` in `.env`, run `py manage.py runserver --insecure` so static stylesheets continue serving.)*

## Running Automated Tests

Run the full Django test suite:
```powershell
python manage.py test
```

Run tests for a specific app:
```powershell
python manage.py test reports
python manage.py test accounts dashboard
```

> **Note on Supabase test databases:** Running `python manage.py test` against Supabase attempts to `CREATE DATABASE test_postgres`, which requires superuser DB privileges that managed Supabase poolers restrict. If your Supabase user cannot create a temporary test database, pass a local PostgreSQL test database or run `manage.py test` with a dedicated test `DATABASE_URL` in `.env`.

## Git Branching Workflow
- `main`: Stable production-ready releases only (no direct commits)
- `develop`: Integration branch
- Work branches from `develop`: `fix/*`, `hardening/*`, `test/*`, `feature/*`
