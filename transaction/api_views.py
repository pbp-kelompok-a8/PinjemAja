from django.db.models import Q, Avg
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import (
    api_view, permission_classes, parser_classes,
)
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.db import transaction

from transaction.models import Transaksi
from userprofile.models import Profile
from item.models import Item
from .serializers import (
    TransaksiListSerializer,
    TransaksiDetailSerializer,
    TransaksiCreateSerializer,
    TransaksiUpdateSerializer,
    BuktiPembayaranSerializer,
    TransaksiRatingSerializer,
)
from transaction.views import update_transaksi_selesai

# helper (nanti pindahin ke luar dh kl sempet)
def success_response(data=None, message="Berhasil", http_status=status.HTTP_200_OK, **extra):
    payload = {"status": True, "message": message}
    if data is not None:
        payload["data"] = data
    payload.update(extra)
    return Response(payload, status=http_status)


def error_response(message="Terjadi kesalahan", errors=None,
    http_status=status.HTTP_400_BAD_REQUEST):
    payload = {"status": False, "message": message}
    if errors is not None:
        payload["errors"] = errors
    return Response(payload, status=http_status)

def _get_transaksi_or_404(user, transaksi_id):
    try:
        return (
            Transaksi.objects
            .select_related('barang', 'peminjam', 'pemilik')
            .prefetch_related('barang__images')
            .get(
                Q(peminjam=user) | Q(pemilik=user),
                pk=transaksi_id,
            )
        )
    except Transaksi.DoesNotExist:
        return None

def _parse_status_filter(request):
    status_filter = request.query_params.get('status', 'semua').strip().lower()
    status_groups = {
        'berlangsung': [
            'menunggu_verifikasi', 'menunggu_pembayaran',
            'menunggu_pengambilan', 'menunggu_konfirmasi',
            'disetujui', 'ditolak',
        ],
        'selesai': ['selesai'],
        'dibatalkan': ['dibatalkan'],
    }
    valid_statuses = {'semua', *status_groups.keys()}
    valid_statuses.update(value for value, _ in Transaksi.STATUS)
    
    if status_filter not in valid_statuses:
        return None, error_response(
            message="Filter status tidak valid.",
            errors={"status": ["Gunakan: semua, berlangsung, selesai, dibatalkan, atau status valid."]},
        )
    return status_filter, None

def _apply_status_filter(qs, status_filter):
    status_groups = {
        'berlangsung': [
            'menunggu_verifikasi', 'menunggu_pembayaran',
            'menunggu_pengambilan', 'menunggu_konfirmasi',
            'disetujui', 'ditolak',
        ],
        'selesai': ['selesai'],
        'dibatalkan': ['dibatalkan'],
    }
    if status_filter in status_groups:
        return qs.filter(status__in=status_groups[status_filter])
    if status_filter != 'semua':
        return qs.filter(status=status_filter)
    return qs


# transaksi list peminjam
# riwayat meminjam
@api_view(['GET'])

@permission_classes([IsAuthenticated])
def transaksi_borrowed(request):
    update_transaksi_selesai()
    status_filter, err = _parse_status_filter(request)
    if err:
        return err

    qs = (
        Transaksi.objects
        .filter(peminjam=request.user)
        .select_related('barang', 'peminjam', 'pemilik')
        .prefetch_related('barang__images')
        .order_by('-created_at')
    )
    qs = _apply_status_filter(qs, status_filter)

    serializer = TransaksiListSerializer(qs, many=True, context={'request': request})
    return success_response(
        data=serializer.data,
        message="Riwayat peminjaman berhasil dimuat.",
    )

# permintaan masuk
# transaksi list pemilik
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def transaksi_incoming(request):
    update_transaksi_selesai()
    status_filter, err = _parse_status_filter(request)
    if err:
        return err

    qs = (
        Transaksi.objects
        .filter(pemilik=request.user)
        .select_related('barang', 'peminjam', 'pemilik')
        .prefetch_related('barang__images')
        .order_by('-created_at')
    )
    qs = _apply_status_filter(qs, status_filter)

    serializer = TransaksiListSerializer(qs, many=True, context={'request': request})
    return success_response(
        data=serializer.data,
        message="Permintaan masuk berhasil dimuat.",
    )

