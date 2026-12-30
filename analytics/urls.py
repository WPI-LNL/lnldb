"""The analytics pages, mounted at ``/db/analytics/``: a tab of charts for each topic, the reports, and the charges to sort."""
from django.urls import path

from . import charge_views, report_views, views

app_name = 'analytics'

urlpatterns = [
    path('', views.page, {'key': 'overview'}, name='charts'),
    path('timing/', views.page, {'key': 'timing'}, name='timing'),
    path('clients/', views.page, {'key': 'clients'}, name='clients'),
    path('services/', views.page, {'key': 'services'}, name='services'),
    path('money/', views.page, {'key': 'money'}, name='money'),
    path('crew/', views.page, {'key': 'crew'}, name='crew'),
    path('explore/', views.page, {'key': 'explore'}, name='explore'),
    path('reports/', report_views.report_list, name='reports'),
    path('reports/workbook/', report_views.workbook, name='workbook'),
    path('reports/kept/<int:pk>/', report_views.kept, name='kept'),
    path('reports/kept/<int:pk>/delete/', report_views.delete_kept, name='delete-kept'),
    path('reports/<slug:slug>/', report_views.report, name='report'),
    path('reports/<slug:slug>/keep/', report_views.keep, name='keep'),
    path('charges/', charge_views.charges, name='charges'),
    path('charges/<str:source>/<int:pk>/', charge_views.charge, name='charge'),
]
