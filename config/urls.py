from django.contrib.auth.views import LoginView, LogoutView
from django.contrib.staticfiles.views import serve
from django.urls import include, path

from core.forms import SchoolLoginForm
from core.views import home, manifest, offline, revenue, service_worker

urlpatterns = [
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
