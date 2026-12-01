import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework import authentication, exceptions

from .models import AuthToken

INVALID = "Your session is invalid or has expired. Please log in again."


def hash_token(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def issue_token(user):
    """Create a new session token for `user` and return the raw value (shown once)."""
    AuthToken.objects.filter(user=user, expires_at__lte=timezone.now()).delete()
    raw = secrets.token_urlsafe(32)
    AuthToken.objects.create(
        key_hash=hash_token(raw),
        user=user,
        expires_at=timezone.now() + timedelta(hours=settings.TOKEN_TTL_HOURS),
    )
    return raw


class BearerTokenAuthentication(authentication.BaseAuthentication):
    """Reads `Authorization: Bearer <token>`. Many sessions per user are allowed."""

    def authenticate(self, request):
        parts = authentication.get_authorization_header(request).split()
        if not parts or parts[0].lower() != b"bearer":
            return None  # no credentials: let the permission class decide (-> 401)
        if len(parts) != 2:
            raise exceptions.AuthenticationFailed("Invalid Authorization header.")
        try:
            raw = parts[1].decode()
        except UnicodeError:
            raise exceptions.AuthenticationFailed("Invalid Authorization header.")
        try:
            token = AuthToken.objects.select_related("user").get(pk=hash_token(raw))
        except AuthToken.DoesNotExist:
            raise exceptions.AuthenticationFailed(INVALID)
        if token.expires_at <= timezone.now() or not token.user.is_active:
            token.delete()
            raise exceptions.AuthenticationFailed(INVALID)
        return token.user, token

    def authenticate_header(self, request):
        return "Bearer"  # makes DRF answer 401 (not 403) when credentials are missing/bad
