"""Custom pages and onboarding URLs. The custom page pattern matches any ``/<slug>/`` and is listed last in
``lnldb/urls.py``."""
from django.urls import re_path
from . import views

app_name = 'pages'

urlpatterns = [
    re_path(r'^onboarding/$', views.new_member_welcome, name="new-member"),
    re_path(r'^onboarding/wizard/$', views.OnboardingWizard.as_view(), name="onboarding-wizard"),
    re_path(r'^onboarding/(?P<slug>[-\w]+)/$', views.onboarding_screen, name="onboarding-screen"),
]
