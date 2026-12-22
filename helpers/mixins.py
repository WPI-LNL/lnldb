"""Mixins for class-based views: who may open the page, and what the form and template get."""
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.utils.decorators import method_decorator


class LoginRequiredMixin:
    """Logged-in people only; a deactivated account is logged out."""

    @method_decorator(login_required)
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_active:
            logout(request)
        return super().dispatch(request, *args, **kwargs)


class HasPermMixin:
    """People with the global permission (or every permission) in ``perms``. Login is required first."""
    perms = []

    def may_open(self, request, *args, **kwargs):
        """Whether this person may open the page."""
        perms = [self.perms] if isinstance(self.perms, str) else self.perms
        return request.user.has_perms(perms)

    @method_decorator(login_required)
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_active:
            logout(request)
        if not self.may_open(request, *args, **kwargs):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class HasPermOrTestMixin(HasPermMixin):
    """People who pass the view's own ``user_passes_test`` (usually an object permission), or else have the
    global permission in ``perms``. Login is required first."""

    def user_passes_test(self, request, *args, **kwargs):
        """The view's own test. Subclasses must write it."""
        raise NotImplementedError

    def may_open(self, request, *args, **kwargs):
        return self.user_passes_test(request, *args, **kwargs) or super().may_open(request, *args, **kwargs)


class SetFormMsgMixin:
    """Puts the view's ``msg`` in the template as the page's heading."""
    msg = None

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['msg'] = self.msg
        return context


class ConditionalFormMixin:
    """Passes the person to the form as ``request_user``, as ``FieldAccessForm`` needs."""

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), 'request_user': self.request.user}
