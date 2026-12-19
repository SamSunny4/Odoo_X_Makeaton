from django.urls import path

from . import fleet_views, leave_views, views

app_name = "timetable"
urlpatterns = [
    path("", views.day, name="day"),
    path("tasks/", views.instructor_tasks, name="tasks"),
    path("history/<int:learner_id>/", views.history, name="history"),
    path("lessons/<int:lesson_id>/acknowledge/", views.acknowledge, name="acknowledge"),
    path("book/", views.book, name="book"),
    path("lessons/<int:lesson_id>/move/", views.move, name="move"),
    path("lessons/<int:lesson_id>/cancel/", views.cancel, name="cancel"),
    path("lessons/<int:lesson_id>/release/", views.release, name="release"),
    path("lessons/<int:lesson_id>/resolve/", views.resolve, name="resolve"),
    path("lessons/<int:lesson_id>/allow-weather/", views.allow_weather, name="allow_weather"),
    path("lessons/<int:lesson_id>/training-note/", views.training_note, name="training_note"),
    path("lessons/<int:lesson_id>/complete/", views.complete, name="complete"),
    path("lessons/<int:lesson_id>/test-check/", views.test_check, name="test_check"),
    path("lessons/<int:lesson_id>/issue/", views.vehicle_issue, name="vehicle_issue"),
    path("fleet/issues/<int:issue_id>/review/", fleet_views.review_issue, name="review_issue"),
    path("lessons/<int:lesson_id>/breakdown/", views.breakdown, name="breakdown"),
    path("leave/", views.leave, name="leave"),
    path("leave/requests/", leave_views.requests_page, name="leave_requests"),
    path("leave/requests/<int:pk>/<str:action>/", leave_views.decide, name="leave_decide"),
    path("outages/", views.outage, name="outage"),
    path("outages/<int:outage_id>/close/", views.close_outage, name="close_outage"),
    path("fleet/", fleet_views.fleet, name="fleet"),
    path("fleet/equalisation/", fleet_views.equalisation, name="equalisation"),
    path("fleet/new/", fleet_views.vehicle_create, name="vehicle_create"),
    path("fleet/<int:vehicle_id>/", fleet_views.vehicle_detail, name="vehicle_detail"),
    path(
        "fleet/<int:vehicle_id>/service/",
        fleet_views.vehicle_service,
        name="vehicle_service",
    ),
    path("instructors/<int:instructor_id>/login/", fleet_views.instructor_login, name="instructor_login"),
    path("instructors/", fleet_views.instructors, name="instructors"),
    path(
        "instructors/new/",
        fleet_views.instructor_create,
        name="instructor_create",
    ),
    path(
        "instructors/<int:instructor_id>/",
        fleet_views.instructor_detail,
        name="instructor_detail",
    ),
]
