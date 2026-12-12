# MediTrack roadmap

Status key: done, in progress, planned. The progress log (`docs/PROGRESS.md`) records what was
tested at the end of each phase.

## MVP

| Phase | Deliverables | Tests | Status |
|---|---|---|---|
| 1. Foundation | Project structure, env-driven settings, custom user, tenancy base, design tokens, base layout, error pages | Settings load; 404 page renders | done |
| 2. Accounts | Business registration (pharmacy / PPMV), login/logout, throttling, staff management, roles, settings | Registration, login, lockout, role matrix, staff isolation | done |
| 3. Inventory | Schedules, categories, products CRUD + search, batches, stock movements, adjustments | Schedule restrictions for PPMV, barcode uniqueness per business, adjustment limits, isolation | done |
| 4. Purchasing | Suppliers, purchases, receiving into batches | Receiving creates batches and movements; validation of dates; isolation | done |
| 5. POS and sales | POS search/barcode, cart, FEFO, discounts, payments, prescriptions, receipts, sales history, returns | FEFO order, expired excluded, no negative stock, Rx rules, discount limits, returns | done |
| 6. Dashboard, reports, audit | Dashboard figures and alerts, 8 reports with Excel and PDF, audit log view | Report figures, exports open, audit entries written | done |
| 7. Finish and QA | Responsive and accessibility pass, unvibe audit, browser QA at 4 widths | Full test suite, manual QA notes | done |

## After the MVP (planned)

- Branch management and inter-branch stock transfers.
- Offline POS with queued sales and server reconciliation (uses `Sale.uuid`).
- Receipt printer (ESC/POS) and label printing.
- Supplier returns, purchase orders sent to suppliers.
- REST API for integrations and a mobile client.
- PostgreSQL row-level security as a second isolation layer.
- Two-factor sign-in for owners and admins.
- Regulatory review outcomes from a qualified Nigerian pharmacist (see `REGULATORY_NOTES.md`).
