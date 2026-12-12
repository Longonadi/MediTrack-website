# Regulatory notes — require validation before commercial deployment

MediTrack does **not** encode Nigerian pharmacy law. It provides configurable controls. Everything
below must be reviewed by a qualified Nigerian pharmacist and checked against current requirements
of the relevant authorities (for example the Pharmacy Council of Nigeria and NAFDAC) before the
product is sold or used commercially.

## What the software does

- Each product is assigned a **product schedule** (`inventory.ProductSchedule`), editable by the
  platform operator in the Django admin. Each schedule has four switches: requires prescription,
  requires pharmacist supervision, allowed for licensed pharmacies, allowed for PPMVs.
- A business registered as a **PPMV** cannot create products, receive stock or sell products in a
  schedule that is not allowed for PPMVs.
- A sale containing a product whose schedule **requires a prescription** cannot be completed
  without a recorded prescription (patient, prescriber, prescriber registration number, issue date)
  and a supervising user who is a registered pharmacist in that business.
- A sale containing a product whose schedule **requires pharmacist supervision** must be completed
  or supervised by a registered pharmacist.

## Default schedules seeded (placeholders, flagged for validation)

| Code | Name | Rx | Pharmacist | Pharmacy | PPMV |
|---|---|---|---|---|---|
| OTC | Over-the-counter | no | no | yes | yes |
| PHARM | Pharmacy medicine | no | yes | yes | no |
| POM | Prescription-only medicine | yes | yes | yes | no |
| CD | Controlled medicine | yes | yes | yes | no |

These defaults are a cautious starting point, not a legal classification. Which medicines a PPMV
may stock, and which products fall in each class, must be confirmed from the current official
lists.

## Open questions for the pharmacist / regulator

1. Exact list of products PPMVs may stock and sell, and whether it varies by state or licence
   category.
2. Whether a product on its printed expiry date may be sold (MediTrack treats it as expired).
3. Required prescription record fields and retention period; whether prescriptions must be scanned
   and stored.
4. Additional controls for controlled medicines (registers, double sign-off, quantity limits).
5. Required business registration details for pharmacies (premises licence, superintendent
   pharmacist) and PPMVs (licence number, renewal dates) and whether the software should block
   operation after a licence expires.
6. Whether returns of dispensed medicines may ever be restocked (MediTrack lets the pharmacist
   choose and defaults to not restocking).
7. Receipt content requirements (business registration numbers, VAT where applicable).
8. Data protection obligations for patient data under the Nigeria Data Protection Act 2023.
