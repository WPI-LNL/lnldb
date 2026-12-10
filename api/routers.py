"""URL routing for the API."""
from rest_framework.routers import Route, SimpleRouter


class ReadOnlyRouter(SimpleRouter):
    """A router with only the list route (``GET /api/v1/<name>``): no detail pages, nothing that writes."""
    routes = [
        Route(
            url=r'^{prefix}$',
            mapping={'get': 'list'},
            name='{basename}-list',
            detail=False,
            initkwargs={'suffix': 'List'}
        ),
    ]
