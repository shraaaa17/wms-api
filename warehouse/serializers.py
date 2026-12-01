import re

from rest_framework import serializers

from .layout import InvalidLocation, parse_storage_location
from .models import Pallet, Shuttle

PALLET_NUMBER_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]*$")
BARCODE_RE = re.compile(r"^[A-Z0-9._-]+$")


class PalletSerializer(serializers.ModelSerializer):
    loaded_by = serializers.SlugRelatedField(slug_field="username", read_only=True)
    unloaded_by = serializers.SlugRelatedField(slug_field="username", read_only=True)

    class Meta:
        model = Pallet
        fields = [
            "id", "pallet_number", "barcode", "product_name", "quantity", "location",
            "status", "loaded_at", "loaded_by", "unloaded_at", "unloaded_by",
        ]
        read_only_fields = fields


class DashboardPalletSerializer(PalletSerializer):
    age_hours = serializers.SerializerMethodField()

    class Meta(PalletSerializer.Meta):
        fields = PalletSerializer.Meta.fields + ["age_hours"]
        read_only_fields = fields

    def get_age_hours(self, pallet):
        return round((self.context["now"] - pallet.loaded_at).total_seconds() / 3600, 1)


class LoadPalletSerializer(serializers.Serializer):
    """Checks the *shape* of the input. Rules about warehouse *state* live in services.py."""

    pallet_number = serializers.CharField(max_length=32)
    barcode = serializers.CharField(min_length=4, max_length=48)
    product_name = serializers.CharField(max_length=100)
    quantity = serializers.IntegerField(min_value=1, max_value=100000)
    location = serializers.CharField(max_length=10)

    def validate_pallet_number(self, value):
        value = value.upper()  # PLT-1 and plt-1 are the same pallet
        if not PALLET_NUMBER_RE.match(value):
            raise serializers.ValidationError("Use letters, numbers, dot, dash or underscore only.")
        return value

    def validate_barcode(self, value):
        value = value.upper()
        if not BARCODE_RE.match(value):
            raise serializers.ValidationError("Use letters, numbers, dot, dash or underscore only.")
        return value

    def validate_location(self, value):
        try:
            return parse_storage_location(value)
        except InvalidLocation as exc:
            raise serializers.ValidationError(str(exc))


class ShuttleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shuttle
        fields = ["identifier", "status", "battery_percent", "updated_at"]
        read_only_fields = fields
