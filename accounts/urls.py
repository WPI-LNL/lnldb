"""People's URLs: profiles and member lists under ``/db/members/``, Preferences under ``/my/``, and login, logout
and password resets."""
from django.conf import settings
from django.conf.urls import include
from django.urls import re_path
from django.views.generic import RedirectView
from django.contrib.auth import views as auth_views
from django.urls.base import reverse_lazy
from django.views.decorators.http import require_POST
from django_saml2_auth.views import signout as saml_logout

from . import forms, onboarding, secretary, views

app_name = 'accounts'

each_member_pattern = [
    re_path(r'^edit/$', views.UserUpdateView.as_view(), name="update"),
    re_path(r'^detail/$', views.UserDetailView.as_view(), name="detail"),
    re_path(r'^detail/slack/$', views.slack_line, name="detail-slack"),
]

# Log out through Microsoft SSO when it is on, because only that really logs the person out (a local logout would
# sign them straight back in). In development there is no SSO server, so log out locally. Either way it
# takes a POST, which the menu sends.
if settings.SAML2_ENABLED:
    best_logout_url = re_path(r'^logout/$', require_POST(saml_logout), name="logout")
else:
    best_logout_url = re_path(r'^logout/$', auth_views.LogoutView.as_view(template_name='registration/logout.html'),
                          name="logout")

