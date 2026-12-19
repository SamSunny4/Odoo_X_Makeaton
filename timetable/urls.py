from django.urls import path

from . import views

app_name = "timetable"
urlpatterns = [
    path("", views.day, name="day"),
    path("history/<int:learner_id>/", views.history, name="history"),
    path("book/", views.book, name="book"),
    path("lessons/<int:lesson_id>/move/", views.move, name="move"),
    path("lessons/<int:lesson_id>/cancel/", views.cancel, name="cancel"),
    path("lessons/<int:lesson_id>/release/", views.release, name="release"),
    path("lessons/<int:lesson_id>/resolve/", views.resolve, name="resolve"),
    path("lessons/<int:lesson_id>/complete/", views.complete, name="complete"),
    path("lessons/<int:lesson_id>/breakdown/", views.breakdown, name="breakdown"),
    path("leave/", views.leave, name="leave"),
    path("outages/", views.outage, name="outage"),
    path("outages/<int:outage_id>/close/", views.close_outage, name="close_outage"),
]
