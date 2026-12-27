# AIU Gym Membership System — 4.1

Live demo: https://aiu-gym-membership-system.vercel.app/

Independent student software project inspired by Albukhary International University's gym registration workflow. **Not an official university service.** No real payments, personal documents, or real student information should be used. University branding is subject to permission before public release.

## Features
- Django authentication and role-based student, Finance, Student Affairs and administrator access.
- **Admin Dashboard** (`/manage/`) for non-technical administrators: approve payments and applications, manage students, memberships and staff, give new passwords, change the fee, write a message to students, download payments and see the history.
- Monthly demo payment (RM10 by default, changed in Settings) with private receipt upload, rejection and resubmission.
- "Forgot your password?" on the login page sends a request to the administrator, who checks the person and gives a new password.
- Membership renewal after a card expires or is cancelled.
- Two-stage review and student corrections without paying again after Finance approval.
- Progress tracking, active/expired membership, digital membership card, QR verification and downloadable PDF.
- Responsive-oriented light/dark UI, password visibility controls and a local rule-based conversational FAQ assistant (not generative AI).

## Architecture
```mermaid
flowchart TD
    Browser["Browser / Django Templates"] --> Django["Django Views and Role Checks"]
    Django --> DB[("SQLite Local / PostgreSQL Cloud")]
    Django --> QR["QR Verification and PDF Generation"]
    Django --> Assistant["Gym Assistant"]
    DB --> Receipt["Private Payment Receipts"]
```
Receipts are stored as binary fields in the database with a 2 MB limit, not in the web server filesystem. Receipt downloads are authorized server-side. Signature checks are not malware scanning; use harmless demo files only. Do not publish staff or admin credentials.

## Local setup (Windows PowerShell)
```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
```
Replace the placeholder SECRET_KEY in `.env` with a new private random value. For local development only, use DEBUG=True and local allowed hosts. Then:
```powershell
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py check
python manage.py test
python manage.py createsuperuser
python manage.py runserver
```
Open http://127.0.0.1:8000/. Log in with the superuser account to open the Admin Dashboard. Use **Staff** to create Finance and Student Affairs accounts, and **Students** to manage student accounts. Django's technical admin stays at `/admin/` for developers.

## Vercel + Neon deployment
The live demo runs on Vercel with a Neon PostgreSQL database. It is a student demonstration, not a production-certified service. The Python version is pinned in `.python-version`.

Each live deployment runs `vercel_build.py` first (see `vercel.json`). It applies new database migrations, and stops the deployment if they fail, so the previous version stays online. Preview deployments do not change the database. Never upload your local SQLite database to GitHub.

Set private environment variables in Vercel: SECRET_KEY (new), DATABASE_URL (Neon, SSL required), DEBUG=False, ALLOWED_HOSTS (exact deployment hostname), CSRF_TRUSTED_ORIGINS (exact HTTPS origin), REQUIRE_RECEIPT=True, EMAIL_BACKEND=django.core.mail.backends.dummy.EmailBackend (avoid personal data in logs). Do not copy your local `.env` to GitHub. Use a separately scoped test database if running tests against PostgreSQL. Use an environment-specific secret; no public demo administrator credentials. Before allowing public write access, add abuse controls and storage quotas, verify uploads, HTTPS, cross-role authorization, expiry and QR verification from the public URL, and check hosting limits.

Docs: https://vercel.com/changelog/zero-configuration-django-support ; https://vercel.com/docs/functions/runtimes/python ; https://neon.com/docs/introduction

## Verification status

Version 4.0 passes 63 automated tests on SQLite and PostgreSQL. They cover role access, the full application workflow, every Admin Dashboard action, renewal, emails and settings.

Real email delivery, live QR verification with a phone, upload abuse protection and university branding permission remain pending. The Gym Assistant is rule-based, not generative AI. This project is not an official university service or a production-certified system.
