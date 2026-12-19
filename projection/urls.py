"""Projection URLs, under ``/db/projection/``."""
from django.urls import path, re_path
from django.views.generic import RedirectView

from pdfs import views as pdf_views

from . import film_showing_views, views

app_name = 'projection'

urlpatterns = [
    re_path(r'^films/$', views.films, name="films"),

    path('films/showings/', film_showing_views.film_showing_list, name="film-showings"),
    path('films/showings/new/', film_showing_views.film_showing_new, name="film-showing-new"),
    path('films/showings/<int:pk>/', film_showing_views.film_showing_detail, name="film-showing"),
    path('films/showings/<int:pk>/edit/', film_showing_views.film_showing_edit, name="film-showing-edit"),
    path('films/showings/<int:pk>/delete/', film_showing_views.film_showing_delete, name="film-showing-delete"),
    path('films/showings/<int:pk>/attach/', film_showing_views.film_showing_attach, name="film-showing-attach"),
    path('films/showings/event/<int:pk>/', film_showing_views.event_film_showing, name="event-film-showing"),
    path('films/showings/night/<int:pk>/', film_showing_views.night_edit, name="night-edit"),
    path('films/showings/night/<int:pk>/remove/', film_showing_views.night_remove, name="night-remove"),

    path('films/bulk-add/', views.bulk_projection, name="add-films"),

    path('projectionists/', views.plist_detail, name="grid"),
    path('projectionists/simple/', views.plist, name="list"),
    path('projectionists/pdf/', pdf_views.generate_projection_pdf, name="pdf"),
    path('projectionists/new/', views.ProjectionCreate.as_view(), name="new"),
    path('projectionists/bulk-update/', views.BulkUpdateView.as_view(), name="bulk-edit"),
    path('projectionists/<int:id>/edit/', views.projection_update, name="edit"),
    path('projectionists/<int:pk>/delete/', views.ProjectionistDelete.as_view(), name="remove"),
    path('films/showings/fill-in/', film_showing_views.fill_in, name="fill-in"),

    re_path(r'^training/request/$', views.PITRequest.as_view(), name="pit-request"),
    re_path(r'^training/schedule/$', views.pit_schedule, name="pit-schedule"),
    re_path(r'^training/(?P<id>[0-9]+)/edit/$', views.pit_request_update, name="edit-request"),
    re_path(r'^training/manage/(?P<id>[0-9]+)/$', views.manage_pit_request, name="manage-request"),
    re_path(r'^training/(?P<pk>[0-9]+)/cancel/$', views.CancelPITRequest.as_view(), name="cancel-request"),
    re_path(r'^training/(?P<id>[0-9]+)/done/$', views.pit_complete, name="pit-complete"),

    # Addresses production had before 2026-12-17 that someone may have saved, sent on to where those pages are now.
    path('list/', RedirectView.as_view(pattern_name='projection:grid', permanent=True, query_string=True)),
    path('list/other/', RedirectView.as_view(pattern_name='projection:list', permanent=True, query_string=True)),
    path('mk/', RedirectView.as_view(pattern_name='projection:new', permanent=True, query_string=True)),
    path('bulk/', RedirectView.as_view(pattern_name='projection:bulk-edit', permanent=True, query_string=True)),
    path('bulkevents/', RedirectView.as_view(pattern_name='projection:add-films', permanent=True, query_string=True)),
    path('list/detail/pdf/', RedirectView.as_view(pattern_name='projection:pdf', permanent=True, query_string=True)),
    path('update/<int:id>/', RedirectView.as_view(pattern_name='projection:edit', permanent=True, query_string=True)),
    path('rm/<int:pk>/', RedirectView.as_view(pattern_name='projection:remove', permanent=True, query_string=True)),
    # The Reschedule link in PIT request emails already sent
    path('training/<int:id>/update/', RedirectView.as_view(pattern_name='projection:edit-request', permanent=True,
                                                           query_string=True)),
]
