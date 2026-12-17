"""Projection URLs, under ``/db/projection/``."""
from django.urls import path, re_path

from pdfs import views as pdf_views

from . import film_showing_views, views

app_name = 'projection'

urlpatterns = [
    re_path(r'^movies/$', views.movies, name="movies"),

    path('film-showings/', film_showing_views.film_showing_list, name="film-showings"),
    path('film-showings/new/', film_showing_views.film_showing_new, name="film-showing-new"),
    path('film-showings/<int:pk>/', film_showing_views.film_showing_detail, name="film-showing"),
    path('film-showings/<int:pk>/edit/', film_showing_views.film_showing_edit, name="film-showing-edit"),
    path('film-showings/<int:pk>/delete/', film_showing_views.film_showing_delete, name="film-showing-delete"),
    path('film-showings/<int:pk>/attach/', film_showing_views.film_showing_attach, name="film-showing-attach"),
    path('film-showings/event/<int:pk>/', film_showing_views.event_film_showing, name="event-film-showing"),
    path('film-showings/night/<int:pk>/', film_showing_views.night_edit, name="night-edit"),
    path('film-showings/night/<int:pk>/remove/', film_showing_views.night_remove, name="night-remove"),

    re_path(r'^list/$', views.plist_detail, name="grid"),
    re_path(r'^list/other/$', views.plist, name="list"),
    re_path(r'^list/detail/pdf/$', pdf_views.generate_projection_pdf,
        name="pdf"),

    re_path(r'^mk/$', views.ProjectionCreate.as_view(), name="new"),
    re_path(r'^bulk/$', views.BulkUpdateView.as_view(), name="bulk-edit"),
    re_path(r'^update/(?P<id>[0-9a-f]+)/$', views.projection_update, name="edit"),
    re_path(r'^rm/(?P<pk>[0-9a-f]+)/$', views.ProjectionistDelete.as_view(), name="remove"),

    re_path(r'^bulkevents/$', views.bulk_projection, name="add-movies"),
    path('film-showings/fill-in/', film_showing_views.fill_in, name="fill-in"),

    re_path(r'^training/request/$', views.PITRequest.as_view(), name="pit-request"),
    re_path(r'^training/schedule/$', views.pit_schedule, name="pit-schedule"),
    re_path(r'^training/(?P<id>[0-9a-f]+)/update/$', views.pit_request_update, name="edit-request"),
    re_path(r'^training/manage/(?P<id>[0-9a-f]+)/$', views.manage_pit_request, name="manage-request"),
    re_path(r'^training/(?P<pk>[0-9a-f]+)/cancel/$', views.CancelPITRequest.as_view(), name="cancel-request"),
    re_path(r'^training/(?P<id>[0-9a-f]+)/done/$', views.pit_complete, name="pit-complete")
]
