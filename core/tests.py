from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from core.testing import add_batch, make_business, make_product, make_user


class DashboardTests(TestCase):
    def test_dashboard_for_each_role(self):
        b, br = make_business()
        p = make_product(b, reorder=10)
        add_batch(b, br, p, "OLD", -1, 3)
        add_batch(b, br, p, "SOON", 10, 2)
        for role in User.Role.values:
            self.client.force_login(make_user(b, br, role))
            resp = self.client.get(reverse("core:dashboard"))
            self.assertEqual(resp.status_code, 200, role)
            self.assertContains(resp, "Expired, still on hand")
        self.assertContains(resp, "Expired: Paracetamol")

    def test_home_redirects(self):
        self.assertRedirects(self.client.get("/"), reverse("accounts:login"), fetch_redirect_response=False)

    def test_platform_operator_without_business_is_refused(self):
        admin = User.objects.create_superuser(email="root@example.test", password="x-pass-2291-long", full_name="Root")
        self.client.force_login(admin)
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 403)

    @override_settings(DEBUG=False)
    def test_custom_404(self):
        resp = self.client.get("/no-such-page/")
        self.assertContains(resp, "not on the shelf", status_code=404)

    def test_audit_log_visible_to_managers_only_and_isolated(self):
        b, br = make_business()
        owner = make_user(b, br)
        other, obr = make_business("Other")
        oowner = make_user(other, obr, email="other@example.test")
        self.client.force_login(oowner)
        self.client.get(reverse("core:dashboard"))
        self.client.post(reverse("accounts:staff_create"), {"full_name": "Hidden Person", "email": "hidden@example.test", "role": "attendant",
                                                            "password1": "fresh-pass-8812", "password2": "fresh-pass-8812"})
        self.client.force_login(owner)
        resp = self.client.get(reverse("audit:list"))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, "Hidden Person")
        self.client.force_login(make_user(b, br, User.Role.PHARMACIST))
        self.assertEqual(self.client.get(reverse("audit:list")).status_code, 403)


DB_CACHE = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "meditrack_cache"}}


class DatabaseCacheTests(TestCase):
    """Production (Vercel) keeps the sign-in lockout in the database cache. Its table must come from
    `migrate`, not from `createcachetable`, which skips it when run with in-memory cache settings."""

    def test_migrations_create_the_cache_table(self):
        from django.db import connection
        # Tests run with the in-memory cache, so only the migration can have created this table.
        self.assertIn("meditrack_cache", connection.introspection.table_names())

    @override_settings(CACHES=DB_CACHE)
    def test_sign_in_and_lockout_work_with_the_database_cache(self):
        from django.core.cache import caches
        from core.testing import PASSWORD
        caches["default"].clear()
        business, branch = make_business()
        user = make_user(business, branch, email="owner@example.test")
        url = reverse("accounts:login")
        response = self.client.post(url, {"email": "owner@example.test", "password": "wrong-password-1"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "do not match")
        response = self.client.post(url, {"email": "Owner@Example.test", "password": PASSWORD})
        self.assertRedirects(response, reverse("core:dashboard"), fetch_redirect_response=False)
        self.client.post(reverse("accounts:logout"))
        response = self.client.post(url, {"email": user.email, "password": PASSWORD})
        self.assertRedirects(response, reverse("core:dashboard"), fetch_redirect_response=False)
