# MediTrack technical architecture

## Technology choices

| Choice | Why |
|---|---|
| Python 3.13 + Django 5.2 LTS | Mature auth, ORM, migrations, CSRF/XSS protection, admin and test runner in one package; LTS support to April 2028. |
| PostgreSQL (production) | Real row locking (`SELECT … FOR UPDATE`) for stock allocation, strong constraints, mature hosting. Configured with `DATABASE_URL`. |
| SQLite (local development only) | Zero setup. All code avoids SQLite-only behaviour; locking calls are no-ops there and real on PostgreSQL. |
| Django templates + plain CSS + small vanilla JS | Server-rendered pages work on slow devices and connections; no build step; JS only where it speeds work up (POS cart, purchase line rows, nav drawer). |
| openpyxl | Excel export without Excel installed. |
| reportlab | PDF export generated server-side, no headless browser needed. |

Nothing else is added. `psycopg` is installed only on production hosts (`requirements-prod.txt`).

## Application structure

```
config/        settings (env-driven), root URLs, WSGI/ASGI
accounts/      Business, Branch, User (custom, email login), registration, login/logout, staff
core/          tenancy middleware, TenantModel base, permissions, dashboard, template tags, errors
inventory/     ProductSchedule, Category, Product, Batch, StockMovement, services.py (stock rules)
purchasing/    Supplier, Purchase, PurchaseLine, receiving into batches
sales/         Sale, SaleLine, SaleAllocation, Payment, Prescription, SaleReturn, ReturnLine, POS API
reports/       report builders returning tables; HTML, Excel and PDF renderers
audit/         AuditLog model and record() helper
templates/     base layout, auth pages, 404/403/500
static/        css (tokens.css, app.css), js, fonts, icons
docs/          this file, design system, roadmap, regulatory notes, progress log
```

## Data model

```
Business 1─* Branch
Business 1─* User (role: owner | admin | pharmacist | attendant; default_branch → Branch)
Business 1─* Category, Supplier, Product, Batch, StockMovement, Purchase, Sale, AuditLog
ProductSchedule (platform-wide, editable in admin): code, name, requires_prescription,
    requires_pharmacist, allowed_for_pharmacy, allowed_for_ppmv, validation_note
Product → Category, ProductSchedule, Supplier (preferred)
    brand_name, generic_name, strength, dosage_form, unit, barcode (unique per business),
    purchase_price, selling_price, reorder_level, status (active | inactive)
Batch → Product, Branch, Supplier, PurchaseLine?
    batch_number, manufactured_on, expires_on, quantity_received, quantity_on_hand, unit_cost
StockMovement → Batch, Product, Branch, User
    kind (receipt | sale | return | adjustment | write_off), quantity (signed), balance_after,
    reference, note
Purchase → Supplier, Branch; status (draft | received | cancelled); invoice_ref; lines
PurchaseLine → Product; quantity, unit_cost, batch_number, manufactured_on, expires_on
Sale → Branch, User (cashier), Prescription?; number (per-business sequence), uuid (for future
    offline sync idempotency), subtotal, discount, total, status (completed | partially_returned |
    returned), supervising_pharmacist → User?
SaleLine → Sale, Product; quantity, unit_price, line_discount, line_total, unit_cost_total
SaleAllocation → SaleLine, Batch; quantity, unit_cost   (records exactly which batches were used)
Payment → Sale; method (cash | transfer | card | other), amount, reference
Prescription → Business; patient_name, prescriber_name, prescriber_reg_no, issued_on, notes,
    recorded_by, verified_by (pharmacist)
SaleReturn → Sale, User; number, reason, refund_amount, refund_method
ReturnLine → SaleReturn, SaleLine; quantity, restock (bool), amount
AuditLog → Business, User?; action, object_type, object_id, summary, data (JSON), ip, created_at
```

Integrity rules enforced in the database as well as in code: `CHECK quantity_on_hand >= 0`,
`CHECK expires_on > manufactured_on`, unique `(business, barcode)` when barcode set, unique
`(business, number)` for sales and returns, unique `(product, branch, batch_number, expires_on)`.

## Authentication and permissions

- Custom `accounts.User` with email as the login. Passwords hashed by Django (PBKDF2-SHA256,
  600k iterations in Django 5.2) and checked by Django's validators (length 10, common, numeric,
  similarity).
