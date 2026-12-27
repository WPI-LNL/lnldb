"""The site's URL map.

``/db/...`` is the members' side (events, clients, meetings, finance, members), ``/my/...`` a person's own pages,
``/api/`` the public API, ``/list/`` the calendars, and ``/films/`` the public films page. The other public pages are
the static website's, served beside this site in production. Each app keeps its own ``urls.py``; this file only mounts
them.
"""
import permission
from django.conf import settings
from django.conf.urls import include
from django.urls import path, re_path
from django.contrib import admin
from django.views.generic.base import RedirectView
from django.views.static import serve

import hijack.urls
import data.views
import projection.films
from events.views.indices import admin as db_home
from events.views.indices import survey_dashboard

admin.autodiscover()
permission.autodiscover()

# Error pages
handler403 = 'data.views.err403'
handler404 = 'data.views.err404'
handler500 = 'data.views.err500'

urlpatterns = []

#: The public files a development server hands out itself: a poster or an officer's photo, by its name. A name has
#: neither kind of slash in it: Windows reads a backslash as one.
PUBLIC_FILE = r'^media/(?P<path>(?:films|officers)/[^/\\]+)$'

if settings.SAML2_ENABLED:
    urlpatterns += [
        re_path(r'^saml2_auth/', include('django_saml2_auth.urls', namespace='djangosaml2')),
    ]

if settings.DEBUG:
    # The error pages on purpose (/__errors__/404/ and so on): with DEBUG on, Django shows its own for 404 and 500.
    urlpatterns += [
        re_path(r'^__errors__/(?P<code>403|404|405|500)/$', data.views.error_preview, name='error-preview'),
        # Posters and officer photos, which production's web server serves. Only those folders: private files share
        # MEDIA_ROOT until PRIVATE_MEDIA_ROOT is set, and must go through their permission checks.
        re_path(PUBLIC_FILE, serve, {'document_root': settings.MEDIA_ROOT}),
    ]

if settings.USE_DEBUG_TOOLBAR:
    import debug_toolbar
    urlpatterns += [
        re_path(r'^__debug__/', include(debug_toolbar.urls)),
    ]

urlpatterns += [
    # Each app's URLs.
    re_path(r'^admin/', admin.site.urls),
    re_path(r'^hijack/', include(hijack.urls)),
    path('db/lookups/ajax_lookup/<channel>', data.views.lookup, name='ajax_lookup'),  # ajax_select's own name for it
    re_path(r'^db/meetings/', include(('meetings.urls', 'meetings'), namespace='meetings')),
    re_path(r'^db/clients/', include(('events.urls.orgs', 'lnldb'), namespace='orgs')),
    re_path(r'^db/members/access/', include('access.urls', namespace='access')),
    re_path(r'^db/laptops/', include(('devices.urls.laptops', 'laptops'), namespace='laptops')),
    re_path(r'^db/projection/', include(('projection.urls', 'projection'), namespace='projection')),
    re_path(r'^db/finance/', include(('finance.urls', 'finance'), namespace='finance')),
    re_path(r'^db/analytics/', include('analytics.urls', namespace='analytics')),
    re_path(r'^db/events/', include(('events.urls.events', 'lnldb'), namespace='events')),
    re_path(r'^my/', include(('events.urls.my', 'lnldb'), namespace='my')),
    re_path(r'^list/', include(('events.urls.cal', 'lnldb'), namespace='cal')),
    re_path(r'^films/$', projection.films.films, name='films'),
    re_path(r'^email/', include(('emails.urls', 'emails'), namespace='emails')),
    re_path(r'', include(('accounts.urls', 'accounts'), namespace='accounts')),
    re_path(r'', include(('members.urls', 'members'), namespace='members')),
    re_path(r'^api/', include(('api.urls', 'api'), namespace='api')),
    re_path(r'^slack/', include(('slack.urls', 'slack'), namespace='slack')),

    # Pages that belong to no one app.
    re_path(r'^db/$', db_home, name="home"),
    re_path(r'^db/search$', data.views.search, name="search"),
    re_path(r'^db/pictures/$', data.views.picture_upload, name="picture-upload"),
    re_path(r'^db/pictures/(?P<name>[^/]+)$', data.views.picture, name="picture"),
    re_path(r'^db/search/quick$', data.views.search_quick, name="search-quick"),
    re_path(r'^db/survey-dashboard/$', survey_dashboard, name="survey-dashboard"),

    re_path(r'^maintenance/$', data.views.maintenance, name="maintenance"),

    # /lnadmin/ was the old name for /db/.
    re_path(r'^lnadmin/$', RedirectView.as_view(url="/db/", permanent=True)),
    re_path(r'^lnadmin/(?P<newpath>.+)$', RedirectView.as_view(url="/db/%(newpath)s", permanent=True)),
]
