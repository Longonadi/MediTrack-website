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
- Install `requirements-prod.txt` (adds gunicorn), then run `migrate` and `collectstatic`. WhiteNoise serves `staticfiles/`, so no separate static server is needed.
- Set `DJANGO_CACHE=database` (or use Redis) so login throttling works across processes.
- Terminate HTTPS at the proxy and pass `X-Forwarded-Proto`.
- Have the regulatory notes reviewed before any commercial use.

## Deploy on Vercel

Vercel runs MediTrack as a serverless function: it finds `manage.py` and `config/wsgi.py` on its
own, runs `collectstatic`, and serves CSS and fonts from its CDN. Its disk is not kept between
requests, so the app refuses to start on Vercel without a PostgreSQL `DATABASE_URL`.

Vercel's free Hobby plan is for personal, non-commercial use. A shop serving customers needs
a paid plan; check Vercel's current terms.

1. **Create the project.** On vercel.com choose *Add New → Project* and import the
   `MediTrack-website` repository from GitHub. Keep the detected settings.
2. **Add a database.** In the project's *Storage* tab add a Postgres database (Neon). This sets
   `DATABASE_URL` for the project. Any PostgreSQL works if you paste its URL yourself; keep
   `?sslmode=require` on the end.
3. **Add environment variables** (*Settings → Environment Variables*):
   - `DJANGO_SECRET_KEY`: a new random value, never the one in your local `.env`.
     `.\.venv\Scripts\python.exe scripts\new_secret_key.py` puts one on your clipboard
     without printing it.
   - `DJANGO_DEBUG`: `false`.

   The `*.vercel.app` addresses are trusted automatically.
4. **Deploy.** The first deploy builds the site, but the database is still empty.
5. **Create the tables once, from your computer.** Copy the database's `DATABASE_URL_UNPOOLED`
   value (Storage tab → the database → *Show secret*), then run:

   ```powershell
   .\.venv\Scripts\python.exe scripts\setup_production_db.py
   ```

   Paste the value when asked (typing is hidden). It runs `migrate` (which also creates
   the sign-in lockout's cache table) against that database and saves the value nowhere. Run it again whenever an update adds a
   migration.
6. **Open the site** and register the business. `seed_demo` does not run in production.

**Your own domain.** Add it under *Settings → Domains*, then set
`DJANGO_ALLOWED_HOSTS=yourdomain.com,www.yourdomain.com` and
`DJANGO_CSRF_TRUSTED_ORIGINS=https://yourdomain.com,https://www.yourdomain.com`, and redeploy.

**Good to know.** Preview deployments (from other branches) use the same database unless you
set a different `DATABASE_URL` for the Preview environment. Requests stop after 60 seconds
(`vercel.json`), which is enough for normal reports. The app runs in Frankfurt (`fra1`), next to
the database; if your database is elsewhere, change `regions` in `vercel.json` to match.
