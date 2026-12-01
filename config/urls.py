from django.db import connection
from django.http import JsonResponse
from django.urls import include, path


def health(request):
    """Unauthenticated readiness probe: proves the app is up and the database answers."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:  # noqa: BLE001 - any DB failure means "not ready"
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("health/", health),
    path("api/", include("accounts.urls")),
    path("api/", include("warehouse.urls")),
]
