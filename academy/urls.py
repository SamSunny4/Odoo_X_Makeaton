from django.urls import path
from . import mock, alerts, booking, learning, lesson_card, operations, intake

urlpatterns = [
    path("certificate/<int:pk>/", operations.certificate, name="certificate"),
    path("road-signs/", learning.road_signs, name="road_signs"),
    path("mock-test/", mock.mock_test, name="mock_test"),
    path("licence-guide/", mock.guide, name="licence_guide"),
    path("updates/", alerts.updates, name="schedule_updates"),
    path("slots/<int:pk>/", booking.slots, name="slots"),
    path("preferred-instructor/", booking.save_instructor, name="save_instructor"),
    path("cancel/<int:pk>/", booking.cancel, name="my_cancel"),
    path("recover/", booking.recover, name="recover"),
    path("learn/<int:pk>/", learning.learning, name="learn"),
    path("lesson-card/<int:pk>/", lesson_card.view, name="lesson_card"),
    path("family/<uuid:token>/", learning.family, name="family"),
    path("portrait/<int:pk>/", learning.portrait, name="portrait"),
    path("files/<int:pk>/", learning.documents, name="documents"),
    path("files/<int:pk>/<slug:kind>/", learning.download, name="download"),
    path("statement/<int:pk>/", operations.statement, name="statement"),
    path("operations/", operations.operations, name="operations"),
    path("reports/", operations.reports, name="reports"),
    path("calls/", intake.calls, name="voice"),
    path("account/<int:pk>/", intake.account, name="walkin"),
]
