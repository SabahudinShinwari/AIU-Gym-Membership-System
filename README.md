# AIU Gym Membership System — 3.1 portfolio preview

Independent student software project inspired by Albukhary International University's gym registration workflow. **Not an official university service.** No real payments, personal documents, or real student information should be used. University branding is subject to permission before public release.

## Features
- Django authentication and role-based student, Finance, Student Affairs and administrator access.
- Monthly RM10 demo payment with private receipt upload, rejection and resubmission.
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
Open http://127.0.0.1:8000/. Register a fictional student and use Django admin to assign separate staff accounts to Finance and Student Affairs groups. Do not grant them superuser or Django admin access.

## Vercel + Neon deployment plan
This is a proposed configuration, not a deployed or production-certified service. Vercel supports Django detection from manage.py and WSGI_APPLICATION. The Python version is pinned in `.python-version`; the existing Django settings support DATABASE_URL and STATIC_ROOT. Use a **new empty Neon PostgreSQL database** for fictional data only. Apply migrations to that database from a separate shell before first launch. Never migrate your local SQLite database or upload it to GitHub.

Set private environment variables in Vercel: SECRET_KEY (new), DATABASE_URL (Neon, SSL required), DEBUG=False, ALLOWED_HOSTS (exact deployment hostname), CSRF_TRUSTED_ORIGINS (exact HTTPS origin), REQUIRE_RECEIPT=True, EMAIL_BACKEND=django.core.mail.backends.dummy.EmailBackend (avoid personal data in logs). Do not copy your local `.env` to GitHub. Use a separately scoped test database if running tests against PostgreSQL. Use an environment-specific secret; no public demo administrator credentials. Before allowing public write access, add abuse controls and storage quotas, verify uploads, HTTPS, cross-role authorization, expiry and QR verification from the public URL, and check hosting limits. Consider a read-only demo for public visitors.

Docs: https://vercel.com/changelog/zero-configuration-django-support ; https://vercel.com/docs/functions/runtimes/python ; https://neon.com/docs/introduction

## Verification status

Version 3.1 passed all 38 automated tests locally. The core membership workflow was manually tested, including payment rejection, resubmission, Finance approval, Student Affairs review, student corrections, membership activation and PDF generation.

Cloud deployment, mobile verification, live QR verification, upload abuse protection and university branding permission remain pending. The Gym Assistant is rule-based, not generative AI. This project is not an official university service or a production-certified system.
