"""READ side: builds the data the screens need (map, dashboard). Never changes anything."""
from datetime import datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from .layout import COLUMNS, ROWS, TOTAL_STORAGE, TRANSFER_POINT
from .models import Pallet
from .serializers import DashboardPalletSerializer, PalletSerializer


def build_map():
    stored = {
        p.location: p
        for p in Pallet.objects.filter(status=Pallet.Status.STORED).select_related("loaded_by", "unloaded_by")
    }
    cells = []
    for row in ROWS:
        for col in COLUMNS:
            code = f"{col}{row}"
            if code == TRANSFER_POINT:
                cells.append({"code": code, "column": col, "row": row, "type": "transfer", "occupied": False, "pallet": None})
                continue
            pallet = stored.get(code)
            cells.append({
                "code": code, "column": col, "row": row, "type": "storage",
                "occupied": pallet is not None,
                "pallet": PalletSerializer(pallet).data if pallet else None,
            })
    return {
        "columns": list(COLUMNS),
        "rows": list(ROWS),
        "cells": cells,
        "summary": {"total_storage": TOTAL_STORAGE, "occupied": len(stored), "free": TOTAL_STORAGE - len(stored)},
        "server_time": timezone.now(),
    }


def _day_bounds(day):
    start = timezone.make_aware(datetime.combine(day, time.min))
    end = timezone.make_aware(datetime.combine(day, time.max))
    return start, end


def occupancy_history(days=7, now=None):
    """End-of-day occupancy for the last `days` days (oldest first, today last).

    A pallet counts as occupying a location at moment T if loaded_at <= T and it was not
    unloaded by T. For past days T = 23:59:59 local time. For today T = now, so the last
    point always equals the live numbers on the dashboard.
    """
    now = now or timezone.now()
    today = timezone.localdate(now)
    history = []
    for offset in range(days - 1, -1, -1):
        day = today - timedelta(days=offset)
        start, end_of_day = _day_bounds(day)
        as_of = now if offset == 0 else end_of_day
        occupied = (
            Pallet.objects.filter(loaded_at__lte=as_of)
            .filter(Q(unloaded_at__isnull=True) | Q(unloaded_at__gt=as_of))
            .count()
        )
        history.append({
            "date": day.isoformat(),
            "as_of": as_of,
            "occupied": occupied,
            "free": TOTAL_STORAGE - occupied,
            "loaded": Pallet.objects.filter(loaded_at__gte=start, loaded_at__lte=as_of).count(),
            "unloaded": Pallet.objects.filter(unloaded_at__gte=start, unloaded_at__lte=as_of).count(),
        })
    return history


def _recent_activity(limit=10):
    events = []
    for p in Pallet.objects.select_related("loaded_by").order_by("-loaded_at")[:limit]:
        events.append({"action": "load", "at": p.loaded_at, "pallet_number": p.pallet_number,
                       "location": p.location, "user": p.loaded_by.username if p.loaded_by else None})
    unloads = Pallet.objects.filter(unloaded_at__isnull=False).select_related("unloaded_by").order_by("-unloaded_at")[:limit]
    for p in unloads:
        events.append({"action": "unload", "at": p.unloaded_at, "pallet_number": p.pallet_number,
                       "location": p.location, "user": p.unloaded_by.username if p.unloaded_by else None})
    events.sort(key=lambda e: e["at"], reverse=True)
    return events[:limit]


def build_dashboard():
    now = timezone.now()
    stored = list(Pallet.objects.filter(status=Pallet.Status.STORED).select_related("loaded_by").order_by("location"))
    occupied = len(stored)
    today_start, _ = _day_bounds(timezone.localdate(now))
    oldest = min(stored, key=lambda p: p.loaded_at, default=None)
    context = {"now": now}
    return {
        "generated_at": now,
        "stats": {
            "total_storage": TOTAL_STORAGE,
            "occupied": occupied,
            "free": TOTAL_STORAGE - occupied,
            "utilisation_percent": round(occupied / TOTAL_STORAGE * 100, 1),
            "total_quantity": sum(p.quantity for p in stored),
            "loaded_today": Pallet.objects.filter(loaded_at__gte=today_start).count(),
            "unloaded_today": Pallet.objects.filter(unloaded_at__gte=today_start).count(),
        },
        "history": occupancy_history(7, now),
        "oldest_pallet": DashboardPalletSerializer(oldest, context=context).data if oldest else None,
        "pallets": DashboardPalletSerializer(stored, many=True, context=context).data,
        "recent_activity": _recent_activity(),
    }
