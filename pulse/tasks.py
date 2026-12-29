import logging

import requests
from celery import shared_task
from django.conf import settings
from django.db import transaction

from .models import NotificationLog, PriceAlert

logger = logging.getLogger(__name__)


@shared_task
def check_prices():
    active_alerts = PriceAlert.objects.filter(status=PriceAlert.Status.ACTIVE)
    routes = active_alerts.values_list("origin", "destination").distinct()

    for origin, destination in routes:
        route = f"{origin}-{destination}"
        try:
            response = requests.get(
                settings.PRICE_FEED_URL, params={"route": route}, timeout=5
            )
        except requests.RequestException as exc:
            # One failed call must not stop the remaining routes
            logger.warning("Price feed call failed for %s: %s", route, exc)
            continue
        if response.status_code != 200:
            logger.warning(
                "Price feed returned %s for %s", response.status_code, route
            )
            continue
        current_price = response.json().get("price")

        for alert in active_alerts.filter(origin=origin, destination=destination):
            if current_price <= alert.threshold_price:
                send_notification.delay(alert.id, current_price)


@shared_task
def send_notification(alert_id, triggered_price):
    with transaction.atomic():
        # Lock and re-check: the alert may have been triggered or deactivated
        # between being queued and this task running
        alert = (
            PriceAlert.objects.select_for_update()
            .filter(id=alert_id, status=PriceAlert.Status.ACTIVE)
            .first()
        )
        if alert is None:
            return
        NotificationLog.objects.create(
            alert=alert,
            triggered_price=triggered_price,
            message=(
                f"Price alert triggered! {alert.origin}-{alert.destination} "
                f"is now ₹{triggered_price}, which meets your threshold of "
                f"₹{alert.threshold_price}"
            ),
        )
        alert.status = PriceAlert.Status.TRIGGERED
        alert.save(update_fields=["status"])
