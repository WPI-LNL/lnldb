"""The analytics page: one page of charts, for people with ``analytics.view_analytics``."""
from django.contrib.auth.decorators import login_required, permission_required
from django.shortcuts import render
from django.views.decorators.http import require_GET


@login_required
@require_GET
@permission_required('analytics.view_analytics', raise_exception=True)
def charts(request):
    """The charts."""
    return render(request, 'analytics/charts.html', {})
