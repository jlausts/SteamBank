from django.db import migrations
from django.utils import timezone


def reset_section_access(apps, schema_editor):
    """One-time reset requested for all accounts; later unlocks remain valid."""
    alias = schema_editor.connection.alias
    apps.get_model("quiz", "SectionAccess").objects.using(alias).all().delete()
    # Closed full sessions keep their answers/history, but no longer offer Resume
    # after their section has been locked. Free-trial sessions remain available.
    apps.get_model("quiz", "Attempt").objects.using(alias).filter(
        is_trial=False, status="active",
    ).update(status="quit", finished_at=timezone.now())


class Migration(migrations.Migration):
    dependencies = [("quiz", "0005_purchase_creation_attempted")]
    operations = [migrations.RunPython(reset_section_access, migrations.RunPython.noop)]
