from django.urls import path
from transaction import api_views

app_name = 'transaction_api'

urlpatterns = [
    path('borrowed/', api_views.transaksi_borrowed, name='transaksi_borrowed'),
    path('incoming/', api_views.transaksi_incoming, name='transaksi_incoming'),
    path('create/<uuid:item_id>/', api_views.transaksi_create, name='transaksi_create'),
    path('<uuid:transaksi_id>/', api_views.transaksi_detail, name='transaksi_detail'),
    path('<uuid:transaksi_id>/upload-proof/', api_views.transaksi_upload_bukti, name='transaksi_upload_bukti'),
    path('<uuid:transaksi_id>/action/', api_views.transaksi_aksi, name='transaksi_aksi'),
    path('<uuid:transaksi_id>/rating/', api_views.transaksi_rating, name='transaksi_rating'),
]