"""Create demo workspaces for local development and QA.

    python manage.py seed_demo            # creates them if missing
    python manage.py seed_demo --reset    # deletes and recreates the demo businesses

Never run this against a production database. Demo accounts use DEMO_PASSWORD below.
"""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Branch, Business, User
from inventory import services as stock
from inventory.models import Category, Product, ProductSchedule
from purchasing.models import Purchase, PurchaseLine, Supplier
from sales.services import SaleRequest, complete_sale

DEMO_PASSWORD = "demo-ledger-2026"  # development only
DEMO_DOMAIN = "meditrack.test"

PRODUCTS = [
    # brand, generic, strength, form, unit, schedule, category, price, cost, reorder, barcode
    ("Emzor Paracetamol", "Paracetamol", "500 mg", "tablet", "pack", "OTC", "Pain and fever", "450", "300", 20, "6151100010012"),
    ("Panadol Extra", "Paracetamol + caffeine", "500 mg/65 mg", "tablet", "pack", "OTC", "Pain and fever", "1200", "850", 10, "6151100010029"),
    ("ORS Oral Rehydration Salts", "Oral rehydration salts", "20.5 g", "sachet", "sachet", "OTC", "Gastrointestinal", "250", "150", 30, "6151100010036"),
    ("Vitamin C", "Ascorbic acid", "100 mg", "tablet", "pack", "OTC", "Vitamins", "350", "200", 15, "6151100010043"),
    ("Loratadine", "Loratadine", "10 mg", "tablet", "pack", "PHARM", "Allergy", "900", "550", 8, "6151100010050"),
    ("Amoxil", "Amoxicillin", "500 mg", "capsule", "pack", "POM", "Antibiotics", "2500", "1700", 10, "6151100010067"),
    ("Coartem", "Artemether + lumefantrine", "20 mg/120 mg", "tablet", "pack", "POM", "Antimalarials", "3200", "2400", 10, "6151100010074"),
    ("Amlodipine", "Amlodipine", "5 mg", "tablet", "pack", "POM", "Cardiovascular", "1500", "900", 6, "6151100010081"),
    ("Cough Syrup Benylin", "Diphenhydramine", "14 mg/5 ml", "syrup", "bottle", "PHARM", "Respiratory", "1800", "1200", 6, "6151100010098"),
    ("Hand sanitiser", "Ethanol 70%", "500 ml", "other", "bottle", "OTC", "Consumables", "1500", "1000", 5, "6151100010104"),
]


