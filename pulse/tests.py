from unittest.mock import Mock, patch

import requests
from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APITestCase

from .models import NotificationLog, PriceAlert, UserProfile
from .tasks import check_prices, send_notification


def price_response(price, status_code=200):
    return Mock(status_code=status_code, json=lambda: {"price": price})


class PriceThresholdTest(TestCase):
    """Runs the real check_prices task against a stubbed price feed."""

    def setUp(self):
        user = User.objects.create_user(username="testuser", password="testpass")
        self.alert = PriceAlert.objects.create(
            user=user, origin="DEL", destination="BOM", threshold_price=4500
        )

    def run_check(self, price):
        with (
            patch("pulse.tasks.requests.get", return_value=price_response(price)),
            patch("pulse.tasks.send_notification.delay") as delay,
        ):
            check_prices()
        return delay

    def test_price_below_threshold_triggers_alert(self):
        self.run_check(4200).assert_called_once_with(self.alert.id, 4200)

    def test_price_above_threshold_does_not_trigger(self):
        self.run_check(5000).assert_not_called()

    def test_price_equal_to_threshold_triggers_alert(self):
        self.run_check(4500).assert_called_once_with(self.alert.id, 4500)

    def test_inactive_alert_is_not_checked(self):
        self.alert.status = PriceAlert.Status.INACTIVE
        self.alert.save()
        self.run_check(4200).assert_not_called()

    def test_feed_failure_on_one_route_does_not_stop_the_others(self):
        other = PriceAlert.objects.create(
            user=self.alert.user, origin="BLR", destination="HYD", threshold_price=2000
        )

        def fake_get(url, params, timeout):
            if params["route"] == "DEL-BOM":
                raise requests.ConnectionError
            return price_response(1800)

        with (
            patch("pulse.tasks.requests.get", side_effect=fake_get),
            patch("pulse.tasks.send_notification.delay") as delay,
        ):
            check_prices()
        delay.assert_called_once_with(other.id, 1800)


class NotificationLogTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="testuser", password="testpass")
        self.alert = PriceAlert.objects.create(
            user=self.user,
            origin="DEL",
            destination="BOM",
            threshold_price=4500,
            status=PriceAlert.Status.ACTIVE,
        )

    def test_notification_log_created_with_correct_message(self):
        send_notification(self.alert.id, 4200)

        log = NotificationLog.objects.get()
        self.assertEqual(log.triggered_price, 4200)
        self.assertEqual(log.alert, self.alert)
        self.assertIn("DEL-BOM", log.message)
        self.assertIn("4200", log.message)
        self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, PriceAlert.Status.TRIGGERED)

    def test_duplicate_task_does_not_notify_twice(self):
        send_notification(self.alert.id, 4200)
        send_notification(self.alert.id, 4100)
        self.assertEqual(NotificationLog.objects.count(), 1)


class AlertScopingTest(APITestCase):
    def setUp(self):
        self.user1 = User.objects.create_user(username="user1", password="pass")
        self.user2 = User.objects.create_user(username="user2", password="pass")
        self.alert1 = PriceAlert.objects.create(
            user=self.user1, origin="DEL", destination="BOM", threshold_price=4500
        )
        self.alert2 = PriceAlert.objects.create(
            user=self.user2, origin="BLR", destination="HYD", threshold_price=2000
        )
        self.client.force_authenticate(self.user1)

    def test_user_only_sees_own_alerts(self):
        response = self.client.get("/api/alerts/")
        self.assertEqual([a["id"] for a in response.json()], [self.alert1.id])

    def test_user_cannot_deactivate_other_users_alert(self):
        response = self.client.delete(f"/api/alerts/{self.alert2.id}/")
        self.assertEqual(response.status_code, 404)
        self.alert2.refresh_from_db()
        self.assertEqual(self.alert2.status, PriceAlert.Status.ACTIVE)

    def test_delete_deactivates_without_removing_row(self):
        response = self.client.delete(f"/api/alerts/{self.alert1.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "inactive"})
        self.alert1.refresh_from_db()
        self.assertEqual(self.alert1.status, PriceAlert.Status.INACTIVE)

    def test_create_ignores_user_in_body(self):
        response = self.client.post(
            "/api/alerts/",
            {
                "origin": "del",
                "destination": "blr",
                "threshold_price": 5000,
                "user": self.user2.id,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        alert = PriceAlert.objects.get(id=response.json()["id"])
        self.assertEqual(alert.user, self.user1)
        self.assertEqual(alert.origin, "DEL")


class AuthTest(APITestCase):
    def test_register_ignores_role_in_body(self):
        response = self.client.post(
            "/api/auth/register/",
            {
                "username": "alice",
                "password": "securepass",
                "email": "alice@example.com",
                "role": "admin",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["role"], "user")

    def test_login_with_wrong_password_returns_401(self):
        User.objects.create_user(username="alice", password="securepass")
        response = self.client.post(
            "/api/auth/login/", {"username": "alice", "password": "wrong"}
        )
        self.assertEqual(response.status_code, 401)


class AdminSummaryTest(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="boss", password="pass")
        for status in ("active", "triggered"):
            PriceAlert.objects.create(
                user=self.user,
                origin="DEL",
                destination="BOM",
                threshold_price=4500,
                status=status,
            )
        PriceAlert.objects.create(
            user=self.user, origin="BLR", destination="HYD", threshold_price=2000
        )

    def test_anonymous_gets_401_and_regular_user_gets_403(self):
        self.assertEqual(self.client.get("/api/admin/summary/").status_code, 401)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get("/api/admin/summary/").status_code, 403)

    def test_admin_gets_stats(self):
        self.user.profile.role = UserProfile.Role.ADMIN
        self.user.profile.save()
        self.client.force_authenticate(self.user)
        self.assertEqual(
            self.client.get("/api/admin/summary/").json(),
            {
                "total_alerts": 3,
                "active_alerts": 2,
                "triggered_alerts": 1,
                "total_notifications": 0,
                "top_routes": [
                    {"route": "DEL-BOM", "alert_count": 2},
                    {"route": "BLR-HYD", "alert_count": 1},
                ],
            },
        )
