from django.db import migrations


def preserve_existing_access(apps, schema_editor):
    """Keep existing signed-in learners' access; subsequent accounts start empty."""
    Learner = apps.get_model("quiz", "Learner")
    Section = apps.get_model("quiz", "Section")
    SectionAccess = apps.get_model("quiz", "SectionAccess")
    alias = schema_editor.connection.alias
    sections = list(Section.objects.using(alias).values_list("pk", flat=True))
    for learner_id in Learner.objects.using(alias).filter(user__isnull=False).values_list("pk", flat=True).iterator():
        SectionAccess.objects.using(alias).bulk_create([
            SectionAccess(learner_id=learner_id, section_id=section_id, source="legacy") for section_id in sections
        ], ignore_conflicts=True)


class Migration(migrations.Migration):
    dependencies = [("quiz", "0002_promousage_attempt_is_trial_freetrial_sectionaccess")]
    operations = [migrations.RunPython(preserve_existing_access, migrations.RunPython.noop)]
