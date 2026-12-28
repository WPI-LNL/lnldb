"""Laptop pages: the list, showing a password (each look-up is logged), and the log."""
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from accounts.perms import open_profiles
from data.search import text_matches

from .models import Laptop, LaptopPasswordRetrieval


@login_required
@require_GET
@permission_required('devices.view_laptop', raise_exception=True)
def laptops_list(request):
    """View a list of LNL's laptops"""
    laptops = Laptop.objects.filter(retired=False)
    return render(request, 'laptops/laptops_list.html', {"laptops": laptops})


@login_required
@require_GET
@permission_required('devices.view_laptop_history', raise_exception=True)
def laptop_history(request, id):
    """Who has looked up a laptop's passwords, newest first, in pages. ``?q=`` finds a person's look-ups."""
    laptop = get_object_or_404(Laptop, retired=False, pk=id)
    retrievals = laptop.password_retrievals.select_related('user').order_by('-timestamp', '-pk')
    retrievals = text_matches(retrievals, request.GET.get('q', '').split(),
                              ('user__first_name', 'user__last_name', 'user__nickname', 'user__username'))
    page = Paginator(retrievals, 50).get_page(request.GET.get('page'))
    return render(request, 'laptops/laptop_history.html', {
        'laptop': laptop, 'retrievals': page, 'opens': open_profiles(request.user, [each.user for each in page])})


def _password(request, id, which, title):
    """The page showing one of a laptop's passwords, ``which`` being ``user`` or ``admin``, and a log entry of who
    looked. Only a POST shows one: opening the address (such as coming back from signing in) goes back to the list,
    shows nothing and logs nothing."""
    if request.method != 'POST':
        return redirect('laptops:list')
    laptop = get_object_or_404(Laptop, retired=False, pk=id)
    if not request.user.has_perm('devices.retrieve_%s_password' % which, laptop):
        raise PermissionDenied
    LaptopPasswordRetrieval.objects.create(laptop=laptop, user=request.user, admin=which == 'admin')
    return render(request, 'laptops/password.html', {
        'title': title.format(laptop.name), 'password': getattr(laptop, which + '_password'), 'now': timezone.now()})


@never_cache
@login_required
def laptop_user_password(request, id):
    """Show a laptop's regular password, and log who looked. Asked for with the list's button (a POST), since it writes
    the log."""
    return _password(request, id, 'user', 'Password for {}')


@never_cache
@login_required
def laptop_admin_password(request, id):
    """Show a laptop's administrator password, and log who looked. A POST, as the regular one is."""
    return _password(request, id, 'admin', 'Admin password for {}')
