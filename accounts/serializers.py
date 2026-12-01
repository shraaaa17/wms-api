import re

from rest_framework import serializers

from .models import User

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")
ASSIGNABLE_ROLES = [User.Role.AUDITOR, User.Role.TECHNICIAN]  # admins are never created via the API


def validate_password_policy(value):
    if not 12 <= len(value) <= 128:
        raise serializers.ValidationError("Password must be 12 to 128 characters long.")
    if any(ch.isspace() for ch in value):
        raise serializers.ValidationError("Password must not contain spaces.")
    return value


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "role", "is_active", "date_joined", "last_login"]
        read_only_fields = fields


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=256, trim_whitespace=False)


class UserCreateSerializer(serializers.Serializer):
    username = serializers.CharField()
    password = serializers.CharField(trim_whitespace=False, validators=[validate_password_policy])
    role = serializers.ChoiceField(choices=ASSIGNABLE_ROLES)

    def validate_username(self, value):
        if not USERNAME_RE.match(value):
            raise serializers.ValidationError(
                "Username must be 3-50 characters: letters, numbers, dot, dash or underscore."
            )
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("This username is already taken.")
        return value


class UserUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=ASSIGNABLE_ROLES, required=False)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide role and/or is_active.")
        return attrs


class SetPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(trim_whitespace=False, validators=[validate_password_policy])
