from django.db.models import Q
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAuditorOrAdmin, IsTechnicianOrAdmin
from config.api import ApiError

from . import selectors, services
from .layout import InvalidLocation, parse_storage_location
from .models import Pallet, Shuttle
from .serializers import LoadPalletSerializer, PalletSerializer, ShuttleSerializer


# Any logged-in role may use the views below (the default permission is "is authenticated").

class MapView(APIView):
    def get(self, request):
        return Response(selectors.build_map())


class PalletListView(APIView):
    """?status=stored (default) | unloaded | all, ?search=, ?limit= (1-200)."""

    def get(self, request):
        wanted = request.query_params.get("status", "stored")
        if wanted not in ("stored", "unloaded", "all"):
            raise ApiError("invalid_filter", "status must be stored, unloaded or all.")
        try:
            limit = max(1, min(int(request.query_params.get("limit", 100)), 200))
        except ValueError:
            raise ApiError("invalid_filter", "limit must be a whole number.")
        pallets = Pallet.objects.select_related("loaded_by", "unloaded_by")
        if wanted != "all":
            pallets = pallets.filter(status=wanted)
        search = request.query_params.get("search", "").strip()
        if search:
            pallets = pallets.filter(
                Q(pallet_number__icontains=search) | Q(barcode__icontains=search)
                | Q(product_name__icontains=search) | Q(location__iexact=search)
            )
        return Response(PalletSerializer(pallets[:limit], many=True).data)


class PalletDetailView(generics.RetrieveAPIView):
    queryset = Pallet.objects.select_related("loaded_by", "unloaded_by")
    serializer_class = PalletSerializer


class ShuttleView(APIView):
    def get(self, request):
        shuttle = Shuttle.objects.order_by("id").first()
        if shuttle is None:
            raise ApiError("shuttle_not_found", "No shuttle is configured.", status.HTTP_404_NOT_FOUND)
        return Response(ShuttleSerializer(shuttle).data)


# Technician + admin only.

class LoadPalletView(APIView):
    permission_classes = [IsTechnicianOrAdmin]

    def post(self, request):
        data = LoadPalletSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        pallet = services.load_pallet(user=request.user, **data.validated_data)
        return Response(PalletSerializer(pallet).data, status=status.HTTP_201_CREATED)


class UnloadView(APIView):
    permission_classes = [IsTechnicianOrAdmin]

    def post(self, request, code):
        try:
            location = parse_storage_location(code)
        except InvalidLocation as exc:
            raise ApiError("invalid_location", str(exc))
        pallet = services.unload_location(user=request.user, location=location)
        return Response(PalletSerializer(pallet).data)


# Auditor + admin only.

class DashboardView(APIView):
    permission_classes = [IsAuditorOrAdmin]

    def get(self, request):
        return Response(selectors.build_dashboard())
