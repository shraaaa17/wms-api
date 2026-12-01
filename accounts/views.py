from django.conf import settings
from django.contrib.auth import authenticate
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from config.api import ApiError

from .authentication import issue_token
from .models import User
from .permissions import IsAdmin
from .serializers import (
    LoginSerializer,
    SetPasswordSerializer,
    UserCreateSerializer,
    UserSerializer,
    UserUpdateSerializer,
)


class LoginView(APIView):
    authentication_classes = []  # a stale token in the header must not block logging in
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"  # slows down password guessing

    def post(self, request):
        data = LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = authenticate(
            request, username=data.validated_data["username"].strip(), password=data.validated_data["password"]
        )
        if user is None:  # wrong password, unknown user and deactivated user all look the same
            raise ApiError("invalid_credentials", "Invalid username or password.", status.HTTP_401_UNAUTHORIZED)
        return Response(
            {
                "token": issue_token(user),
                "expires_in_hours": settings.TOKEN_TTL_HOURS,
                "user": UserSerializer(user).data,
            }
        )


class LogoutView(APIView):
    def post(self, request):
        request.auth.delete()  # revoke only this session
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


class UserViewSet(viewsets.GenericViewSet):
    """Admin-only user management. Admin accounts themselves are protected: they can't be
    edited, demoted or deactivated here (only their own password can be changed)."""

    queryset = User.objects.order_by("username")
    permission_classes = [IsAdmin]

    @staticmethod
    def _protect_admin(target):
        if target.role == User.Role.ADMIN:
            raise ApiError("admin_protected", "Admin accounts cannot be changed here.", status.HTTP_403_FORBIDDEN)

    def list(self, request):
        return Response(UserSerializer(self.get_queryset(), many=True).data)

    def create(self, request):
        data = UserCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = User.objects.create_user(**data.validated_data)
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        target = self.get_object()
        self._protect_admin(target)
        data = UserUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        for field, value in data.validated_data.items():
            setattr(target, field, value)
        target.save()
        if not target.is_active:
            target.auth_tokens.all().delete()
        return Response(UserSerializer(target).data)

    def destroy(self, request, pk=None):
        """'Remove access' = deactivate + end all sessions. History (who loaded what) stays intact."""
        target = self.get_object()
        self._protect_admin(target)
        target.is_active = False
        target.save(update_fields=["is_active"])
        target.auth_tokens.all().delete()
        return Response(UserSerializer(target).data)

    @action(detail=True, methods=["post"], url_path="set-password")
    def set_password(self, request, pk=None):
        target = self.get_object()
        if target.role == User.Role.ADMIN and target.pk != request.user.pk:
            self._protect_admin(target)
        data = SetPasswordSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        target.set_password(data.validated_data["password"])
        target.save(update_fields=["password"])
        sessions = target.auth_tokens.all()
        if target.pk == request.user.pk:
            sessions = sessions.exclude(pk=request.auth.pk)  # keep the admin's current session
        sessions.delete()  # a password reset signs the user out everywhere else
        return Response({"detail": "Password updated."})
