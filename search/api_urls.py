from django.urls import path
from . import api_views

app_name = 'search_api'

urlpatterns = [
    path('', api_views.api_search_items, name='search_items'),
    path('locations/', api_views.api_search_locations, name='search_locations'),
    path('history/', api_views.api_search_history, name='search_history'),
    path('history/clear/', api_views.api_clear_search_history, name='clear_search_history'),
    path('history/<int:pk>/', api_views.api_delete_search_history, name='delete_search_history'),
]
