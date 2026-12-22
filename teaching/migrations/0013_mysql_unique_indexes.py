"""MySQL ignores conditional UniqueConstraint. NULL keys preserve the exceptions."""
from django.db import migrations

INDEXES = (
    ("teaching_casecategory", "unique_teacher_case_category", "creator_id, (LOWER(name))"),
    ("teaching_caseresource", "unique_builtin_case_resource_code",
     "(IF(creator_id IS NULL, code, NULL))"),
    ("teaching_dynamicvoucher", "unique_numbered_dynamic_voucher",
     "book_id, (NULLIF(number, ''))"),
    ("practice_practiceattempt", "one_open_practice_per_case",
     "student_id, case_id, (IF(completed_at IS NULL, 1, NULL))"),
)


def create(apps, editor):
    if editor.connection.vendor == "mysql":
        for table, name, columns in INDEXES:
            editor.execute(f"CREATE UNIQUE INDEX {name} ON {table} ({columns})")


def remove(apps, editor):
    if editor.connection.vendor == "mysql":
        # InnoDB can discard the original FK index when a composite unique
        # index starts with the same column. Restore only missing coverage.
        for table, name, columns in reversed(INDEXES):
            first = columns.split(",")[0]
            if first in ("creator_id", "book_id", "student_id"):
                with editor.connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT 1 FROM information_schema.statistics WHERE table_schema=DATABASE() "
                        "AND table_name=%s AND column_name=%s AND seq_in_index=1 "
                        "AND index_name<>%s AND sub_part IS NULL LIMIT 1", [table, first, name])
                    covered = cursor.fetchone()
                if not covered:
                    editor.execute(f"CREATE INDEX fk_{table}_{first} ON {table} ({first})")
            editor.execute(f"DROP INDEX {name} ON {table}")


class Migration(migrations.Migration):
    dependencies = [("teaching", "0012_batch_indexes"), ("practice", "0002_batch_indexes")]
    operations = [migrations.RunPython(create, remove, atomic=False)]
