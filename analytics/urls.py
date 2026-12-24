"""The analytics pages, mounted at ``/db/analytics/``: one view, a tab for each address."""
from django.urls import path

from . import report_views, sorting, views

app_name = 'analytics'

urlpatterns = [
    path('', views.page, {'key': 'overview'}, name='charts'),
    path('timing/', views.page, {'key': 'timing'}, name='timing'),
    path('clients/', views.page, {'key': 'clients'}, name='clients'),
    path('money/', views.page, {'key': 'money'}, name='money'),
    path('crew/', views.page, {'key': 'crew'}, name='crew'),
    path('reports/', report_views.report_list, name='reports'),
    path('reports/workbook/', report_views.workbook, name='workbook'),
    path('reports/<slug:slug>/', report_views.report, name='report'),
    path('charges/', sorting.charges, name='charges'),
    path('charges/<str:source>/<int:pk>/', sorting.charge, name='charge'),
]
