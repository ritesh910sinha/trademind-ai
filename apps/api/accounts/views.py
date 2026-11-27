import hashlib

from django.contrib.auth import authenticate, login, logout
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import exceptions, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, ScopedRateThrottle
from rest_framework.views import APIView

from audit.services import record_audit

from .models import normalize_email_address
from .serializers import LoginSerializer, serialize_me


class CsrfView(APIView):
    """Sets the CSRF cookie the web app must echo in X-CSRFToken on unsafe requests."""

    permission_classes = [AllowAny]

    @method_decorator(ensure_csrf_cookie)
    def get(self, request):
        return Response({"csrf_token": get_token(request)})


class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle, AnonRateThrottle]
    throttle_scope = "login"

    @method_decorator(csrf_protect)
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = normalize_email_address(serializer.validated_data["email"])
        user = authenticate(request, username=email, password=serializer.validated_data["password"])
        if user is None:
            # Never log the raw email of a failed attempt; a hash still allows correlation.
            record_audit(
                "auth.login_failed",
                request=request,
                metadata={"email_sha256": hashlib.sha256(email.encode()).hexdigest()},
            )
            raise exceptions.AuthenticationFailed("Invalid email or password.", code="invalid_credentials")
        login(request, user)
        record_audit("auth.login", request=request, actor=user, subject=user)
        return Response(serialize_me(user))


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        record_audit("auth.logout", request=request, actor=request.user, subject=request.user)
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        return Response(serialize_me(request.user))
