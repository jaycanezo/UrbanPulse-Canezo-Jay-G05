# Urban Pulse — Crowdsourced Civic Infrastructure Prioritization Platform

Urban Pulse is a full-stack Django and PostgreSQL (Supabase) web application connecting urban residents with Local Government Units (LGUs) to report neighborhood infrastructure hazards, prioritize urgent repairs via community "Power-Up" voting, and track transparent dispatch resolutions.

## Tech Stack
- **Backend & Frontend:** Full-Stack Django 6.1 (Django Templates + Vanilla CSS/JS)
- **Database & Cloud Media:** PostgreSQL (Supabase) via `psycopg` & `dj-database-url`, plus Supabase Storage (`urbanpulse/storage.py`) for `profile_photo` and `report_attachment` uploads
- **Production Hosting & Serving:** Render Web Service, Gunicorn WSGI server, and WhiteNoise compressed static file serving

## Live Deployment
- **Deployment Link:** *(To be updated immediately after Render Web Service creation)*
- **GitHub Repository:** https://github.com/jaycanezo/UrbanPulse-Ca-ezo-Jay-G05

## Test Accounts per Role (Demo Credentials Only)
Run `python manage.py seed_demo_data` once against the hosted database to create idempotent demo accounts and realistic Cebu City sample reports:

| Role / Department | Username | Email | Test Password |
| :--- | :--- | :--- | :--- |
| **Citizen (Resident)** | `citizen_demo` | `citizen.demo@urbanpulse.ph` | `UrbanPulse@2026` |
| **LGU Admin (Citywide / All Departments)** | `lgu_admin` | `admin@urbanpulse.ph` | `UrbanPulse@2026` |
| **LGU Staff — DEPW** (Roads, Sidewalks, Drainage) | `staff_depw` | `depw@cebucity.gov.ph` | `UrbanPulse@2026` |
| **LGU Staff — DPS** (Streetlights, Open Manholes) | `staff_dps` | `dps@cebucity.gov.ph` | `UrbanPulse@2026` |
| **LGU Staff — CCTO** (Traffic Signals) | `staff_ccto` | `ccto@cebucity.gov.ph` | `UrbanPulse@2026` |
| **LGU Staff — CCENRO** (Fallen Trees, Garbage) | `staff_ccenro` | `ccenro@cebucity.gov.ph` | `UrbanPulse@2026` |

## Deployment Steps (Render + Supabase)
1. **Configure Supabase PostgreSQL & Storage:**
   - Provision a hosted PostgreSQL database on Supabase and copy the Session Pooler `DATABASE_URL`.
   - In **Supabase → Storage → New bucket**, create a public bucket named `urbanpulse-media` and copy the Project URL (`SUPABASE_URL`) and server-side API secret key (`SUPABASE_KEY`).
2. **Merge Production Code into `main`:**
   - Merge feature branches (`feature/*`) and deployment configuration (`deploy/production-settings`) into `develop` via Pull Requests, then merge `develop` into `main`.
3. **Create a Render Web Service:**
   - Connect the public GitHub repository on [Render](https://render.com), select the **`main`** branch, **Python** runtime, and **Free** plan.
   - **Build Command:**
     ```bash
     pip install -r requirements.txt && python manage.py collectstatic --no-input && python manage.py migrate --no-input
     ```
   - **Start Command:**
     ```bash
     gunicorn urbanpulse.wsgi:application --bind 0.0.0.0:$PORT --workers 2 --timeout 120
     ```
4. **Set Production Environment Variables on Render:**
   - `PYTHON_VERSION` = `3.13.5`
   - `DEBUG` = `False`
   - `SECRET_KEY` = *(strong randomly generated Django secret key)*
   - `ALLOWED_HOSTS` = `<your-app>.onrender.com` *(Render's `RENDER_EXTERNAL_HOSTNAME` is also added automatically)*
   - `CSRF_TRUSTED_ORIGINS` = `https://<your-app>.onrender.com`
   - `DATABASE_URL` = *(Supabase PostgreSQL Session Pooler URI)*
   - `SUPABASE_URL` = `https://<project-ref>.supabase.co`
   - `SUPABASE_KEY` = *(Supabase secret / `service_role` key)*
   - `SUPABASE_STORAGE_BUCKET` = `urbanpulse-media`
5. **Seed Demo Accounts & Verify Live:**
   - Run `python manage.py seed_demo_data` once (locally against the same Supabase `DATABASE_URL` or via Render Shell) to create test accounts and sample Cebu City reports.
   - Verify HTTPS access in an incognito window: login, citizen hazard reporting, Power-Up voting, department-scoped dispatch queue & rerouting, LGU analytics dashboard, static CSS via WhiteNoise, cloud media uploads to Supabase Storage, and custom `404` page on invalid URLs.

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
