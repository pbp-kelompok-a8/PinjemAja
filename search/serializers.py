from rest_framework import serializers

from item.models import Item
from .models import SearchHistory


class SearchItemSerializer(serializers.ModelSerializer):
    """Serializer publik barang untuk hasil pencarian & filter mobile."""

    id = serializers.UUIDField(format='hex_verbose', read_only=True)
    category_display = serializers.CharField(source='get_category_display', read_only=True)
    condition_display = serializers.CharField(source='get_condition_display', read_only=True)
    price = serializers.SerializerMethodField()
    formatted_price = serializers.SerializerMethodField()
    location = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    status_display = serializers.SerializerMethodField()
    is_available = serializers.SerializerMethodField()
    image_url = serializers.SerializerMethodField()
    owner_id = serializers.IntegerField(source='owner.id', read_only=True)
    owner_username = serializers.CharField(source='owner.username', read_only=True)

    class Meta:
        model = Item
        fields = [
            'id',
            'name',
            'description',
            'category',
            'category_display',
            'price',
            'formatted_price',
            'location',
            'condition',
            'condition_display',
            'status',
            'status_display',
            'is_available',
            'image_url',
            'owner_id',
            'owner_username',
            'created_at',
        ]

    def get_price(self, obj):
        return float(obj.price)

    def get_formatted_price(self, obj):
        return f"Rp{int(obj.price):,}".replace(',', '.')

    def get_location(self, obj):
        profile = getattr(obj.owner, 'profile', None)
        city = (profile.city if profile else '').strip()
        return city.title() if city else 'Lokasi belum diatur'

    def _resolve_display_status(self, obj):
        if hasattr(obj, 'has_approved_tx') and hasattr(obj, 'has_pending_tx'):
            if obj.has_approved_tx:
                return 'dipinjam'
            if obj.has_pending_tx:
                return 'pending'
            return obj.status
        return obj.display_status

    def get_status(self, obj):
        return self._resolve_display_status(obj)

    def get_status_display(self, obj):
        status_map = {
            'tersedia': 'Tersedia',
            'dipinjam': 'Terpinjam',
            'pending': 'Menunggu Konfirmasi',
            'tidak_tersedia': 'Tidak Tersedia',
        }
        return status_map.get(self._resolve_display_status(obj), 'Tidak Tersedia')

    def get_is_available(self, obj):
        return self._resolve_display_status(obj) == 'tersedia'

    def get_image_url(self, obj):
        images = list(obj.images.all())
        cover = images[0] if images else None
        if not cover or not cover.image:
            return None
        try:
            url = cover.image.url
        except Exception:
            # Fallback ke MEDIA_URL lokal jika Cloudinary belum dikonfigurasi di env lokal
            from django.conf import settings
            media_url = getattr(settings, 'MEDIA_URL', '/media/')
            url = f"{media_url.rstrip('/')}/{cover.image.name.lstrip('/')}"
        if url.startswith('http://') or url.startswith('https://'):
            return url
        request = self.context.get('request')
        return request.build_absolute_uri(url) if request else url


class SearchHistorySerializer(serializers.ModelSerializer):
    """Serializer riwayat kata kunci pencarian pengguna."""

    class Meta:
        model = SearchHistory
        fields = ['id', 'keyword', 'created_at']
