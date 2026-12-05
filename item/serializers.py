from decimal import Decimal

from django.core.validators import RegexValidator
from django.db import transaction
from django.db.models import Max
from rest_framework import serializers

from .forms import MAX_IMAGE_SIZE, MAX_IMAGES, MAX_PRICE
from .models import Item, ItemImage


def _file_url(request, file_field):
    """URL absolut untuk file media (Flutter butuh URL penuh, bukan path relatif)."""
    if not file_field:
        return None
    url = file_field.url
    return request.build_absolute_uri(url) if request is not None else url


class ItemListSerializer(serializers.ModelSerializer):
    """Ringkasan barang untuk daftar/kartu. Hanya data publik."""

    price = serializers.SerializerMethodField()
    category_display = serializers.CharField(source='get_category_display', read_only=True)
    city = serializers.CharField(source='location', read_only=True)
    display_status = serializers.SerializerMethodField()
    image_url = serializers.SerializerMethodField()
    owner_id = serializers.IntegerField(read_only=True)
    owner_username = serializers.CharField(source='owner.username', read_only=True)

    class Meta:
        model = Item
        fields = [
            'id', 'name', 'price', 'category', 'category_display', 'city',
            'status', 'display_status', 'image_url',
            'owner_id', 'owner_username', 'created_at',
        ]
        read_only_fields = fields

    def get_price(self, obj):
        return int(obj.price)

    def get_display_status(self, obj):
        if hasattr(obj, 'has_approved_tx'):
            if obj.has_approved_tx:
                return 'dipinjam'
            if obj.has_pending_tx:
                return 'pending'
            return obj.status
        return obj.display_status

    def get_image_url(self, obj):
        images = list(obj.images.all())  # pakai hasil prefetch, bukan query baru
        if not images:
            return None
        return _file_url(self.context.get('request'), images[0].image)


class ItemDetailSerializer(ItemListSerializer):
    """Detail 1 barang: semua foto carousel + info publik pemilik."""

    condition_display = serializers.CharField(source='get_condition_display', read_only=True)
    latitude = serializers.SerializerMethodField()
    longitude = serializers.SerializerMethodField()
    images = serializers.SerializerMethodField()
    owner = serializers.SerializerMethodField()
    is_owner = serializers.SerializerMethodField()

    class Meta(ItemListSerializer.Meta):
        fields = ItemListSerializer.Meta.fields + [
            'description', 'condition', 'condition_display',
            'latitude', 'longitude', 'images', 'owner', 'is_owner', 'updated_at',
        ]
        read_only_fields = fields

    def get_latitude(self, obj):
        return round(obj.latitude, 2) if obj.latitude is not None else None

    def get_longitude(self, obj):
        return round(obj.longitude, 2) if obj.longitude is not None else None

    def get_images(self, obj):
        request = self.context.get('request')
        return [
            {'id': img.id, 'url': _file_url(request, img.image), 'order': img.order}
            for img in obj.images.all()
        ]

    def get_owner(self, obj):
        profile = getattr(obj.owner, 'profile', None)
        return {
            'id': obj.owner_id,
            'username': obj.owner.username,
            'avatar_url': _file_url(self.context.get('request'), profile.avatar) if profile else None,
            'city': obj.location,
        }

    def get_is_owner(self, obj):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        return bool(user and user.is_authenticated and user.id == obj.owner_id)


class ItemWriteSerializer(serializers.ModelSerializer):
    """Validasi tambah/ubah barang. Aturannya disamakan dengan ItemForm di web."""
    price = serializers.CharField(
        validators=[RegexValidator(r'\A[0-9]+\Z', 'Masukkan angka saja, tanpa titik atau koma.')],
    )
    images = serializers.ListField(
        child=serializers.ImageField(),
        required=False,
        write_only=True,
        max_length=MAX_IMAGES,
        error_messages={'max_length': f'Maksimal {MAX_IMAGES} foto sekali upload.'},
    )

    class Meta:
        model = Item
        fields = ['name', 'description', 'category', 'price', 'condition', 'images']

    def validate_price(self, value):
        price = Decimal(value)
        if price <= 0:
            raise serializers.ValidationError('Harga harus lebih dari 0.')
        if price > MAX_PRICE:
            raise serializers.ValidationError('Harga terlalu besar (maksimal 99.999.999).')
        return price

    def validate_images(self, files):
        for f in files:
            if f.size > MAX_IMAGE_SIZE:
                raise serializers.ValidationError(f'Ukuran "{f.name}" lebih dari 5 MB.')
        if files and self.instance is not None:
            existing = self.instance.images.count()
            if existing + len(files) > MAX_IMAGES:
                raise serializers.ValidationError(
                    f'Total foto maksimal {MAX_IMAGES} (saat ini sudah ada {existing} foto).'
                )
        return files

    @staticmethod
    def _save_images(item, files, start_order=0):
        created = []
        try:
            for offset, f in enumerate(files):
                created.append(
                    ItemImage.objects.create(item=item, image=f, order=start_order + offset)
                )
        except Exception:
            for img in created:
                try:
                    img.image.delete(save=False)
                except Exception:
                    pass
            raise

    @transaction.atomic
    def create(self, validated_data):
        images = validated_data.pop('images', [])
        item = Item.objects.create(owner=self.context['request'].user, **validated_data)
        self._save_images(item, images)
        return item

    @transaction.atomic
    def update(self, instance, validated_data):
        images = validated_data.pop('images', [])
        instance = super().update(instance, validated_data)
        last = instance.images.aggregate(Max('order'))['order__max']
        self._save_images(instance, images, start_order=0 if last is None else last + 1)
        return instance
