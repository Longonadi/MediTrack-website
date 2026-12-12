# MediTrack

Pharmacy and patent-medicine-vendor operations: products, batches and expiry, purchasing, a
point of sale that issues stock first-expiry-first-out, prescription controls, returns, reports
with Excel and PDF export, and an audit log. Built with Django.

Design standard: `unvibe.md` (mandatory, see `CLAUDE.md`). Project docs live in `docs/`:

- `docs/DESIGN_SYSTEM.md`: tokens, fonts, contrast ratios, components, screen concepts
- `docs/ARCHITECTURE.md`: structure, data model, permissions, tenancy, security, testing
- `docs/ROADMAP.md`: phases and what comes after the MVP
- `docs/REGULATORY_NOTES.md`: what must be validated by a qualified Nigerian pharmacist
- `docs/PROGRESS.md`: what was built and tested in each phase

## Run it locally (Windows PowerShell)

```powershell
python -m venv .venv
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

```powershell
Copy-Item .env.example .env
```

Set `DJANGO_SECRET_KEY` in `.env` (any long random string; the example file shows how to make one), then:

```powershell
.\.venv\Scripts\python.exe manage.py migrate
```

```powershell
.\.venv\Scripts\python.exe manage.py seed_demo
```

```powershell
.\.venv\Scripts\python.exe manage.py runserver
```

Open http://127.0.0.1:8000. `seed_demo` creates a licensed pharmacy and a PPMV with staff in every
role, stock (including expired and expiring batches), purchases and sales. Demo accounts are
`owner@`, `admin@`, `pharmacist@`, `attendant@`, `ppmv-owner@` and `ppmv-attendant@meditrack.test`;
the shared development password is the `DEMO_PASSWORD` constant in
`core/management/commands/seed_demo.py`. Use `seed_demo --reset` to start the demo over. The command
refuses to run unless `DJANGO_DEBUG=true`.

To configure product schedules (regulatory classes), create a platform operator with
`manage.py createsuperuser` and use `/platform-admin/`.

## Tests

```powershell
.\.venv\Scripts\python.exe manage.py test
```

## Production notes

- Set `DJANGO_DEBUG=false`, a real `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`,
  `DJANGO_CSRF_TRUSTED_ORIGINS` and `DATABASE_URL=postgresql://…`.
- Install `requirements-prod.txt` (adds psycopg and gunicorn), run `migrate` and `collectstatic`,
  and serve `staticfiles/` from the web server or a CDN.
- Use a shared cache (Redis or the database cache) so login throttling works across processes.
- Terminate HTTPS at the proxy and pass `X-Forwarded-Proto`.
- Have the regulatory notes reviewed before any commercial use.
