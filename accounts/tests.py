from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Business, User
from audit.models import AuditLog
from core.permissions import CAPABILITIES, has_capability
from core.testing import PASSWORD, make_business, make_user


class RegistrationTests(TestCase):
    def data(self, **kw):
        d = {"business_type": "pharmacy", "business_name": "Harbour Pharmacy", "licence_number": "L-1",
             "full_name": "Ada Owner", "email": "Ada@Example.test", "password1": "a-long-pass-391", "password2": "a-long-pass-391"}
        d.update(kw)
        return d

    def test_register_creates_business_branch_owner_and_signs_in(self):
        resp = self.client.post(reverse("accounts:register"), self.data())
        self.assertRedirects(resp, reverse("core:dashboard"))
        user = User.objects.get(email="ada@example.test")
        self.assertEqual(user.role, User.Role.OWNER)
        self.assertEqual(user.business.business_type, "pharmacy")
        self.assertEqual(user.business.branches.count(), 1)
        self.assertNotEqual(user.password, "a-long-pass-391")
        self.assertTrue(user.password.startswith("pbkdf2_sha256$"))
        self.assertTrue(AuditLog.objects.filter(action="business_registered").exists())

    def test_ppmv_registration_drops_superintendent(self):
        self.client.post(reverse("accounts:register"), self.data(business_type="ppmv", superintendent_name="X"))
        self.assertEqual(Business.objects.get().superintendent_name, "")

    def test_weak_and_mismatched_passwords_rejected(self):
        resp = self.client.post(reverse("accounts:register"), self.data(password1="12345678901", password2="12345678901"))
        self.assertEqual(resp.status_code, 200)
        resp = self.client.post(reverse("accounts:register"), self.data(password2="different-pass-391"))
        self.assertContains(resp, "do not match")
        self.assertFalse(User.objects.exists())

    def test_duplicate_email_rejected(self):
        b, br = make_business()
        make_user(b, br, email="ada@example.test")
        resp = self.client.post(reverse("accounts:register"), self.data())
        self.assertContains(resp, "already exists")

    def test_pharmacist_owner_needs_registration_number(self):
        resp = self.client.post(reverse("accounts:register"), self.data(is_registered_pharmacist="on"))
        self.assertContains(resp, "Enter your registration number")