# detail
@api_view(['GET', 'PUT', 'PATCH'])
@permission_classes([IsAuthenticated])
def transaksi_detail(request, transaksi_id):
    transaksi = _get_transaksi_or_404(request.user, transaksi_id)
    if transaksi is None:
        return error_response(
            message="Transaksi tidak ditemukan.",
            http_status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == 'GET':
        return success_response(
            data=TransaksiDetailSerializer(transaksi, context={'request': request}).data,
            message="Detail transaksi berhasil dimuat.",
        )

    # PUT/PATCH — hanya peminjam yang boleh edit tanggal
    if transaksi.peminjam_id != request.user.id:
        return error_response(
            message="Hanya peminjam yang bisa mengubah transaksi.",
            http_status=status.HTTP_403_FORBIDDEN,
        )

    partial = request.method == 'PATCH'
    serializer = TransaksiUpdateSerializer(
        transaksi, data=request.data, partial=partial, context={'request': request},
    )
    if not serializer.is_valid():
        return error_response(
            message="Data perubahan tidak valid.",
            errors=serializer.errors,
        )
    
    serializer.save()
    return success_response(
        data=TransaksiDetailSerializer(transaksi, context={'request': request}).data,
        message="Transaksi berhasil diperbarui.",
    )

# create transaksi
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def transaksi_create(request, item_id):
    try:
        barang = Item.objects.select_related('owner').get(pk=item_id)
    except Item.DoesNotExist:
        return error_response(
            message="Barang tidak ditemukan.",
            http_status=status.HTTP_404_NOT_FOUND,
        )

    if barang.owner_id == request.user.id:
        return error_response(
            message="Tidak bisa meminjam barang milik sendiri.",
            errors={"barang": ["Tidak bisa meminjam barang milik sendiri."]},
        )

    serializer = TransaksiCreateSerializer(data=request.data, context={'request': request})
    if not serializer.is_valid():
        return error_response(
            message="Data transaksi tidak valid.",
            errors=serializer.errors,
        )

    with transaction.atomic():
        barang = Item.objects.select_for_update().select_related('owner').get(pk=item_id)
        active_statuses = [
            'menunggu_verifikasi', 'menunggu_pembayaran', 'menunggu_pengambilan',
            'menunggu_konfirmasi', 'disetujui',
        ]

        if barang.status != 'tersedia' or Transaksi.objects.filter(
            barang=barang, status__in=active_statuses,
        ).exists():
            return error_response(
                message="Barang sedang tidak tersedia.",
                errors={"barang": ["Barang sudah dipinjam, sedang dalam proses peminjaman, atau tidak tersedia."]},
                http_status=status.HTTP_409_CONFLICT,
            )

        transaksi = serializer.save(
            barang=barang,
            peminjam=request.user,
            pemilik=barang.owner,
            status='menunggu_verifikasi',
        )
    return success_response(
        data=TransaksiDetailSerializer(transaksi, context={'request': request}).data,
        message="Permintaan peminjaman berhasil diajukan.",
        http_status=status.HTTP_201_CREATED,
    )

#  upload/edit bukti pembayaran
@api_view(['POST'])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser])
def transaksi_upload_bukti(request, transaksi_id):
    transaksi = _get_transaksi_or_404(request.user, transaksi_id)
    if transaksi is None:
        return error_response(
            message="Transaksi tidak ditemukan.",
            http_status=status.HTTP_404_NOT_FOUND,
        )

    if transaksi.peminjam_id != request.user.id:
        return error_response(
            message="Hanya peminjam yang bisa mengunggah bukti.",
            http_status=status.HTTP_403_FORBIDDEN,
        )

    serializer = BuktiPembayaranSerializer(
        transaksi, data=request.data, partial=True, context={'request': request},
    )

    if not serializer.is_valid():
        return error_response(
            message="Bukti pembayaran tidak valid.",
            errors=serializer.errors,
        )
    
    serializer.save()
    return success_response(
        data=TransaksiDetailSerializer(transaksi, context={'request': request}).data,
        message="Bukti pembayaran berhasil diunggah.",
    )

