import hashlib
import json
from pathlib import Path
import sys

from django.core.management.base import BaseCommand
from django.db import transaction
from quiz.models import Bank, Section, Chapter, Question


class Command(BaseCommand):
    help = "Import original sources using the verified existing parser; preserve historical versions."

    @transaction.atomic
    def handle(self, *args, **options):
        root = Path(__file__).resolve().parents[4]
        sys.path.insert(0, str(root))
        from scripts.build_all_quizzes import collect_catalog
        catalog, report = collect_catalog()
        existing = {(q.source_id, q.version): q for q in Question.objects.all()}
        current, added = [], []
        for bi, bank in enumerate(catalog["classes"]):
            b, _ = Bank.objects.update_or_create(pk=bank["id"], defaults={
                "name": bank["name"], "has_chapters": bank["hasChapters"], "position": bi})
            for si, section in enumerate(bank["sections"]):
                s, _ = Section.objects.update_or_create(pk=section["id"], defaults={"bank": b, "name": section["name"], "position": si})
                for ci, chapter in enumerate(section["chapters"]):
                    ch, _ = Chapter.objects.update_or_create(pk=chapter["id"], defaults={"section": s, "name": chapter["name"], "position": ci})
                    for qi, question in enumerate(chapter["questions"]):
                        content = dict(chapter_id=ch.pk, prompt=question["question"], choices=question["choices"],
                                       correct_answer=question["answer"], notice=question.get("notice", ""),
                                       exam_eligible=question["examEligible"])
                        version = hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                        q = existing.get((question["id"], version))
                        if q:
                            q.active, q.position = True, qi
                            current.append(q)
                        else:
                            added.append(Question(source_id=question["id"], version=version,
                                fingerprint=question["fingerprint"], position=qi, **content))
        Question.objects.filter(active=True).update(active=False)
        Question.objects.bulk_update(current, ["active", "position"], batch_size=250)
        Question.objects.bulk_create(added, batch_size=250)
        self.stdout.write(self.style.SUCCESS(f'Imported {report["total_questions"]:,} questions; {len(added):,} new versions. Answer history retained.'))
