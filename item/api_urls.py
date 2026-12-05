from django.urls import path

from . import api_views

app_name = 'item_api'

urlpatterns = [
    path('', api_views.item_collection, name='collection'),
    path('my/', api_views.my_items_api, name='my'),
    path('<uuid:pk>/', api_views.item_detail_api, name='detail'),
    path('<uuid:pk>/images/<int:image_id>/', api_views.item_image_delete_api, name='image_delete'),
]
