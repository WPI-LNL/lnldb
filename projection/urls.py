"""Projection URLs, under ``/db/projection/``."""
from django.urls import path, re_path

from pdfs import views as pdf_views

from . import film_views, views

app_name = 'projection'

urlpatterns = [
    re_path(r'^movies/$', views.movies, name="movies"),

    path('films/', film_views.film_list, name="films"),
    path('films/new/', film_views.film_new, name="film-new"),
    path('films/<int:pk>/', film_views.film_detail, name="film"),
    path('films/<int:pk>/edit/', film_views.film_edit, name="film-edit"),
    path('films/<int:pk>/delete/', film_views.film_delete, name="film-delete"),
    path('films/<int:pk>/attach/', film_views.film_attach, name="film-attach"),
    path('films/event/<int:pk>/', film_views.event_film, name="event-film"),
    path('films/showing/<int:pk>/', film_views.showing_edit, name="showing-edit"),
    path('films/showing/<int:pk>/remove/', film_views.showing_remove, name="showing-remove"),

    re_path(r'^list/$', views.plist_detail, name="grid"),
    re_path(r'^list/other/$', views.plist, name="list"),
    re_path(r'^list/detail/pdf/$', pdf_views.generate_projection_pdf,
        name="pdf"),

    re_path(r'^mk/$', views.ProjectionCreate.as_view(), name="new"),
    re_path(r'^bulk/$', views.BulkUpdateView.as_view(), name="bulk-edit"),
    re_path(r'^update/(?P<id>[0-9a-f]+)/$', views.projection_update, name="edit"),
    re_path(r'^rm/(?P<pk>[0-9a-f]+)/$', views.ProjectionistDelete.as_view(), name="remove"),

    re_path(r'^bulkevents/$', views.bulk_projection, name="add-movies"),
    path('bulkevents/fill-in/', film_views.fill_in, name="fill-in"),

    re_path(r'^training/request/$', views.PITRequest.as_view(), name="pit-request"),
    re_path(r'^training/schedule/$', views.pit_schedule, name="pit-schedule"),
    re_path(r'^training/(?P<id>[0-9a-f]+)/update/$', views.pit_request_update, name="edit-request"),
    re_path(r'^training/manage/(?P<id>[0-9a-f]+)/$', views.manage_pit_request, name="manage-request"),
    re_path(r'^training/(?P<pk>[0-9a-f]+)/cancel/$', views.CancelPITRequest.as_view(), name="cancel-request"),
    re_path(r'^training/(?P<id>[0-9a-f]+)/done/$', views.pit_complete, name="pit-complete")
]
