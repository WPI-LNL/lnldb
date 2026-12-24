"""The analytics pages, mounted at ``/db/analytics/``: one view, a tab for each address."""
from django.urls import path

from . import views

app_name = 'analytics'

urlpatterns = [
    path('', views.page, {'key': 'overview'}, name='charts'),
    path('timing/', views.page, {'key': 'timing'}, name='timing'),
    path('money/', views.page, {'key': 'money'}, name='money'),
]
