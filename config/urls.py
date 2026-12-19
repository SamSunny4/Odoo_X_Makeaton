from django.contrib.auth.views import LoginView, LogoutView, PasswordChangeView
from django.contrib.staticfiles.views import serve
from django.urls import include, path

from core.forms import SchoolLoginForm
from core import access
from core.views import home, manifest, offline, revenue, service_worker

urlpatterns = [
    path("access/", access.start, name="access"),
    path("access/verify/", access.verify, name="access_verify"),
    path("access/password/", access.password, name="access_password"),
    path("password/change/", PasswordChangeView.as_view(
        template_name="registration/change.html", success_url="/home/"), name="change_password"),
    path("academy/", include("academy.urls")),
    path("login/", LoginView.as_view(authentication_form=SchoolLoginForm), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("home/", home, name="home"),
    path("revenue/", revenue, name="revenue"),
    path("manifest.webmanifest", manifest, name="manifest"),
    path("sw.js", service_worker, name="service_worker"),
    path("offline/", offline, name="offline"),
    path("timetable/", include("timetable.urls")),
    # Serve only staticfiles finder results in this offline, loopback-only demo.
    path("static/<path:path>", serve, {"insecure": True}),
    path("", include("office.urls")),
]
