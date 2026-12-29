import random

from django.contrib.auth import authenticate
from django.db.models import Count, Q, Value
from django.db.models.functions import Concat
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import AccessToken

from .models import NotificationLog, PriceAlert
from .permissions import IsAdminUser
from .serializers import LoginSerializer, PriceAlertSerializer, RegisterSerializer

MOCK_PRICES = {
    "DEL-BOM": (3000, 7000),
    "BLR-HYD": (1500, 4000),
    "DEL-BLR": (4000, 9000),
    "BOM-GOA": (2000, 5000),
}

TOP_ROUTES_LIMIT = 5


def auth_payload(user):
    return {
        "username": user.username,
        "access": str(AccessToken.for_user(user)),
        "role": user.profile.role,
    }


class RegisterView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(auth_payload(user), status=status.HTTP_201_CREATED)


class LoginView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate(request, **serializer.validated_data)
        if user is None:
            return Response(
                {"detail": "Invalid credentials."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        return Response(auth_payload(user))


class PriceAlertListCreateView(generics.ListCreateAPIView):
    serializer_class = PriceAlertSerializer

    def get_queryset(self):
        return PriceAlert.objects.filter(user=self.request.user).order_by(
            "-created_at"
        )

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class PriceAlertDetailView(APIView):
    def delete(self, request, id):
        alert = get_object_or_404(PriceAlert, id=id)
        if alert.user != request.user:
            # Same response as a missing alert, so ids can't be probed
            raise Http404
        alert.status = PriceAlert.Status.INACTIVE
        alert.save(update_fields=["status"])
        return Response({"status": alert.status})


@require_GET
def get_flight_price(request):
    route = request.GET.get("route", "")
    price_range = MOCK_PRICES.get(route)
    if not price_range:
        return JsonResponse({"error": "Route not found"}, status=404)
    price = random.randint(*price_range)
    return JsonResponse({"route": route, "price": price})


class AdminSummaryView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request):
        summary = PriceAlert.objects.aggregate(
            total_alerts=Count("id"),
            active_alerts=Count("id", filter=Q(status=PriceAlert.Status.ACTIVE)),
            triggered_alerts=Count("id", filter=Q(status=PriceAlert.Status.TRIGGERED)),
        )
        summary.update(
            NotificationLog.objects.aggregate(total_notifications=Count("id"))
        )
        summary["top_routes"] = list(
            PriceAlert.objects.values("origin", "destination")
            .annotate(
                route=Concat("origin", Value("-"), "destination"),
                alert_count=Count("id"),
            )
            .order_by("-alert_count", "route")
            .values("route", "alert_count")[:TOP_ROUTES_LIMIT]
        )
        return Response(summary)