class Command(BaseCommand):
    help = "Create demo pharmacy and PPMV workspaces with stock, purchases and sales (development only)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete existing demo businesses first.")

    def handle(self, *args, **opts):
        if not settings.DEBUG:
            raise CommandError("seed_demo only runs with DJANGO_DEBUG=true.")
        with transaction.atomic():
            if opts["reset"]:
                users = User.objects.filter(email__endswith="@" + DEMO_DOMAIN)
                for b in Business.objects.filter(users__in=users).distinct():
                    self._delete_business(b)
            if User.objects.filter(email=f"owner@{DEMO_DOMAIN}").exists():
                self.stdout.write("Demo data already exists. Use --reset to recreate it.")
                return
            self._pharmacy()
            self._ppmv()
        self.stdout.write(self.style.SUCCESS(
            f"Demo workspaces created. Accounts end in @{DEMO_DOMAIN}; the password is DEMO_PASSWORD in {__file__}."))

    def _delete_business(self, b):
        from audit.models import AuditLog
        from inventory.models import Batch, StockMovement
        from sales.models import Prescription, ReturnLine, Sale, SaleAllocation, SaleLine, SaleReturn, Payment
        ReturnLine.objects.filter(sale_return__business=b).delete()
        SaleReturn.objects.filter(business=b).delete()
        SaleAllocation.objects.filter(line__sale__business=b).delete()
        Payment.objects.filter(sale__business=b).delete()
        SaleLine.objects.filter(sale__business=b).delete()
        Sale.objects.filter(business=b).delete()
        Prescription.objects.filter(business=b).delete()
        StockMovement.objects.filter(business=b).delete()
        Batch.objects.filter(business=b).delete()
        PurchaseLine.objects.filter(purchase__business=b).delete()
        Purchase.objects.filter(business=b).delete()
        Product.objects.filter(business=b).delete()
        AuditLog.objects.filter(business=b).delete()
        User.objects.filter(business=b).delete()
        b.delete()

    def _users(self, business, branch, people):
        out = {}
        for key, name, role, pharm, reg in people:
            out[key] = User.objects.create_user(
                email=f"{key}@{DEMO_DOMAIN}", password=DEMO_PASSWORD, full_name=name, business=business,
                default_branch=branch, role=role, is_registered_pharmacist=pharm, pharmacist_reg_no=reg)
        return out

    def _pharmacy(self):
        today = timezone.localdate()
        b = Business.objects.create(
            name="Harbour Road Pharmacy", business_type=Business.Type.PHARMACY, licence_number="DEMO-PREM-0142",
            superintendent_name="Adaeze Okafor", superintendent_reg_no="DEMO-PCN-55120",
            address="14 Harbour Road, Port Harcourt", phone="0803 000 0142", receipt_footer="Thank you. Ask your pharmacist about any medicine.")
        branch = Branch.objects.create(business=b, name="Main branch", address=b.address)
        u = self._users(b, branch, [
            ("owner", "Adaeze Okafor", User.Role.OWNER, True, "DEMO-PCN-55120"),
            ("admin", "Tunde Bakare", User.Role.ADMIN, False, ""),
            ("pharmacist", "Ifeoma Nwosu", User.Role.PHARMACIST, True, "DEMO-PCN-61877"),
            ("attendant", "Musa Ibrahim", User.Role.ATTENDANT, False, ""),
        ])
        sup1 = Supplier.objects.create(business=b, name="Delta Pharma Distributors", contact_person="Grace Eze", phone="0809 111 2233")
        sup2 = Supplier.objects.create(business=b, name="Eastline Wholesale Medicines", contact_person="Chidi Obi", phone="0812 444 5566")
        schedules = {s.code: s for s in ProductSchedule.objects.all()}
        products = {}
        for brand, generic, strength, form, unit, sched, cat, price, cost, reorder, code in PRODUCTS:
            category, _ = Category.objects.get_or_create(business=b, name=cat)
            products[brand] = Product.objects.create(
                business=b, brand_name=brand, generic_name=generic, strength=strength, dosage_form=form, unit=unit,
                schedule=schedules[sched], category=category, selling_price=Decimal(price), purchase_price=Decimal(cost),
                reorder_level=reorder, barcode=code, preferred_supplier=sup1)

        # A received purchase with two batches of paracetamol so FEFO is visible.
        purchase = Purchase.objects.create(business=b, number=b.next_number("purchase_sequence", "P"), supplier=sup1,
                                           branch=branch, invoice_ref="DPD-88213", ordered_on=today - timedelta(days=20), created_by=u["pharmacist"])
        lines = [
            ("Emzor Paracetamol", "PCM2311", today + timedelta(days=45), 40, "300"),
            ("Emzor Paracetamol", "PCM2402", today + timedelta(days=400), 60, "310"),
            ("Amoxil", "AMX2408", today + timedelta(days=300), 30, "1700"),
            ("Coartem", "CTM2406", today + timedelta(days=60), 20, "2400"),
            ("ORS Oral Rehydration Salts", "ORS0052", today + timedelta(days=700), 100, "150"),
        ]
        for brand, lot, exp, qty, cost in lines:
            line = PurchaseLine.objects.create(purchase=purchase, product=products[brand], quantity=qty, unit_cost=Decimal(cost),
                                               batch_number=lot, manufactured_on=exp - timedelta(days=900), expires_on=exp)
            stock.receive(business=b, branch=branch, product=products[brand], batch_number=lot, expires_on=exp, quantity=qty,
                          unit_cost=Decimal(cost), user=u["pharmacist"], manufactured_on=line.manufactured_on,
                          supplier=sup1, purchase_line=line, reference=purchase.number)
        purchase.status = Purchase.Status.RECEIVED
        purchase.received_on = today - timedelta(days=19)
        purchase.received_by = u["pharmacist"]
        purchase.save()

        # Direct receipts, including one that will be expired (receive while valid, then back-date expiry).
        extra = [
            ("Panadol Extra", "PNX1190", 200, 25, "850", sup2),
            ("Vitamin C", "VTC0841", 500, 8, "200", sup2),
            ("Loratadine", "LOR1102", 365, 12, "550", sup2),
            ("Amlodipine", "AML0931", 500, 4, "900", sup1),
            ("Cough Syrup Benylin", "BEN2207", 20, 9, "1200", sup2),
            ("Hand sanitiser", "SAN0410", 300, 7, "1000", sup2),
        ]
        for brand, lot, days, qty, cost, sup in extra:
            stock.receive(business=b, branch=branch, product=products[brand], batch_number=lot, expires_on=today + timedelta(days=days),
                          quantity=qty, unit_cost=Decimal(cost), user=u["admin"], supplier=sup, reference="Opening stock")
        expired = stock.receive(business=b, branch=branch, product=products["Vitamin C"], batch_number="VTC0377",
                                expires_on=today + timedelta(days=1), quantity=6, unit_cost=Decimal("190"), user=u["admin"],
                                supplier=sup2, reference="Opening stock")
        expired.expires_on = today - timedelta(days=10)
        expired.save(update_fields=["expires_on"])

        # A draft purchase waiting to be received.
        draft = Purchase.objects.create(business=b, number=b.next_number("purchase_sequence", "P"), supplier=sup2, branch=branch,
                                        invoice_ref="EWM-4410", ordered_on=today, created_by=u["admin"])
        PurchaseLine.objects.create(purchase=draft, product=products["Amlodipine"], quantity=20, unit_cost=Decimal("880"),
                                    batch_number="AML1204", expires_on=today + timedelta(days=640))

        # Some sales.
        complete_sale(business=b, branch=branch, cashier=u["attendant"], req=SaleRequest(
            items=[{"product_id": products["Emzor Paracetamol"].id, "quantity": 3}, {"product_id": products["ORS Oral Rehydration Salts"].id, "quantity": 4}],
            payments=[{"method": "cash", "amount": "3000"}]))
        complete_sale(business=b, branch=branch, cashier=u["pharmacist"], req=SaleRequest(
            items=[{"product_id": products["Amoxil"].id, "quantity": 1}],
            payments=[{"method": "transfer", "amount": "2500", "reference": "TRF-20931"}],
            prescription={"patient_name": "Bola Adeyemi", "prescriber_name": "Dr K. Uche", "prescriber_reg_no": "DEMO-MDCN-7781",
                          "issued_on": today.isoformat(), "facility": "Rivers State University Teaching Hospital"}))
        complete_sale(business=b, branch=branch, cashier=u["pharmacist"], req=SaleRequest(
            items=[{"product_id": products["Panadol Extra"].id, "quantity": 2}, {"product_id": products["Loratadine"].id, "quantity": 1}],
            discount="100", payments=[{"method": "card", "amount": "3200"}]))

    def _ppmv(self):
        today = timezone.localdate()
        b = Business.objects.create(name="Mama Chi Patent Medicine Store", business_type=Business.Type.PPMV,
                                    licence_number="DEMO-PPMV-2231", address="Oil Mill Market, Port Harcourt")
        branch = Branch.objects.create(business=b, name="Main branch", address=b.address)
        u = self._users(b, branch, [
            ("ppmv-owner", "Chinyere Amadi", User.Role.OWNER, False, ""),
            ("ppmv-attendant", "Emeka Johnson", User.Role.ATTENDANT, False, ""),
        ])
        otc = ProductSchedule.objects.get(code="OTC")
        cat, _ = Category.objects.get_or_create(business=b, name="Pain and fever")
        p = Product.objects.create(business=b, brand_name="Emzor Paracetamol", generic_name="Paracetamol", strength="500 mg",
                                   dosage_form="tablet", unit="pack", schedule=otc, category=cat, selling_price=Decimal("480"),
                                   purchase_price=Decimal("320"), reorder_level=10, barcode="6151100010012")
        stock.receive(business=b, branch=branch, product=p, batch_number="PCM2402", expires_on=today + timedelta(days=400),
                      quantity=30, unit_cost=Decimal("320"), user=u["ppmv-owner"], reference="Opening stock")
