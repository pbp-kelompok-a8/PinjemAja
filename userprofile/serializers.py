import re

from django.contrib.auth.models import User
from django.db import transaction
from rest_framework import serializers

from .models import Profile, EWALLETS

MAX_AVATAR_SIZE = 2 * 1024 * 1024
ALLOWED_IMAGE_TYPES = {'image/jpeg', 'image/png', 'image/webp', 'image/gif'}
PAYMENT_FIELDS = ('payment_provider', 'payment_number', 'payment_holder')


def _avatar_url(profile, request):
    if not profile.avatar:
        return None
    url = profile.avatar.url
    # Cloudinary sudah absolut; fallback jika storage lokal
    if request is not None and url.startswith('/'):
        return request.build_absolute_uri(url)
    return url


class ProfileSerializer(serializers.ModelSerializer):
    """Profil milik sendiri (privat). Hanya untuk request.user."""
    user_id = serializers.IntegerField(source='user.id', read_only=True)
    username = serializers.CharField(source='user.username', read_only=True)
    email = serializers.EmailField(source='user.email')
    avatar = serializers.ImageField(write_only=True, required=False)
    avatar_url = serializers.SerializerMethodField()
    has_payment_info = serializers.BooleanField(read_only=True)
    joined = serializers.DateTimeField(source='created_at', read_only=True)

    class Meta:
        model = Profile
        fields = [
            'user_id', 'username', 'email', 'phone_number', 'bio',
            'avatar', 'avatar_url',
            'province', 'city', 'district', 'subdistrict', 'street_address',
            'payment_provider', 'payment_number', 'payment_holder',
            'has_payment_info', 'rating', 'joined',
        ]
        read_only_fields = ['rating']
        extra_kwargs = {
            'bio': {'max_length': 300},
            'street_address': {'max_length': 300},
        }

    def get_avatar_url(self, obj):
        return _avatar_url(obj, self.context.get('request'))

    def validate_email(self, value):
        value = value.strip().lower()
        qs = User.objects.filter(email__iexact=value)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.user_id)
        if qs.exists():
            raise serializers.ValidationError('Email sudah dipakai.')
        return value

    def validate_phone_number(self, value):
        value = value.strip()
        if not value:
            return value
        if not re.fullmatch(r'(\+62|62|0)8\d{8,11}', value):
            raise serializers.ValidationError('Nomor HP tidak valid (contoh: 081234567890).')
        qs = Profile.objects.filter(phone_number=value)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError('Nomor HP sudah dipakai.')
        return value

    def validate_bio(self, value):
        return value.strip()

    def validate_avatar(self, avatar):
        if avatar.size > MAX_AVATAR_SIZE:
            raise serializers.ValidationError('Ukuran foto maksimal 2 MB.')
        if getattr(avatar, 'content_type', None) not in ALLOWED_IMAGE_TYPES:
            raise serializers.ValidationError('Format foto harus JPG, PNG, WEBP, atau GIF.')
        return avatar

    def validate(self, attrs):
        # Aturan pembayaran hanya dicek bila salah satu field-nya dikirim
        if not any(f in attrs for f in PAYMENT_FIELDS):
            return attrs

        current = self.instance

        def value_of(field):
            if field in attrs:
                return attrs[field]
            return getattr(current, field, '') if current else ''

        provider = value_of('payment_provider') or ''
        number = re.sub(r'[\s-]', '', value_of('payment_number') or '')
        holder = re.sub(r'\s+', ' ', value_of('payment_holder') or '').strip()
        attrs.update(payment_provider=provider, payment_number=number, payment_holder=holder)

        if not (provider or number or holder):
            return attrs  # semuanya kosong = menghapus data pembayaran
        if not (provider and number and holder):
            raise serializers.ValidationError(
                'Lengkapi metode, nomor, dan nama pemilik, atau kosongkan semuanya.'
            )

        errors = {}
        if provider in EWALLETS:
            if not re.fullmatch(r'08\d{8,11}', number):
                errors['payment_number'] = 'Nomor e-wallet harus nomor HP (contoh: 081234567890).'
        elif not re.fullmatch(r'\d{10,16}', number):
            errors['payment_number'] = 'Nomor rekening harus 10-16 digit angka.'
        if not re.fullmatch(r"[A-Za-z .'-]{3,100}", holder):
            errors['payment_holder'] = 'Nama pemilik hanya huruf, minimal 3 karakter.'
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    @transaction.atomic
    def update(self, instance, validated_data):
        user_data = validated_data.pop('user', {})
        if 'email' in user_data:
            instance.user.email = user_data['email']
            instance.user.save(update_fields=['email'])

        old_avatar = instance.avatar.name if instance.avatar else None
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        new_avatar = instance.avatar.name if instance.avatar else None
        if old_avatar and 'avatar' in validated_data and old_avatar != new_avatar:
            instance.avatar.storage.delete(old_avatar)
        return instance


class PublicProfileSerializer(serializers.ModelSerializer):
    """Profil publik: whitelist data aman. Alamat detail & pembayaran TIDAK ada."""
    user_id = serializers.IntegerField(source='user.id', read_only=True)
    username = serializers.CharField(source='user.username', read_only=True)
    avatar_url = serializers.SerializerMethodField()
    joined = serializers.DateTimeField(source='created_at', read_only=True)

    class Meta:
        model = Profile
        fields = ['user_id', 'username', 'avatar_url', 'bio', 'rating', 'joined', 'city']

    def get_avatar_url(self, obj):
        return _avatar_url(obj, self.context.get('request'))