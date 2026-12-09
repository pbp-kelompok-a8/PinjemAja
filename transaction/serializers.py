from django.contrib.auth.models import User
from django.core.exceptions import ObjectDoesNotExist
from django.utils import timezone
from rest_framework import serializers

from transaction.models import Transaksi


def _file_url(request, file_field):
    if not file_field:
        return None

    url = file_field.url
    return request.build_absolute_uri(url) if request is not None else url


class TransaksiListSerializer(serializers.ModelSerializer):
    pemilik_detail = serializers.SerializerMethodField()
    barang_nama = serializers.CharField(
        source='barang.name',
        read_only=True,
    )
    peminjam_username = serializers.CharField(
        source='peminjam.username',
        read_only=True,
    )
    pemilik_username = serializers.CharField(
        source='pemilik.username',
        read_only=True,
    )
    status_display = serializers.CharField(
        source='get_status_display',
        read_only=True,
    )
    metode_pengambilan_display = serializers.CharField(
        source='get_metode_pengambilan_display',
        read_only=True,
    )
    barang_image_url = serializers.SerializerMethodField()

    class Meta:
        model = Transaksi
        fields = [
            'id',
            'barang',
            'barang_nama',
            'barang_image_url',
            'peminjam_username',
            'pemilik_username',
            'pemilik_detail',
            'tanggal_mulai',
            'tanggal_selesai',
            'status',
            'status_display',
            'total_harga',
            'metode_pengambilan',
            'metode_pengambilan_display',
            'created_at',
        ]
        read_only_fields = fields

    def get_barang_image_url(self, obj):
        image = next(iter(obj.barang.images.all()), None)

        return (
            _file_url(self.context.get('request'), image.image)
            if image
            else None
        )

    def get_pemilik_detail(self, obj):
        request = self.context.get('request')
        try:
            profile = obj.pemilik.profile
        except ObjectDoesNotExist:
            profile = None

        show_payment_info = (
            request is not None
            and request.user.is_authenticated
            and request.user.pk == obj.peminjam_id
            and obj.status == 'menunggu_pembayaran'
            and obj.metode_pengambilan != 'cod'
            and profile is not None
            and profile.has_payment_info
        )

        return {
            'id': obj.pemilik_id,
            'username': obj.pemilik.username,
            'first_name': obj.pemilik.first_name,
            'last_name': obj.pemilik.last_name,
            'payment_provider': profile.payment_provider if show_payment_info else None,
            'payment_number': profile.payment_number if show_payment_info else None,
            'payment_holder': profile.payment_holder if show_payment_info else None,
        }


class TransaksiDetailSerializer(TransaksiListSerializer):
    peminjam_detail = serializers.SerializerMethodField()
    barang_detail = serializers.SerializerMethodField()
    bukti_pembayaran_url = serializers.SerializerMethodField()
    sudah_diberi_rating = serializers.BooleanField(read_only=True)

    class Meta(TransaksiListSerializer.Meta):
        fields = TransaksiListSerializer.Meta.fields + [
            'peminjam_detail',
            'pemilik_detail',
            'barang_detail',
            'harga_terkunci',
            'bukti_pembayaran_url',
            'pesan_peminjam',
            'catatan_penolakan',
            'dibatalkan_oleh',
            'dibatalkan_pada',
            'rating_pemilik',
            'rating_dilewati',
            'sudah_diberi_rating',
        ]
        read_only_fields = fields

    def get_peminjam_detail(self, obj):
        return {
            'id': obj.peminjam_id,
            'username': obj.peminjam.username,
            'first_name': obj.peminjam.first_name,
            'last_name': obj.peminjam.last_name,
        }

    def get_pemilik_detail(self, obj):
        request = self.context.get('request')

        # Ambil profil pemilik jika tersedia.
        try:
            profile = obj.pemilik.profile
        except ObjectDoesNotExist:
            profile = None

        # Informasi rekening hanya diberikan kepada peminjam
        # ketika transaksi menunggu pembayaran dan bukan COD.
        show_payment_info = (
            request is not None
            and request.user.is_authenticated
            and request.user.pk == obj.peminjam_id
            and obj.status == 'menunggu_pembayaran'
            and obj.metode_pengambilan != 'cod'
            and profile is not None
            and profile.has_payment_info
        )

        return {
            'id': obj.pemilik_id,
            'username': obj.pemilik.username,
            'first_name': obj.pemilik.first_name,
            'last_name': obj.pemilik.last_name,
            'payment_provider': (
                profile.payment_provider if show_payment_info else None
            ),
            'payment_number': (
                profile.payment_number if show_payment_info else None
            ),
            'payment_holder': (
                profile.payment_holder if show_payment_info else None
            ),
        }

    def get_barang_detail(self, obj):
        image = next(iter(obj.barang.images.all()), None)

        return {
            'id': obj.barang_id,
            'name': obj.barang.name,
            'price': int(obj.barang.price),
            'image_url': (
                _file_url(self.context.get('request'), image.image)
                if image
                else None
            ),
        }

    def get_bukti_pembayaran_url(self, obj):
        return _file_url(
            self.context.get('request'),
            obj.bukti_pembayaran,
        )


class TransaksiCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Transaksi
        fields = [
            'tanggal_mulai',
            'tanggal_selesai',
            'metode_pengambilan',
            'pesan_peminjam',
        ]

    def validate_tanggal_mulai(self, value):
        if value < timezone.localdate():
            raise serializers.ValidationError(
                'Tanggal mulai tidak boleh di masa lalu.'
            )
        return value

    def validate(self, attrs):
        tanggal_mulai = attrs.get('tanggal_mulai')
        tanggal_selesai = attrs.get('tanggal_selesai')

        if (
            tanggal_mulai
            and tanggal_selesai
            and tanggal_selesai < tanggal_mulai
        ):
            raise serializers.ValidationError({
                'tanggal_selesai': (
                    'Tanggal selesai tidak boleh sebelum tanggal mulai.'
                )
            })

        return attrs


class TransaksiUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Transaksi
        fields = [
            'tanggal_mulai',
            'tanggal_selesai',
            'metode_pengambilan',
            'pesan_peminjam',
        ]

    def validate(self, attrs):
        instance = self.instance

        # Hanya boleh saat menunggu_verifikasi.
        if instance.status != 'menunggu_verifikasi':
            raise serializers.ValidationError({
                'status': (
                    'Transaksi hanya bisa diubah saat status '
                    'menunggu verifikasi.'
                )
            })

        # Harga sudah terkunci.
        if instance.harga_terkunci:
            raise serializers.ValidationError({
                'status': (
                    'Harga sudah terkunci, transaksi tidak bisa diubah.'
                )
            })

        tanggal_mulai = (
            attrs.get('tanggal_mulai') or instance.tanggal_mulai
        )
        tanggal_selesai = (
            attrs.get('tanggal_selesai') or instance.tanggal_selesai
        )

        if tanggal_mulai < timezone.localdate():
            raise serializers.ValidationError({
                'tanggal_mulai': 'Tanggal mulai tidak boleh di masa lalu.'
            })

        if tanggal_selesai < tanggal_mulai:
            raise serializers.ValidationError({
                'tanggal_selesai': (
                    'Tanggal selesai tidak boleh sebelum tanggal mulai.'
                )
            })

        return attrs


class BuktiPembayaranSerializer(serializers.ModelSerializer):
    bukti_pembayaran = serializers.ImageField(required=True)

    class Meta:
        model = Transaksi
        fields = ['bukti_pembayaran']

    def validate(self, attrs):
        instance = self.instance

        # Hanya metode transfer, bukan COD.
        if instance.metode_pengambilan == 'cod':
            raise serializers.ValidationError({
                'bukti_pembayaran': (
                    'Metode COD tidak memerlukan bukti pembayaran.'
                )
            })

        allowed_status = [
            'menunggu_pembayaran',
            'menunggu_konfirmasi',
            'ditolak',
        ]

        if instance.status not in allowed_status:
            raise serializers.ValidationError({
                'status': (
                    'Bukti pembayaran tidak bisa diunggah pada status '
                    f'"{instance.get_status_display()}".'
                )
            })

        return attrs

    def validate_bukti_pembayaran(self, value):
        if value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError(
                'Ukuran file maksimal 5MB.'
            )

        content_type = getattr(value, 'content_type', None)

        if content_type and not content_type.startswith('image/'):
            raise serializers.ValidationError(
                'File harus berupa gambar.'
            )

        return value

    def update(self, instance, validated_data):
        old_file = instance.bukti_pembayaran

        instance.bukti_pembayaran = validated_data['bukti_pembayaran']
        instance.status = 'menunggu_konfirmasi'
        instance.save()

        # Hapus file lama jika diganti.
        if old_file and old_file.name != instance.bukti_pembayaran.name:
            old_file.delete(save=False)

        return instance


class TransaksiRatingSerializer(serializers.Serializer):
    action = serializers.ChoiceField(
        choices=['rate', 'skip'],
        required=False,
        default='rate',
    )
    rating = serializers.IntegerField(
        required=False,
        min_value=1,
        max_value=5,
    )

    def validate(self, attrs):
        if attrs.get('action') == 'skip':
            return attrs

        if 'rating' not in attrs:
            raise serializers.ValidationError({
                'rating': 'Rating wajib diisi (1 sampai 5).'
            })

        return attrs
