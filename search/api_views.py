from django.db.models import Q
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from item.models import Item
from .models import SearchHistory
from .serializers import SearchHistorySerializer, SearchItemSerializer
from .views import save_search_history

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


def _parse_multi_param(query_params, key):
    """Dukung parameter berulang (?category=a&category=b) maupun koma (?category=a,b)."""
    values = []
    for raw in query_params.getlist(key):
        for part in raw.split(','):
            cleaned = part.strip()
            if cleaned and cleaned not in values:
                values.append(cleaned)
    return values


def _get_user_city(request):
    if request.user.is_authenticated and hasattr(request.user, 'profile'):
        city = (request.user.profile.city or '').strip()
        return city.title() if city else None
    return None


def _get_recent_history(request, limit=5):
    user = request.user if request.user.is_authenticated else None
    qs = SearchHistory.objects.filter(user=user)[:limit]
    return SearchHistorySerializer(qs, many=True).data


@api_view(['GET'])
@permission_classes([AllowAny])
def api_search_items(request):
    """
    Endpoint DRF utama pencarian & filter barang.
    Mendukung: q, category, location, condition, min_price, max_price, sort, nearby.
    """
    params = request.query_params
    items = (
        Item.objects.filter(status='tersedia')
        .select_related('owner__profile')
        .prefetch_related('images')
    )

    # 1. Pencarian kata kunci (nama atau deskripsi)
    query = (params.get('q') or params.get('input') or '').strip()
    if query:
        save_search_history(request, query)
        items = items.filter(
            Q(name__icontains=query) | Q(description__icontains=query)
        )

    # 2. Filter kategori
    categories = _parse_multi_param(params, 'category')
    if categories:
        items = items.filter(category__in=categories)

    # 3. Filter lokasi (kota/provinsi dari profil pemilik) + opsi nearby
    locations = _parse_multi_param(params, 'location')
    user_city = _get_user_city(request)
    nearby_flag = (params.get('nearby') or params.get('nearest') or '').strip().lower()
    if nearby_flag in ('1', 'true', 'yes') and user_city:
        if user_city not in locations:
            locations.append(user_city)

    if locations:
        loc_filter = Q()
        for loc in locations:
            loc_filter |= (
                Q(owner__profile__city__icontains=loc)
                | Q(owner__profile__province__icontains=loc)
            )
        items = items.filter(loc_filter)

    # 4. Filter kondisi barang
    conditions = _parse_multi_param(params, 'condition')
    if conditions:
        items = items.filter(condition__in=conditions)

    # 5. Filter rentang harga (validasi angka & batas non-negatif)
    errors = {}
    min_price_val = None
    max_price_val = None

    min_price_raw = (params.get('min_price') or '').strip()
    if min_price_raw:
        try:
            min_price_val = float(min_price_raw)
            if min_price_val < 0:
                errors['min_price'] = ['Harga minimum tidak boleh negatif.']
        except ValueError:
            errors['min_price'] = ['Harga minimum harus berupa angka.']

    max_price_raw = (params.get('max_price') or '').strip()
    if max_price_raw:
        try:
            max_price_val = float(max_price_raw)
            if max_price_val < 0:
                errors['max_price'] = ['Harga maksimum tidak boleh negatif.']
        except ValueError:
            errors['max_price'] = ['Harga maksimum harus berupa angka.']

    if (
        not errors
        and min_price_val is not None
        and max_price_val is not None
        and min_price_val > max_price_val
    ):
        errors['max_price'] = ['Harga maksimum harus lebih besar atau sama dengan harga minimum.']

    if errors:
        return Response(
            {
                'status': False,
                'message': 'Parameter filter harga tidak valid.',
                'errors': errors,
            },
            status=400,
        )

    if min_price_val is not None:
        items = items.filter(price__gte=min_price_val)
    if max_price_val is not None:
        items = items.filter(price__lte=max_price_val)

    # 6. Pengurutan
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


@api_view(['GET'])
@permission_classes([AllowAny])
def api_search_locations(request):
    """Mengembalikan daftar kota unik, pilihan kategori, kondisi, dan kota pengguna."""
    db_locations = Item.objects.filter(status='tersedia').values_list(
        'owner__profile__city', flat=True
    ).distinct()
    clean_locations = {
        loc.strip().title() for loc in db_locations if loc and loc.strip()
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


@api_view(['GET'])
@permission_classes([AllowAny])
def api_search_history(request):
    """Mengambil maksimal 5 riwayat pencarian terakhir pengguna."""
    return Response(
        {
            'status': True,
            'message': 'Berhasil mengambil riwayat pencarian.',
            'history': _get_recent_history(request),
        }
    )


@api_view(['DELETE', 'POST'])
@permission_classes([AllowAny])
def api_delete_search_history(request, pk):
    """Menghapus satu riwayat pencarian milik pengguna saat ini."""
    user = request.user if request.user.is_authenticated else None
    try:
        history = SearchHistory.objects.get(pk=pk, user=user)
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


@api_view(['DELETE', 'POST'])
@permission_classes([AllowAny])
def api_clear_search_history(request):
    """Menghapus seluruh riwayat pencarian milik pengguna saat ini."""
    user = request.user if request.user.is_authenticated else None
    deleted_count, _ = SearchHistory.objects.filter(user=user).delete()
    return Response(
        {
            'status': True,
            'message': 'Seluruh riwayat pencarian berhasil dihapus.',
            'deleted_count': deleted_count,
            'history': [],
        }
    )
