from decimal import Decimal, InvalidOperation

from django.db.models import Exists, OuterRef, Q
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from item.models import Item
from transaction.models import Transaksi
from .models import SearchHistory
from .serializers import SearchHistorySerializer, SearchItemSerializer
from .views import save_search_history

try:
    from drf_spectacular.utils import extend_schema
except ImportError:
    def extend_schema(*args, **kwargs):
        def decorator(func):
            return func
        return decorator


DEFAULT_LOCATIONS = [
    'Bandung',
    'Bekasi',
    'Bogor',
    'Depok',
    'Jakarta',
    'Surabaya',
    'Tangerang',
    'Yogyakarta',
]

PENDING_TX_STATUSES = [
    'menunggu_verifikasi',
    'menunggu_pembayaran',
    'menunggu_pengambilan',
    'menunggu_konfirmasi',
]

_CITY_PREFIXES = ('kota ', 'kabupaten ', 'kab. ', 'kab ')


def _normalize_city_name(raw_city):
    """Rapikan nama kota agar 'Kota Depok' dan 'Depok' tidak muncul ganda."""
    cleaned = ' '.join((raw_city or '').strip().split())
    if not cleaned:
        return ''
    lowered = cleaned.lower()
    for prefix in _CITY_PREFIXES:
        if lowered.startswith(prefix) and len(cleaned) > len(prefix):
            cleaned = cleaned[len(prefix):].strip()
            break
    return cleaned.title()


def _parse_multi_param(query_params, key):
    """Dukung parameter berulang (?category=a&category=b) maupun koma (?category=a,b)."""
    values = []
    for raw in query_params.getlist(key):
        for part in raw.split(','):
            cleaned = part.strip()
            if cleaned and cleaned not in values:
                values.append(cleaned)
    return values


MAX_PRICE_FILTER = Decimal('999999999999')
MAX_HISTORY_KEYWORD_LENGTH = 255


def _parse_non_negative_price(raw_value, field_label):
    """Parse harga dengan Decimal dan tolak NaN, Infinity, negatif, atau terlalu besar."""
    try:
        value = Decimal(raw_value)
    except (InvalidOperation, ValueError):
        return None, f'{field_label} harus berupa angka.'
    if not value.is_finite():
        return None, f'{field_label} harus berupa angka yang valid.'
    if value < 0:
        return None, f'{field_label} tidak boleh negatif.'
    if value > MAX_PRICE_FILTER:
        return None, f'{field_label} melebihi batas maksimum.'
    return value, None


def _get_user_city(request):
    if request.user.is_authenticated and hasattr(request.user, 'profile'):
        city = _normalize_city_name(request.user.profile.city)
        return city or None
    return None


def _get_recent_history(request, limit=5):
    """Riwayat pencarian hanya tersedia untuk pengguna yang sudah login."""
    if not request.user.is_authenticated:
        return []
    qs = (
        SearchHistory.objects.filter(user=request.user)
        .order_by('-created_at', '-pk')[:limit]
    )
    return SearchHistorySerializer(qs, many=True).data