class LoginTests(TestCase):
    def setUp(self):
        cache.clear()
        self.b, self.br = make_business()
        self.user = make_user(self.b, self.br, email="staff@example.test")

    def test_login_case_insensitive_and_logout_post_only(self):
        resp = self.client.post(reverse("accounts:login"), {"email": "STAFF@example.test", "password": PASSWORD})
        self.assertRedirects(resp, reverse("core:dashboard"))
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)
        self.client.post(reverse("accounts:logout"))
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 302)

    def test_failed_login_audited_and_locked_out(self):
        for _ in range(5):
            self.client.post(reverse("accounts:login"), {"email": "staff@example.test", "password": "wrong"})
        self.assertEqual(AuditLog.objects.filter(action="login_failed").count(), 5)
        resp = self.client.post(reverse("accounts:login"), {"email": "staff@example.test", "password": PASSWORD})
        self.assertContains(resp, "Too many failed attempts")

    def test_inactive_user_and_inactive_business_cannot_sign_in(self):
        self.user.is_active = False
        self.user.save()
        resp = self.client.post(reverse("accounts:login"), {"email": "staff@example.test", "password": PASSWORD})
        self.assertEqual(resp.status_code, 200)
        self.user.is_active = True
        self.user.save()
        self.b.is_active = False
        self.b.save()
        resp = self.client.post(reverse("accounts:login"), {"email": "staff@example.test", "password": PASSWORD})
        self.assertEqual(resp.status_code, 200)

    def test_open_redirect_blocked(self):
        resp = self.client.post(reverse("accounts:login") + "?next=https://evil.example/", {"email": "staff@example.test", "password": PASSWORD})
        self.assertRedirects(resp, reverse("core:dashboard"))

    def test_protected_pages_redirect_to_login(self):
        resp = self.client.get(reverse("inventory:products"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("accounts:login"), resp["Location"])


class RoleMatrixTests(TestCase):
    def test_matrix(self):
        b, br = make_business()
        users = {r: make_user(b, br, r) for r in User.Role.values}
        expected_denied = {
            "attendant": {"sales.view_all", "sales.return", "inventory.manage", "inventory.adjust", "purchasing.manage",
                          "reports.view", "audit.view", "staff.manage", "business.settings"},
            "pharmacist": {"audit.view", "staff.manage", "business.settings"},
            "admin": {"business.settings"},
            "owner": set(),
        }
        for role, user in users.items():
            for cap in CAPABILITIES:
                self.assertEqual(has_capability(user, cap), cap not in expected_denied[role], f"{role} {cap}")

    def test_platform_user_without_business_has_no_capabilities(self):
        admin = User.objects.create_superuser(email="root@example.test", password=PASSWORD, full_name="Root")
        self.assertFalse(any(has_capability(admin, c) for c in CAPABILITIES))


class StaffTests(TestCase):
    def setUp(self):
        self.b, self.br = make_business()
        self.owner = make_user(self.b, self.br)
        self.admin = make_user(self.b, self.br, User.Role.ADMIN)

    def staff_data(self, **kw):
        d = {"full_name": "New Person", "email": "new@example.test", "phone": "", "role": "attendant",
             "pharmacist_reg_no": "", "password1": "fresh-pass-8812", "password2": "fresh-pass-8812"}
        d.update(kw)
        return d

    def test_owner_adds_staff_into_own_business(self):
        self.client.force_login(self.owner)
        resp = self.client.post(reverse("accounts:staff_create"), self.staff_data())
        self.assertRedirects(resp, reverse("accounts:staff"))
        new = User.objects.get(email="new@example.test")
        self.assertEqual((new.business, new.role), (self.b, "attendant"))

    def test_admin_cannot_create_owner_or_edit_owner(self):
        self.client.force_login(self.admin)
        resp = self.client.post(reverse("accounts:staff_create"), self.staff_data(role="owner"))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.filter(email="new@example.test").exists())
        resp = self.client.get(reverse("accounts:staff_edit", args=[self.owner.pk]))
        self.assertRedirects(resp, reverse("accounts:staff"))

    def test_pharmacist_role_requires_registration_number(self):
        self.client.force_login(self.owner)
        resp = self.client.post(reverse("accounts:staff_create"), self.staff_data(role="pharmacist"))
        self.assertContains(resp, "Enter the pharmacist registration number")

    def test_last_owner_cannot_be_demoted_or_self_deactivated(self):
        self.client.force_login(self.owner)
        resp = self.client.post(reverse("accounts:staff_edit", args=[self.owner.pk]), {
            "full_name": "x", "email": self.owner.email, "role": "owner", "pharmacist_reg_no": ""})
        self.assertContains(resp, "cannot deactivate your own account")

    def test_cannot_touch_staff_of_another_business(self):
        other, obr = make_business("Other")
        outsider = make_user(other, obr, User.Role.ATTENDANT, email="out@example.test")
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("accounts:staff_edit", args=[outsider.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("accounts:staff_password", args=[outsider.pk]),
                                          {"password1": "x-new-pass-2291", "password2": "x-new-pass-2291"}).status_code, 404)
        self.assertNotContains(self.client.get(reverse("accounts:staff")), "out@example.test")

    def test_attendant_cannot_manage_staff_or_settings(self):
        att = make_user(self.b, self.br, User.Role.ATTENDANT)
        self.client.force_login(att)
        self.assertEqual(self.client.get(reverse("accounts:staff")).status_code, 403)
        self.assertEqual(self.client.get(reverse("accounts:settings")).status_code, 403)

    def test_settings_saved_and_audited(self):
        self.client.force_login(self.owner)
        resp = self.client.post(reverse("accounts:settings"), {
            "name": "Renamed", "currency_symbol": "₦", "expiry_alert_days": "60", "attendant_max_discount": "2",
            "pharmacist_max_discount": "10"})
        self.assertEqual(resp.status_code, 302)
        self.b.refresh_from_db()
        self.assertEqual((self.b.name, self.b.expiry_alert_days), ("Renamed", 60))
        self.assertTrue(AuditLog.objects.filter(action="settings_changed").exists())
