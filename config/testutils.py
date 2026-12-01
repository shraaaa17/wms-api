from django.core.cache import cache
from rest_framework.test import APIClient, APITestCase

from accounts.models import User

PASSWORD = "correct-horse-battery"


class ApiTestCase(APITestCase):
    def setUp(self):
        cache.clear()  # login throttling counters live in the cache
        self.admin = self.make_user("admin1", User.Role.ADMIN)
        self.auditor = self.make_user("audit1", User.Role.AUDITOR)
        self.tech = self.make_user("tech1", User.Role.TECHNICIAN)

    def make_user(self, username, role):
        return User.objects.create_user(username=username, password=PASSWORD, role=role)

    def login(self, user):
        """A fresh client with its own session token, obtained through the real login endpoint."""
        client = APIClient()
        response = client.post("/api/auth/login/", {"username": user.username, "password": PASSWORD}, format="json")
        assert response.status_code == 200, response.data
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['token']}")
        return client