@extend_schema(tags=['Search'])
@api_view(['GET'])
@permission_classes([AllowAny])
def api_search_items(request):
    """
    Endpoint DRF utama pencarian & filter barang.
    Mendukung: q, category, location, condition, min_price, max_price, sort, nearby.
    """
    params = request.query_params

    # 1. Validasi parameter rentang harga terlebih dahulu sebelum menyimpan riwayat
    errors = {}
    min_price_val = None
    max_price_val = None

    min_price_raw = (params.get('min_price') or '').strip()
    if min_price_raw:
        min_price_val, min_err = _parse_non_negative_price(
            min_price_raw, 'Harga minimum'
        )
        if min_err:
            errors['min_price'] = [min_err]

    max_price_raw = (params.get('max_price') or '').strip()
    if max_price_raw:
        max_price_val, max_err = _parse_non_negative_price(
            max_price_raw, 'Harga maksimum'
        )
        if max_err:
            errors['max_price'] = [max_err]

    if (
        not errors
        and min_price_val is not None
        and max_price_val is not None
        and min_price_val > max_price_val
    ):
        errors['max_price'] = [
            'Harga maksimum harus lebih besar atau sama dengan harga minimum.'
        ]

    if errors:
        return Response(
            {
                'status': False,
                'message': 'Parameter filter harga tidak valid.',
                'errors': errors,
            },
            status=400,
        )

    items = (
        Item.objects.filter(status='tersedia')
        .select_related('owner__profile')
        .prefetch_related('images')
        .annotate(
            has_approved_tx=Exists(
                Transaksi.objects.filter(barang=OuterRef('pk'), status='disetujui')
            ),
            has_pending_tx=Exists(
                Transaksi.objects.filter(
                    barang=OuterRef('pk'), status__in=PENDING_TX_STATUSES
                )
            ),
        )
    )

    # 2. Pencarian kata kunci (simpan riwayat hanya untuk user login & request valid)
    query = (params.get('q') or params.get('input') or '').strip()
    if query:
        if request.user.is_authenticated:
            save_search_history(request, query[:MAX_HISTORY_KEYWORD_LENGTH])
        items = items.filter(
            Q(name__icontains=query) | Q(description__icontains=query)
        )

    # 3. Filter kategori
    categories = _parse_multi_param(params, 'category')
    if categories:
        items = items.filter(category__in=categories)

    # 4. Filter lokasi (kota/provinsi dari profil pemilik) + opsi nearby
    locations = _parse_multi_param(params, 'location')
    user_city = _get_user_city(request)
    nearby_flag = (params.get('nearby') or params.get('nearest') or '').strip().lower()
    if nearby_flag in ('1', 'true', 'yes') and user_city:
        if user_city not in locations:
            locations.append(user_city)

    if locations:
        loc_filter = Q()
        for loc in locations:
            normalized = _normalize_city_name(loc) or loc
            loc_filter |= (
                Q(owner__profile__city__icontains=normalized)
                | Q(owner__profile__province__icontains=normalized)
            )
        items = items.filter(loc_filter)

    # 5. Filter kondisi barang
    conditions = _parse_multi_param(params, 'condition')
    if conditions:
        items = items.filter(condition__in=conditions)

    # 6. Filter rentang harga
    if min_price_val is not None:
        items = items.filter(price__gte=min_price_val)
    if max_price_val is not None:
        items = items.filter(price__lte=max_price_val)

    # 7. Pengurutan
    sort = (params.get('sort') or 'latest').strip()
    if sort == 'price_asc':
        items = items.order_by('price', '-created_at')
    elif sort == 'price_desc':
        items = items.order_by('-price', '-created_at')
    elif sort == 'name_asc':
        items = items.order_by('name')
    else:
        items = items.order_by('-created_at')

    serializer = SearchItemSerializer(items, many=True, context={'request': request})
    return Response(
        {
            'status': True,
            'message': 'Berhasil mengambil hasil pencarian.',
            'count': len(serializer.data),
            'user_city': user_city,
            'items': serializer.data,
            'history': _get_recent_history(request),
        }
    )


@extend_schema(tags=['Search'])
@api_view(['GET'])
@permission_classes([AllowAny])
def api_search_locations(request):
    """Mengembalikan daftar kota unik, pilihan kategori, kondisi, dan kota pengguna."""
    db_locations = Item.objects.filter(status='tersedia').values_list(
        'owner__profile__city', flat=True
    ).distinct()
    clean_locations = {
        normalized
        for loc in db_locations
        if (normalized := _normalize_city_name(loc))
    }
    all_locations = sorted(clean_locations.union(DEFAULT_LOCATIONS))

    return Response(
        {
            'status': True,
            'message': 'Berhasil mengambil opsi filter pencarian.',
            'locations': all_locations,
            'user_city': _get_user_city(request),
            'categories': [
                {'code': code, 'label': label} for code, label in Item.CATEGORY_CHOICES
            ],
            'conditions': [
                {'code': code, 'label': label} for code, label in Item.CONDITION_CHOICES
            ],
        }
    )


@extend_schema(tags=['Search'])
@api_view(['GET'])
@permission_classes([AllowAny])
def api_search_history(request):
    """Mengambil maksimal 5 riwayat pencarian terakhir pengguna yang login."""
    return Response(
        {
            'status': True,
            'message': 'Berhasil mengambil riwayat pencarian.',
            'history': _get_recent_history(request),
        }
    )


@extend_schema(tags=['Search'])
@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def api_delete_search_history(request, pk):
    """Menghapus satu riwayat pencarian milik pengguna yang sedang login."""
    try:
        history = SearchHistory.objects.get(pk=pk, user=request.user)
    except SearchHistory.DoesNotExist:
        return Response(
            {
                'status': False,
                'message': 'Riwayat pencarian tidak ditemukan.',
            },
            status=404,
        )
    history.delete()
    return Response(
        {
            'status': True,
            'message': 'Riwayat pencarian berhasil dihapus.',
            'history': _get_recent_history(request),
        }
    )


@extend_schema(tags=['Search'])
@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def api_clear_search_history(request):
    """Menghapus seluruh riwayat pencarian milik pengguna yang sedang login."""
    deleted_count, _ = SearchHistory.objects.filter(user=request.user).delete()
    return Response(
        {
            'status': True,
            'message': 'Seluruh riwayat pencarian berhasil dihapus.',
            'deleted_count': deleted_count,
            'history': [],
        }
    )
