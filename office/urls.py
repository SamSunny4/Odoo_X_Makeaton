from django.urls import path

from . import views

app_name = "office"
urlpatterns = [
    path("", views.landing, name="landing"),
    path("register/", views.register, name="register"),
    path("verify-phone/", views.verify_phone, name="verify_phone"),
    path("forgot-password/", views.forgot_password, name="forgot_password"),
    path("register/password/", views.set_password, name="set_password"),
    path("enquiry/", views.enquiry, name="enquiry"),
    path("chat/", views.chat, name="chat"),
    path("call/", views.ai_call, name="ai_call"),
    path("office/", views.index, name="index"),
    path("office/leads/new/", views.lead_create, name="lead_create"),
    path("office/learners/<int:learner_id>/", views.detail, name="detail"),
    path("office/learners/<int:learner_id>/intake/", views.intake_update, name="intake_update"),
    path("office/learners/<int:learner_id>/close/", views.close_course, name="close_course"),
    path("office/learners/<int:learner_id>/stage/", views.stage_action, name="stage"),
    path("office/learners/<int:learner_id>/enrol-course/", views.additional_course_enrol, name="enrol_course"),
    path("office/learners/<int:learner_id>/courses/<int:enrolment_id>/close/", views.enrolment_close, name="close_enrolment"),
    path("office/learners/<int:learner_id>/upgrade-course/", views.course_upgrade, name="upgrade_course"),
    path("office/learners/<int:learner_id>/licence/", views.licence_update, name="licence"),
    path("office/learners/<int:learner_id>/payments/", views.payment_create, name="payment"),
    path("office/payments/<int:payment_id>/reverse/", views.payment_reverse, name="reverse_payment"),
    path("office/charges/<int:charge_id>/void/", views.charge_void, name="void_charge"),
    path("office/learners/<int:learner_id>/pay/", views.learner_pay, name="learner_pay"),
    path("office/learners/<int:learner_id>/extras/", views.extra_create, name="extra"),
    path("office/learners/<int:learner_id>/installments/", views.installment_action, name="installment_action"),
    path("office/collections/", views.collections, name="collections"),
    path("office/callbacks/", views.callbacks, name="callbacks"),
    path("office/callbacks/new/", views.callback_create, name="callback_create"),
    path(
        "office/callbacks/<int:callback_id>/update/",
        views.callback_update,
        name="callback_update",
    ),
    path("office/settings/", views.pricing_settings, name="settings"),
    path("office/settings/credits/", views.credit_adjust, name="credit_adjust"),
]
