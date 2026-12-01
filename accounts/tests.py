from unittest.mock import patch

from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from accounts.models import AuthToken, User
from config.testutils import PASSWORD, ApiTestCase


class AuthTests(ApiTestCase):
    def test_login_success_returns_token_and_user(self):
        r = APIClient().post("/api/auth/login/", {"username": "tech1", "password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["user"]["role"], "technician")
        self.assertTrue(r.data["token"])
        self.assertNotIn("password", r.data["user"])

    def test_wrong_password_and_unknown_user_look_the_same(self):
        a = APIClient().post("/api/auth/login/", {"username": "tech1", "password": "nope-nope-nope"}, format="json")
        b = APIClient().post("/api/auth/login/", {"username": "ghost", "password": "nope-nope-nope"}, format="json")
        self.assertEqual((a.status_code, b.status_code), (401, 401))
        self.assertEqual(a.data, b.data)
        self.assertEqual(a.data["code"], "invalid_credentials")

    def test_login_requires_both_fields(self):
        r = APIClient().post("/api/auth/login/", {"username": "tech1"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("password", r.data["fields"])

    def test_inactive_user_cannot_log_in(self):
        self.tech.is_active = False
        self.tech.save()
        r = APIClient().post("/api/auth/login/", {"username": "tech1", "password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 401)

    def test_protected_endpoint_needs_a_token(self):
        self.assertEqual(APIClient().get("/api/auth/me/").status_code, 401)
        bad = APIClient()
        bad.credentials(HTTP_AUTHORIZATION="Bearer not-a-real-token")
        self.assertEqual(bad.get("/api/auth/me/").status_code, 401)

    def test_logout_ends_only_that_session(self):
        first, second = self.login(self.tech), self.login(self.tech)
        self.assertEqual(first.post("/api/auth/logout/").status_code, 204)
        self.assertEqual(first.get("/api/auth/me/").status_code, 401)
        self.assertEqual(second.get("/api/auth/me/").status_code, 200)

    def test_expired_token_is_rejected(self):
        client = self.login(self.tech)
        AuthToken.objects.update(expires_at=timezone.now())
        self.assertEqual(client.get("/api/auth/me/").status_code, 401)

    def test_tokens_are_stored_hashed(self):
        r = APIClient().post("/api/auth/login/", {"username": "tech1", "password": PASSWORD}, format="json")
        self.assertFalse(AuthToken.objects.filter(pk=r.data["token"]).exists())

    def test_login_is_throttled(self):
        with patch.object(ScopedRateThrottle, "THROTTLE_RATES", {"login": "3/min"}):
            codes = [
                APIClient().post("/api/auth/login/", {"username": "tech1", "password": "bad-bad-bad-bad"}, format="json").status_code
                for _ in range(4)
            ]
        self.assertEqual(codes, [401, 401, 401, 429])


class UserAdminTests(ApiTestCase):
    def test_only_admin_can_manage_users(self):
        for user in (self.auditor, self.tech):
            client = self.login(user)
            self.assertEqual(client.get("/api/users/").status_code, 403)
            r = client.post("/api/users/", {"username": "new_user", "password": "a-long-password-1", "role": "auditor"}, format="json")
            self.assertEqual(r.status_code, 403)
        self.assertEqual(APIClient().get("/api/users/").status_code, 401)

    def test_admin_creates_user_who_can_then_log_in(self):
        admin = self.login(self.admin)
        r = admin.post("/api/users/", {"username": "new_tech", "password": "a-long-password-1", "role": "technician"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["role"], "technician")
        login = APIClient().post("/api/auth/login/", {"username": "new_tech", "password": "a-long-password-1"}, format="json")
        self.assertEqual(login.status_code, 200)

    def test_cannot_create_admin_or_weak_password_or_duplicate(self):
        admin = self.login(self.admin)
        base = {"username": "someone", "password": "a-long-password-1", "role": "auditor"}
        self.assertEqual(admin.post("/api/users/", {**base, "role": "admin"}, format="json").status_code, 400)
        self.assertIn("password", admin.post("/api/users/", {**base, "password": "short"}, format="json").data["fields"])
        self.assertIn("password", admin.post("/api/users/", {**base, "password": "has some spaces in it"}, format="json").data["fields"])
        self.assertIn("username", admin.post("/api/users/", {**base, "username": "TECH1"}, format="json").data["fields"])
        self.assertIn("username", admin.post("/api/users/", {**base, "username": "x y"}, format="json").data["fields"])

    def test_admin_changes_role(self):
        admin = self.login(self.admin)
        r = admin.patch(f"/api/users/{self.tech.id}/", {"role": "auditor"}, format="json")
        self.assertEqual((r.status_code, r.data["role"]), (200, "auditor"))
        self.assertEqual(admin.patch(f"/api/users/{self.tech.id}/", {"role": "admin"}, format="json").status_code, 400)
        self.assertEqual(admin.patch(f"/api/users/{self.tech.id}/", {}, format="json").status_code, 400)

    def test_reset_password_signs_user_out_everywhere(self):
        victim = self.login(self.tech)
        admin = self.login(self.admin)
        r = admin.post(f"/api/users/{self.tech.id}/set-password/", {"password": "brand-new-password-9"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(victim.get("/api/auth/me/").status_code, 401)
        ok = APIClient().post("/api/auth/login/", {"username": "tech1", "password": "brand-new-password-9"}, format="json")
        self.assertEqual(ok.status_code, 200)

    def test_admin_changing_own_password_keeps_current_session(self):
        admin = self.login(self.admin)
        other_session = self.login(self.admin)
        admin.post(f"/api/users/{self.admin.id}/set-password/", {"password": "brand-new-password-9"}, format="json")
        self.assertEqual(admin.get("/api/auth/me/").status_code, 200)
        self.assertEqual(other_session.get("/api/auth/me/").status_code, 401)

    def test_remove_access_deactivates_and_ends_sessions(self):
        victim = self.login(self.tech)
        admin = self.login(self.admin)
        r = admin.delete(f"/api/users/{self.tech.id}/")
        self.assertEqual((r.status_code, r.data["is_active"]), (200, False))
        self.assertEqual(victim.get("/api/auth/me/").status_code, 401)
        self.assertTrue(User.objects.filter(pk=self.tech.pk).exists())  # history is kept
        again = APIClient().post("/api/auth/login/", {"username": "tech1", "password": PASSWORD}, format="json")
        self.assertEqual(again.status_code, 401)
        restore = admin.patch(f"/api/users/{self.tech.id}/", {"is_active": True}, format="json")
        self.assertTrue(restore.data["is_active"])

    def test_admin_accounts_are_protected(self):
        other_admin = self.make_user("admin2", User.Role.ADMIN)
        admin = self.login(self.admin)
        self.assertEqual(admin.delete(f"/api/users/{other_admin.id}/").status_code, 403)
        self.assertEqual(admin.delete(f"/api/users/{self.admin.id}/").status_code, 403)  # not even yourself
        self.assertEqual(admin.patch(f"/api/users/{other_admin.id}/", {"role": "auditor"}, format="json").status_code, 403)
        self.assertEqual(admin.post(f"/api/users/{other_admin.id}/set-password/", {"password": "brand-new-password-9"}, format="json").status_code, 403)
