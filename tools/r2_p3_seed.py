"""Additional synthetic data for the P3 capacity benchmark (isolated DB only).

Run after tools/r2_seed.py with the same environment. Creates:
  * 70 draft vouchers in each of teacher1/teacher2/teacher3 books (210 total)
  * 200 practice attempts dedicated to the autosave workload
  * 800 fresh practice attempts dedicated to the submit/grading workload

Usage:
    python tools/r2_p3_seed.py <r2-fixture.json> <p3-fixture.json>
"""
import json
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "platform_config.settings_mysql")
BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

VOUCHERS_PER_BOOK = 70
AUTOSAVE_ATTEMPTS = 200
SUBMIT_ATTEMPTS = 800


def main():
    r2_fixture_path = Path(sys.argv[1])
    out_path = Path(sys.argv[2])
    r2_fixture = json.loads(r2_fixture_path.read_text(encoding="utf-8"))

    import django
    django.setup()
    from django.contrib.auth import get_user_model
    from practice.services import start_attempt
    from teaching.dynamic_vouchers import create_voucher
    from teaching.models import AccountingBook, Case, CaseContent
    from teaching.test_dynamic_vouchers import payload_for

    users = {name: get_user_model().objects.get(pk=pk) for name, pk in r2_fixture["users"].items()}
    teacher = users["r2_teacher"]
    practice_user = users["r2_practice"]
    content = CaseContent.objects.get(draft_id=r2_fixture["resource"])

    vouchers = {}
    for book_key in ("teacher1", "teacher2", "teacher3"):
        book = AccountingBook.objects.get(pk=UUID(r2_fixture["books"][book_key]))
        rows = []
        for slot in range(VOUCHERS_PER_BOOK):
            number = f"P3-{book_key[-1]}-{slot:03d}"
            memo = f"P3初始-{book_key[-1]}-{slot:03d}"
            created = create_voucher(
                teacher, book.pk, uuid4(),
                payload_for(content, number=number, memo=memo), ready=False,
            )
            rows.append({"id": str(created["id"]), "number": number, "memo": memo,
                         "revision": created["revision"]})
        vouchers[book_key] = rows

    def make_attempts(prefix, count):
        ids = []
        for index in range(count):
            case, _ = Case.objects.get_or_create(
                code=f"P3{prefix}{index:04d}", version=1,
                defaults={"title": f"P3 容量练习 {prefix}{index:04d}", "instructions": "",
                          "mode": Case.Mode.INDIVIDUAL},
            )
            attempt = start_attempt(practice_user, case)
            ids.append(attempt.pk)
        return ids

    autosave_attempts = make_attempts("A", AUTOSAVE_ATTEMPTS)
    submit_attempts = make_attempts("S", SUBMIT_ATTEMPTS)

    p3 = {
        "autosave_attempts": autosave_attempts,
        "submit_attempts": submit_attempts,
        "vouchers": vouchers,
    }
    out_path.write_text(json.dumps(p3, ensure_ascii=False, indent=1), encoding="utf-8")
    print("p3 seeded", out_path, "vouchers", sum(len(v) for v in vouchers.values()),
          "autosave_attempts", len(autosave_attempts), "submit_attempts", len(submit_attempts))


if __name__ == "__main__":
    main()
