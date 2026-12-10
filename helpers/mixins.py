"""Mixins for class-based views: who may open the page, and what the form and template get."""
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.exceptions import PermissionDenied
from django.utils.decorators import method_decorator

from helpers.challenges import is_officer

# flake8: noqa


class LoginRequiredMixin(object):
    """Logged-in people only; a deactivated account is logged out."""

    @method_decorator(login_required)
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_active:
            logout(request)
        return super(LoginRequiredMixin, self).dispatch(request,
                                                        *args, **kwargs)


class OfficerMixin(object):
    """Officers only. Unused."""

    @method_decorator(user_passes_test(is_officer, ))
    def dispatch(self, request, *args, **kwargs):
        if 'Officer' not in request.user.groups:
            raise PermissionDenied
        return super(OfficerMixin, self).dispatch(request, *args, **kwargs)


class HasPermMixin(object):
    """People with the global permission (or every permission) in ``perms``. Login is required first."""
    perms = []

    @method_decorator(login_required)
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_active:
            logout(request)
        if isinstance(self.perms, str):
            if not request.user.has_perm(self.perms):
                raise PermissionDenied
        elif not request.user.has_perms(self.perms):
            raise PermissionDenied

        return super(HasPermMixin, self).dispatch(request, *args, **kwargs)


class HasPermOrTestMixin(object):
    """People who pass the view's own ``user_passes_test`` (usually an object permission), or else have the
    global permission in ``perms``. Login is required first."""
    perms = []

    def user_passes_test(self, request, *args, **kwargs):
        """The view's own test. Subclasses must write it."""
        raise NotImplementedError

    @method_decorator(login_required)
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_active:
            logout(request)
        if self.user_passes_test(request, *args, **kwargs):
            pass  # passed the view's own test: no permission needed
        elif isinstance(self.perms, str):
            if not request.user.has_perm(self.perms):
                raise PermissionDenied
        elif not request.user.has_perms(self.perms):
            raise PermissionDenied

        return super(HasPermOrTestMixin, self).dispatch(request, *args, **kwargs)


class SetFormMsgMixin(object):
    """Puts the view's ``msg`` in the template as the page's heading."""
    msg = None

    def get_context_data(self, **kwargs):
        context = super(SetFormMsgMixin, self).get_context_data(**kwargs)
        context['msg'] = self.msg
        return context


class ConditionalFormMixin(object):
    """Passes the person to the form as ``request_user``, as ``FieldAccessForm`` needs."""

    def get_form_kwargs(self):
        kwargs = super(ConditionalFormMixin, self).get_form_kwargs()
        if kwargs is None:
            kwargs = {}
        kwargs['request_user'] = self.request.user
        return kwargs
