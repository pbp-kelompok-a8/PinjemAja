from django.contrib.auth import authenticate, login, logout
from django.shortcuts import get_object_or_404
from rest_framework.authtoken.models import Token
from rest_framework.decorators import (
    api_view, permission_classes, parser_classes, throttle_classes,
)
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .forms import RegisterForm
from .models import Profile
from .serializers import ProfileSerializer, PublicProfileSerializer
from .throttles import LoginThrottle, RegisterThrottle, AccountDeleteThrottle

def _user_payload(user):
    return {"id": user.id, "username": user.username, "email": user.email}

def _invalid(errors):
    return Response({
        "status": False,
        "message": "Data tidak valid.",
        "errors": errors,
    }, status=400)

@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([RegisterThrottle])
def api_register(request):
    if not isinstance(request.data, dict):
        return _invalid({"non_field_errors": ["Body harus berupa objek."]})
    form = RegisterForm(request.data)
    if not form.is_valid():
        return Response({
            "status": False,
            "message": "Registrasi gagal.",
            "errors": {k: list(v) for k, v in form.errors.items()},
        }, status=400)
    user = form.save()
    login(request, user)
    token, _ = Token.objects.get_or_create(user=user)
    return Response({
        "status": True,
        "message": "Registrasi berhasil.",
        "username": user.username,
        "user": _user_payload(user),
        "token": token.key,
    }, status=201)


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginThrottle])
def api_login(request):
    if not isinstance(request.data, dict):
        return _invalid({"non_field_errors": ["Body harus berupa objek."]})
    username = request.data.get("username")
    password = request.data.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        return _invalid({"username": ["Wajib berupa teks."],
                         "password": ["Wajib berupa teks."]})
    user = authenticate(request, username=username, password=password)
    if user is None:
        return Response({
            "status": False,
            "message": "Username atau password salah, atau akun tidak aktif.",
        }, status=401)
    login(request, user)
    token, _ = Token.objects.get_or_create(user=user)
    return Response({
        "status": True,
        "message": "Login berhasil.",
        "username": user.username,
        "user": _user_payload(user),
        "token": token.key,
    })


@api_view(["POST"])
@permission_classes([AllowAny])
def api_logout(request):
    if request.user.is_authenticated:
        Token.objects.filter(user=request.user).delete()
    logout(request)
    return Response({"status": True, "message": "Logout berhasil."})


@api_view(["GET"])
@permission_classes([AllowAny])
def api_status(request):
    if request.user.is_authenticated:
        return Response({"status": True, "is_authenticated": True,
                         "user": _user_payload(request.user)})
    return Response({"status": True, "is_authenticated": False})

def _flatten_errors(serializer):
    return {k: [str(e) for e in v] for k, v in serializer.errors.items()}


@api_view(["GET", "PATCH"])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def api_profile_me(request):
    """Profil milik sendiri. Default permission: IsAuthenticated."""
    profile, _ = Profile.objects.select_related("user").get_or_create(user=request.user)

    if request.method == "GET":
        data = ProfileSerializer(profile, context={"request": request}).data
        return Response({"status": True, "profile": data})

    serializer = ProfileSerializer(
        profile, data=request.data, partial=True, context={"request": request}
    )
    if not serializer.is_valid():
        return Response({
            "status": False,
            "message": "Data profil tidak valid.",
            "errors": _flatten_errors(serializer),
        }, status=400)
    profile = serializer.save()
    return Response({
        "status": True,
        "message": "Profil berhasil disimpan.",
        "profile": ProfileSerializer(profile, context={"request": request}).data,
    })


@api_view(["GET"])
@permission_classes([AllowAny])
def api_profile_public(request, user_id):
    profile = get_object_or_404(
        Profile.objects.select_related("user"), user__id=user_id, user__is_active=True
    )
    data = PublicProfileSerializer(profile, context={"request": request}).data
    return Response({"status": True, "profile": data})


@api_view(["DELETE"])
def api_profile_avatar_delete(request):
    profile, _ = Profile.objects.select_related("user").get_or_create(user=request.user)
    if profile.avatar:
        profile.avatar.delete(save=False)
        profile.avatar = None
        profile.save(update_fields=["avatar"])
        message = "Foto profil berhasil dihapus."
    else:
        message = "Belum ada foto profil untuk dihapus."
    return Response({
        "status": True,
        "message": message,
        "profile": ProfileSerializer(profile, context={"request": request}).data,
    })


@api_view(["POST"])
@throttle_classes([AccountDeleteThrottle])
def api_account_delete(request):
    """Body: {"password": "...", "permanent": true/false}"""
    user = request.user

    password = request.data.get("password")
    if not isinstance(password, str) or not user.check_password(password):
        return Response({"status": False, "message": "Password salah."}, status=400)

    raw = request.data.get("permanent", False)
    if isinstance(raw, bool):
        permanent = raw
    elif isinstance(raw, str) and raw.lower() in ("true", "false"):
        permanent = raw.lower() == "true"
    else:
        return Response({
            "status": False,
            "message": "Data tidak valid.",
            "errors": {"permanent": ["Harus true atau false."]},
        }, status=400)

    if permanent:
        profile = Profile.objects.filter(user=user).first()
        if profile and profile.avatar:
            profile.avatar.delete(save=False)
        logout(request)
        user.delete()
        return Response({"status": True, "message": "Akun dihapus permanen."})

    user.is_active = False
    user.save(update_fields=["is_active"])
    Token.objects.filter(user=user).delete()
    logout(request)
    return Response({"status": True, "message": "Akun dinonaktifkan."})