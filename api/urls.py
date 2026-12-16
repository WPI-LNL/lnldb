"""API URLs, under ``/api/``: the endpoints under ``v1/`` and the OpenAPI schema and Swagger page."""
from django.conf.urls import include
from django.urls import re_path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from . import views
from .routers import ReadOnlyRouter

router = ReadOnlyRouter()
router.register(r'officers', views.OfficerViewSet, basename='Officer')
router.register(r'office-hours', views.HourViewSet, basename='Hour')
router.register(r'meetings', views.MeetingViewSet, basename='Meeting')
router.register(r'notifications', views.NotificationViewSet, basename='Notification')
router.register(r'events', views.EventViewSet, basename="Event")
router.register(r'sitemap', views.SitemapViewSet, basename='Sitemap')

urlpatterns = [
    re_path(r'v1/', include(router.urls)),
    re_path(r'^schema/$', SpectacularAPIView.as_view(), name="schema"),
    re_path(r'^schema/swagger/$', SpectacularSwaggerView.as_view(url_name='api:schema'), name='swagger')
]
