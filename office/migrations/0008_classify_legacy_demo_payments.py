from django.db import migrations


def classify_legacy_demo_payments(apps, schema_editor):
    Payment = apps.get_model("office", "Payment")
    Group = apps.get_model("auth", "Group")
    learner_group = Group.objects.filter(name="learner").first()
    learner_user_ids = set(
        learner_group.user_set.values_list("id", flat=True)
    ) if learner_group else set()

    for payment in Payment.objects.filter(status="confirmed").select_related("learner"):
        is_legacy_demo = (
            payment.request_key.startswith("lpy-")
            or (payment.recorded_by_id is not None and payment.recorded_by_id in learner_user_ids)
            or (
                payment.recorded_by_id is not None
                and payment.learner.user_id == payment.recorded_by_id
            )
        )
        if is_legacy_demo:
            payment.status = "demo"
            payment.save(update_fields=["status"])


class Migration(migrations.Migration):
    dependencies = [
        ("office", "0007_charge_void_reason_charge_voided_at_charge_voided_by_and_more"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("core", "0005_accountaccess"),
    ]

    operations = [
        migrations.RunPython(classify_legacy_demo_payments, migrations.RunPython.noop),
    ]