urlpatterns = [
    re_path(r'^me/$', views.MeDirectView.as_view(permanent=False, pattern_name='accounts:detail'), name="me"),
    re_path(r'^my/$', views.MeDirectView.as_view(permanent=False, pattern_name='accounts:detail')),
    re_path(r'^my/preferences/$', views.user_preferences, name='preferences'),
    re_path(r'^my/profile/photo/$', views.officer_photos, name='photo'),
    re_path(r'^onboarding/$', onboarding.new_member_welcome, name="new-member"),
    re_path(r'^onboarding/wizard/$', onboarding.OnboardingWizard.as_view(), name="onboarding-wizard"),

    re_path(r'^db/members/add/$', views.UserAddView.as_view(), name='add'),
    re_path(r'^db/members/officers/$', views.OfficerList.as_view(), name='officers'),
    re_path(r'^db/members/active/$', views.ActiveList.as_view(), name='active'),
    re_path(r'^db/members/associate/$', views.AssociateList.as_view(), name='associate'),
    re_path(r'^db/members/alum/$', views.AlumniList.as_view(), name='alumni'),
    re_path(r'^db/members/away/$', views.AwayList.as_view(), name='away'),
    re_path(r'^db/members/inactive/$', views.InactiveList.as_view(), name='inactive'),
    re_path(r'^db/members/all/$', views.AllMembersList.as_view(), name="allmembers"),
    re_path(r'^db/members/unsorted/$', views.LimboList.as_view(), name="limbo"),

    re_path(r'^db/members/mdc/xpr-raw/$', views.mdc_xpr_raw, name='mdc_xpr_raw'),
    re_path(r'^db/members/mdc/raw/$', views.mdc_raw, name='mdc_raw'),
    re_path(r'^db/members/mdc/$', views.mdc, name='mdc'),
    re_path(r'^db/members/mdc/radios/$', views.radios, name='mdc_radios'),
    re_path(r'^db/members/mdc/checkout/$', views.radio_checkout, name='radio-checkout'),
    re_path(r'^db/members/mdc/agreement/$', views.repeater_agreement, name='radio-agreement'),
    re_path(r'^db/members/mdc/mine/$', views.my_radios, name='radio-mine'),
    re_path(r'^db/members/mdc/mine/add/$', views.radio_add, name='radio-mine-add'),
    re_path(r'^db/members/mdc/mine/(?P<pk>[0-9]+)/(?P<change>retire|transfer)/$', views.radio_mine_change,
            name='radio-mine-change'),
    re_path(r'^db/members/mdc/requests/$', views.radio_requests, name='radio-requests'),
    re_path(r'^db/members/mdc/requests/(?P<pk>[0-9]+)/(?P<decision>approve|turn-down)/$', views.radio_decide,
            name='radio-decide'),
    re_path(r'^db/members/mdc/checkout/(?P<pk>[0-9]+)/(?P<kind>out|in|hand-off)/$', views.radio_move, name='radio-move'),
    re_path(r'^db/members/secretary/$', views.secretary_dashboard, name='secretary_dashboard'),
    re_path(r'^db/members/secretary/terms/$', secretary.terms_page, name='secretary-terms'),
    re_path(r'^db/members/secretary/terms/new/$', secretary.add_year, name='secretary-add-year'),
    re_path(r'^db/members/secretary/terms/(?P<pk>[0-9]+)/$', secretary.edit_term, name='secretary-term'),
    re_path(r'^db/members/secretary/terms/(?P<pk>[0-9]+)/meetings/$', secretary.term_meetings,
            name='secretary-term-meetings'),
    re_path(r'^db/members/secretary/terms/(?P<pk>[0-9]+)/meetings/move/$', secretary.move_meetings,
            name='secretary-term-move'),
    re_path(r'^db/members/secretary/weekly/(?P<pk>[0-9]+)/make/$', secretary.make_meetings,
            name='secretary-make-meetings'),
    re_path(r'^db/members/shame/$', views.shame, name='shame'),
    re_path(r'^db/members/(?P<pk>[0-9]+)/set-password/$', views.PasswordSetView.as_view(), name="password"),
    re_path(r'^db/members/(?P<pk>[0-9]+)/set_password/$',  # its address until 2026-12-17
            RedirectView.as_view(pattern_name='accounts:password', permanent=True, query_string=True)),

    re_path(r'^db/members/(?P<pk>[0-9]+)/', include(each_member_pattern)),
    re_path(r'^db/members/(?P<pk>[0-9]+)/profile/photo/$', views.officer_photos, name="officer-photo"),
    re_path(r'^db/members/(?P<username>[A-Za-z][A-Za-z0-9]*)/',
        include((each_member_pattern, 'accounts'), namespace='by-name')),

    # Login picks SSO or the local form (views.smart_login).
    re_path(r'^login/$', views.smart_login, name="login"),
    best_logout_url,

    # Local accounts (a password set on the LNLDB), for people without WPI login.
    re_path(r'^local/', include(([
        re_path(r'^login/$', auth_views.LoginView.as_view(template_name='registration/login.html',
                                                      authentication_form=forms.LoginForm), name="login"),

        re_path(r'^logout/$', auth_views.LogoutView.as_view(template_name='registration/logout.html'), name="logout"),
    ], 'accounts'), namespace="local")),

    # Password resets, for local accounts.
    re_path(r'^local/reset/', include(([
        # Each view is given its template here: as an extra URL argument it is ignored, and Django's
        # admin pages show instead.
        re_path(r'^$', views.PasswordResetView.as_view(
            success_url=reverse_lazy('accounts:reset:sent'),
            from_email=settings.DEFAULT_FROM_ADDR,
            email_template_name='registration/password_reset_email.txt',
            template_name='registration/reset_password.html'
        ), name='start'),

        re_path(r'^confirm/(?P<uidb64>[0-9A-Za-z]+)-(?P<token>.+)/$', auth_views.PasswordResetConfirmView.as_view(
            success_url=reverse_lazy('accounts:reset:done'), template_name='registration/reset_password_form.html'),
            name='confirm'),

        re_path(r'^sent/$', auth_views.PasswordResetDoneView.as_view(
            template_name='registration/reset_password_sent.html'), name='sent'),

        re_path(r'^done/$', auth_views.PasswordResetCompleteView.as_view(
            template_name='registration/reset_password_finished.html'), name='done'),
    ], 'accounts'), namespace="reset")),

]
