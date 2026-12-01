from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .layout import STORAGE_LOCATIONS


class Pallet(models.Model):
    """One pallet's whole life: loaded -> (stored) -> unloaded.

    We never delete a pallet on unload; we mark it `unloaded`. That keeps history, and the
    occupancy chart is computed from loaded_at / unloaded_at.
    `location` is the storage location it was placed in (kept after unload for history).
    """

    class Status(models.TextChoices):
        STORED = "stored", "Stored"
        UNLOADED = "unloaded", "Unloaded"

    pallet_number = models.CharField(max_length=32)
    barcode = models.CharField(max_length=48)
    product_name = models.CharField(max_length=100)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(100000)])
    location = models.CharField(max_length=2)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.STORED)
    loaded_at = models.DateTimeField(default=timezone.now)
    loaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    unloaded_at = models.DateTimeField(null=True, blank=True)
    unloaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-loaded_at"]
        constraints = [
            # The database itself refuses two stored pallets in one location / with the same
            # number / the same barcode, even if two requests arrive at the same instant.
            models.UniqueConstraint(
                fields=["location"], condition=Q(status="stored"), name="uniq_stored_pallet_per_location"
            ),
            models.UniqueConstraint(
                fields=["pallet_number"], condition=Q(status="stored"), name="uniq_stored_pallet_number"
            ),
            models.UniqueConstraint(
                fields=["barcode"], condition=Q(status="stored"), name="uniq_stored_barcode"
            ),
            models.CheckConstraint(condition=Q(quantity__gte=1), name="pallet_quantity_positive"),
            models.CheckConstraint(
                condition=Q(location__in=STORAGE_LOCATIONS), name="pallet_location_is_storage"
            ),
            models.CheckConstraint(
                condition=(Q(status="stored", unloaded_at__isnull=True))
                | (Q(status="unloaded", unloaded_at__isnull=False)),
                name="pallet_status_matches_unloaded_at",
            ),
        ]

    def __str__(self):
        return f"{self.pallet_number} @ {self.location} ({self.status})"


class Shuttle(models.Model):
    """The single shuttle. Values are read-only in this app (no editing or simulation)."""

    class Status(models.TextChoices):
        IDLE = "idle", "Idle"
        MOVING = "moving", "Moving"
        CHARGING = "charging", "Charging"
        OFFLINE = "offline", "Offline"

    identifier = models.CharField(max_length=32, unique=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.IDLE)
    battery_percent = models.PositiveSmallIntegerField(validators=[MinValueValidator(0), MaxValueValidator(100)])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(battery_percent__lte=100), name="shuttle_battery_max_100"),
        ]

    def __str__(self):
        return self.identifier
