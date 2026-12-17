"""Laptop pages: the list, showing a password (each look-up is logged), and the log."""
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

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
    """
    View who has looked up the passwords for a given laptop, newest first

    :param id: Primary key of laptop
    """
    laptop = get_object_or_404(Laptop, retired=False, pk=id)
    retrievals = laptop.password_retrievals.select_related('user').order_by('-timestamp')
    return render(request, 'laptops/laptop_history.html', {'laptop': laptop, 'retrievals': retrievals})


@never_cache
@login_required
@require_GET
def laptop_user_password(request, id):
    """
    Retrieve the LNL user password for one of the laptops

    :param id: Primary key of laptop
    """
    laptop = get_object_or_404(Laptop, retired=False, pk=id)
    if not request.user.has_perm('devices.retrieve_user_password', laptop):
        raise PermissionDenied
    LaptopPasswordRetrieval.objects.create(laptop=laptop, user=request.user, admin=False)
    context = {
        'title': 'Password for {}'.format(laptop.name),
        'password': laptop.user_password,
        'now': timezone.now()
    }
    return render(request, 'laptops/password.html', context)


@never_cache
@login_required
@require_GET
def laptop_admin_password(request, id):
    """
    Retrieve the admin password for one of the laptops

    :param id: Primary key of laptop
    """
    laptop = get_object_or_404(Laptop, retired=False, pk=id)
    if not request.user.has_perm('devices.retrieve_admin_password', laptop):
        raise PermissionDenied
    LaptopPasswordRetrieval.objects.create(laptop=laptop, user=request.user, admin=True)
    context = {
        'title': 'Admin password for {}'.format(laptop.name),
        'password': laptop.admin_password,
        'now': timezone.now()
    }
    return render(request, 'laptops/password.html', context)