# aksi
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def transaksi_aksi(request, transaksi_id):
    transaksi = _get_transaksi_or_404(request.user, transaksi_id)
    if transaksi is None:
        return error_response(
            message="Transaksi tidak ditemukan.",
            http_status=status.HTTP_404_NOT_FOUND,
        )

    aksi = request.data.get('aksi')
    alasan = request.data.get('alasan', '')
    if not isinstance(aksi, str) or not isinstance(alasan, str):
        return error_response(
            message="Data aksi tidak valid.",
            errors={"aksi": ["Aksi dan alasan harus berupa teks."]},
        )
    alasan = alasan.strip()

    with transaction.atomic():
        transaksi = Transaksi.objects.select_for_update().get(pk=transaksi.pk)
        owner = transaksi.pemilik_id == request.user.id
        borrower = transaksi.peminjam_id == request.user.id

        if not (owner or borrower):
            return error_response(
                message="Tidak memiliki akses.",
                http_status=status.HTTP_403_FORBIDDEN,
            )

        transitions = {
            ('menunggu_verifikasi', 'batal', False): ('dibatalkan', 'Peminjam'),
            ('menunggu_verifikasi', 'batal', True):  ('dibatalkan', 'Pemilik'),
            ('menunggu_verifikasi', 'terima', True): ('menunggu_pembayaran', None),
            ('menunggu_pengambilan', 'konfirmasi_pengambilan', True): ('disetujui', None),
            ('menunggu_konfirmasi', 'tolak', True):  ('ditolak', None),
            ('menunggu_konfirmasi', 'terima', True): ('disetujui', None),
        }

        result = transitions.get((transaksi.status, aksi, owner))
        if (transaksi.status, aksi, owner) == ('menunggu_verifikasi', 'terima', True) \
                and transaksi.metode_pengambilan == 'cod':
            result = ('menunggu_pengambilan', None)

        if not result:
            return error_response(
                message="Aksi tidak tersedia untuk status ini.",
                errors={"aksi": [f"Aksi '{aksi}' tidak valid untuk status '{transaksi.status}'."]},
            )

        if aksi == 'tolak' and transaksi.status == 'menunggu_konfirmasi' and not alasan:
            return error_response(
                message="Alasan penolakan wajib diisi.",
                errors={"alasan": ["Alasan penolakan wajib diisi."]},
            )

        transaksi.status = result[0]
        if result[1]:
            transaksi.dibatalkan_oleh = result[1]
            transaksi.dibatalkan_pada = timezone.now()
        if aksi == 'tolak':
            transaksi.catatan_penolakan = alasan
        transaksi.save()

    return success_response(
        data=TransaksiDetailSerializer(transaksi, context={'request': request}).data,
        message=f"Transaksi berhasil diubah menjadi \"{transaksi.get_status_display()}\".",
    )

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def transaksi_rating(request, transaksi_id):
    transaksi = _get_transaksi_or_404(request.user, transaksi_id)
    if transaksi is None:
        return error_response(
            message="Transaksi tidak ditemukan.",
            http_status=status.HTTP_404_NOT_FOUND,
        )
    
    if transaksi.peminjam_id != request.user.id:
        return error_response(
            message="Hanya peminjam yang bisa memberi rating.",
            http_status=status.HTTP_403_FORBIDDEN,
        )
    
    if transaksi.status != 'selesai':
        return error_response(
            message="Rating hanya dapat diberikan setelah transaksi selesai.",
        )
    
    serializer = TransaksiRatingSerializer(data=request.data)
    if not serializer.is_valid():
        return error_response(
            message="Data rating tidak valid.",
            errors=serializer.errors,
        )
    
    values = serializer.validated_data

    with transaction.atomic():
        transaksi = Transaksi.objects.select_for_update().get(pk=transaksi.pk)
        if transaksi.rating_pemilik is not None or transaksi.rating_dilewati:
            return error_response(
                message="Rating untuk transaksi ini sudah diselesaikan.",
                http_status=status.HTTP_409_CONFLICT,
            )
        
        if values['action'] == 'skip':
            transaksi.rating_dilewati = True
            transaksi.save(update_fields=['rating_dilewati'])
            message = "Rating berhasil dilewati."
        else:
            transaksi.rating_pemilik = values['rating']
            transaksi.save(update_fields=['rating_pemilik'])
            profile, _ = Profile.objects.get_or_create(user=transaksi.pemilik)
            profile.rating = Transaksi.objects.filter(
                pemilik=transaksi.pemilik, rating_pemilik__isnull=False,
            ).aggregate(average=Avg('rating_pemilik'))['average'] or 0
            profile.save(update_fields=['rating'])
            message = "Rating berhasil dikirim."

    transaksi.refresh_from_db()
    return success_response(
        data=TransaksiDetailSerializer(transaksi, context={'request': request}).data,
        message=message,
    )
