"""WRITE side: the actions that change warehouse state. Views stay thin; rules live here."""
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import status

from config.api import ApiError

from .models import Pallet


def load_pallet(*, user, pallet_number, barcode, product_name, quantity, location):
    """Palletize at A1, then move to `location`. Input is already validated and normalised."""
    try:
        with transaction.atomic():
            return Pallet.objects.create(
                pallet_number=pallet_number,
                barcode=barcode,
                product_name=product_name,
                quantity=quantity,
                location=location,
                loaded_by=user,
            )
    except IntegrityError:
        # Someone else got there first (or the data clashes). Work out which rule was hit so
        # the technician gets a precise message instead of a generic failure.
        stored = Pallet.objects.filter(status=Pallet.Status.STORED)
        if stored.filter(location=location).exists():
            raise ApiError(
                "location_occupied",
                f"{location} is already occupied. Pick a free location.",
                status.HTTP_409_CONFLICT,
                fields={"location": [f"{location} is already occupied."]},
            )
        if stored.filter(pallet_number=pallet_number).exists():
            raise ApiError(
                "duplicate_pallet_number",
                f"Pallet number {pallet_number} is already in the warehouse.",
                status.HTTP_409_CONFLICT,
                fields={"pallet_number": ["This pallet number is already in the warehouse."]},
            )
        if stored.filter(barcode=barcode).exists():
            raise ApiError(
                "duplicate_barcode",
                f"Barcode {barcode} is already on a stored pallet.",
                status.HTTP_409_CONFLICT,
                fields={"barcode": ["This barcode is already on a stored pallet."]},
            )
        raise


def unload_location(*, user, location):
    """Return the pallet at `location` to A1; it leaves warehouse stock."""
    with transaction.atomic():
        try:
            # select_for_update locks the row on Postgres so two unloads can't both succeed.
            pallet = Pallet.objects.select_for_update().get(location=location, status=Pallet.Status.STORED)
        except Pallet.DoesNotExist:
            raise ApiError(
                "location_empty",
                f"{location} is already empty - nothing to unload. The map may have just changed.",
                status.HTTP_409_CONFLICT,
            )
        pallet.status = Pallet.Status.UNLOADED
        pallet.unloaded_at = timezone.now()
        pallet.unloaded_by = user
        pallet.save(update_fields=["status", "unloaded_at", "unloaded_by"])
    return pallet
