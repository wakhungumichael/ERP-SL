from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient


class PublicRegistrationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.url = reverse("platform-auth-register")
        self.payload = {"name": "Test User", "email": "new@example.test", "password": "password123"}

    def test_registration_returns_credentials(self):
        response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.data["data"]["token"])
        self.assertTrue(get_user_model().objects.filter(email=self.payload["email"]).exists())

    def test_serialization_failure_rolls_back_account(self):
        with patch("Platform_API.modules.platform.views.UserProfileSerializer", side_effect=RuntimeError("serialization failed")):
            with self.assertRaises(RuntimeError):
                self.client.post(self.url, self.payload, format="json")
        self.assertFalse(get_user_model().objects.filter(email=self.payload["email"]).exists())