- Login throttling: 5 failed attempts per email+IP in 15 minutes locks that pair for 15 minutes
  (cache based). Failed and successful logins are audited.
- Sessions: HTTP-only cookies, `SameSite=Lax`, secure cookies and HSTS when `DEBUG=False`, session
  expires at browser close and after 12 hours.
- Roles and capabilities (single table in `core/permissions.py`):

| Capability | Owner | Admin | Pharmacist | Attendant |
|---|---|---|---|---|
| View dashboard | yes | yes | yes | yes |
| Sell at POS | yes | yes | yes | yes |
| Supervise prescription-only sales | if registered pharmacist | if registered pharmacist | yes | no |
| Give discounts | up to 100% | up to 100% | up to business limit | up to business limit (default 0) |
| Process returns and refunds | yes | yes | yes | no |
| View all sales | yes | yes | yes | own only |
| Manage products | yes | yes | yes | no (view only) |
| Adjust stock / write off | yes | yes | yes | no |
| Manage suppliers and purchases, receive stock | yes | yes | yes | no |
| View reports | yes | yes | yes | no |
| View audit log | yes | yes | no | no |
| Manage staff | yes | yes (not owners) | no | no |
| Business settings | yes | no | no | no |

## Business data isolation

1. Every tenant model inherits `TenantModel` (FK `business`, manager with `for_business()`).
2. `core.middleware.TenantMiddleware` sets `request.business` and `request.branch` from the
   signed-in user; staff without an active business are signed out.
3. Views never look objects up by id alone: `get_object_or_404(Model.objects.for_business(b), pk=…)`.
   Another business's id therefore returns 404, not 403, so ids are not confirmed to exist.
4. Forms receive the business and restrict every foreign-key queryset to it (a crafted POST with
   another business's product id fails validation).
5. Tests cover cross-business access for every object view.

Future: PostgreSQL row-level security can be layered on with the same `business_id` column.

## Stock rules (inventory/services.py)

- **Receive**: creates or tops up a batch, writes a `receipt` movement.
- **Sellable batch**: `expires_on > today` (a batch on its expiry date is treated as expired; see
  regulatory notes) and `quantity_on_hand > 0`, product active, same branch.
- **FEFO allocation**: lock sellable batches (`select_for_update`), order by `expires_on`, then
  received date, then id; take quantity until satisfied; if not enough, the whole sale is rejected.
- **Sale**: one transaction validates permissions, schedule rules (business type, prescription,
  pharmacist), discount limit, prices from the database (never from the browser), payment total,
  allocates FEFO, writes allocations, movements, payment, audit entry.
- **Return**: quantity cannot exceed sold minus already returned; restocked units go back to the
  batch they came from if it is not expired, otherwise they are recorded as written off.
- **Adjust / write-off**: requires reason; cannot go below zero.

## Security strategy

Django CSRF, auto-escaping templates, ORM parameterised queries, clickjacking protection,
`SECURE_*` settings in production, secret key and database URL from the environment only, no
secrets in the repository, server-side validation of every transaction, audit log for sensitive
actions, staff deactivation instead of deletion, 404 for cross-tenant ids, rate-limited login.

## Future support (designed for, not implemented)

- **Branches**: `Branch` exists and batches, sales and purchases carry a branch; the MVP creates one
  branch per business. Branch management and transfers are a later phase.
- **Offline operation**: sales carry a client-generatable `uuid` so a future offline POS can submit
  queued sales idempotently; stock conflicts would be resolved on the server with the same FEFO
  service. **Offline sync is not implemented.**
- **Barcode scanners**: USB/Bluetooth scanners act as keyboards; the POS search field accepts a scan
  followed by Enter and adds the exact barcode match. Works today.
- **Integrations**: report builders return plain tables, so an API layer can reuse them.

## Testing strategy

Django `TestCase` per app: models and constraints, FEFO allocation, expired-stock rejection,
negative-stock prevention, schedule restrictions (PPMV vs pharmacy, prescription and pharmacist),
discount limits, returns, purchase receiving, permissions per role, cross-business isolation,
registration/login/throttling, report and export generation. Run:
`.\.venv\Scripts\python.exe manage.py test`. Browser checks at 1440, 1024, 768 and 390px.
