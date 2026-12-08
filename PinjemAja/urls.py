"""
URL configuration for PinjemAja project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from PinjemAja.views import landing_page
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', landing_page, name='landing_page'),
    path('item/', include('item.urls')),
    path('transaction/', include('transaction.urls')),
    path('search/', include('search.urls')),
    path('profile/', include('userprofile.urls')),
    path("chat/", include("chat.urls")),
    path('api/chat/', include('chat.api_urls')),
    path('api/auth/', include('userprofile.api_urls')),
    path('api/profile/', include('userprofile.api_profile_urls')),
    path('api/items/', include('item.api_urls')),
    path('api/transactions/', include('transaction.api_urls')),
    path('api/search/', include('search.api_urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
