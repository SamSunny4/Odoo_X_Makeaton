from django.urls import path

from . import views

app_name = "office"
urlpatterns = [
    path("", views.landing, name="landing"),
    path("office/", views.index, name="index"),
    path("office/learners/<int:learner_id>/", views.detail, name="detail"),
    path("office/collections/", views.collections, name="collections"),
]
