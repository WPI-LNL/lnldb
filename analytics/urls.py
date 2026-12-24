"""The analytics pages, mounted at ``/db/analytics/``."""
from django.urls import path

from . import views

app_name = 'analytics'

urlpatterns = [
    path('', views.page, name='charts'),
    path('money/', views.money_page, name='money'),
]
