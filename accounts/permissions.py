from rest_framework.permissions import BasePermission

from .models import User


class HasRole(BasePermission):
    """Base class: allow only active, logged-in users whose role is in `allowed_roles`."""

    allowed_roles = ()

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active and user.role in self.allowed_roles)


class IsAdmin(HasRole):
    allowed_roles = (User.Role.ADMIN,)


class IsAuditorOrAdmin(HasRole):
    allowed_roles = (User.Role.AUDITOR, User.Role.ADMIN)


class IsTechnicianOrAdmin(HasRole):
    allowed_roles = (User.Role.TECHNICIAN, User.Role.ADMIN)
