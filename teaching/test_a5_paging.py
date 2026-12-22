"""Deterministic live-pagination probes; use only the test database."""
from concurrent.futures import ThreadPoolExecutor

from django.contrib.auth.models import Group, User
from django.db import connection, connections
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from .models import Classroom, Enrollment
from .services import TEACHER_GROUP


class LivePagingTests(TransactionTestCase):
    def setUp(self):
        self.teacher = User.objects.create_user("a505_teacher")
        self.teacher.groups.add(Group.objects.get_or_create(name=TEACHER_GROUP)[0])
        self.admin = User.objects.create_superuser("a505_admin")
        self.client.force_login(self.admin)
        self.url = reverse("manage_classes")
        Classroom.objects.bulk_create([
            Classroom(teacher=self.teacher, name=f"room-{i:03d}") for i in range(45)
        ])

    def first(self, **filters):
        response = self.client.get(self.url, filters)
        self.assertEqual(response.status_code, 200)
        page = response.context["rooms"]
        self.assertEqual(len(page), 20)
        self.assertTrue(page.continuation)
        self.assertContains(response, f'data-after="{page.continuation}"')
        return page

    def next(self, previous, **filters):
        return self.client.get(self.url, {"section": "rooms", "page": previous.number + 1,
                                         "after": previous.continuation, **filters})

    def separate_commit(self, work):
        def run():
            try:
                return work()
            finally:
                connections.close_all()
        with ThreadPoolExecutor(1) as pool:
            return pool.submit(run).result(timeout=10)

    def test_three_batches_and_bounded_sql(self):
        with CaptureQueriesContext(connection) as initial:
            first = self.first()
        first_sql = [query["sql"] for query in initial.captured_queries]
        self.assertEqual(sum("LIMIT 21" in q.upper() and "TEACHING_CLASSROOM" in q.upper()
                             and "ORDER BY" in q.upper() for q in first_sql), 1)
        with CaptureQueriesContext(connection) as captured:
            second = self.next(first)
        sql = [query["sql"] for query in captured.captured_queries]
        self.assertEqual(second.status_code, 200)
        page2 = second.context["rooms"]
        self.assertEqual(len(page2), 20)
        third = self.next(page2)
        self.assertEqual(third.status_code, 200)
        page3 = third.context["rooms"]
        self.assertEqual(len(page3), 5)
        self.assertFalse(page3.has_next())
        self.assertEqual([x.pk for page in (first, page2, page3) for x in page],
                         list(Classroom.objects.order_by("name", "pk").values_list("pk", flat=True)))
        bounded = [q for q in sql if "LIMIT 22" in q.upper() or "LIMIT 19, 22" in q.upper()]
        self.assertEqual(len(bounded), 1, sql)
        self.assertTrue("OFFSET 19" in bounded[0].upper() or "LIMIT 19, 22" in bounded[0].upper())
        # A larger table does not add SQL statements to one batch.
        Classroom.objects.bulk_create([Classroom(teacher=self.teacher, name=f"z-{i:03d}") for i in range(200)])
        with CaptureQueriesContext(connection) as bigger:
            self.assertEqual(self.next(first).status_code, 200)
        self.assertEqual(len(sql), len(bigger))
        print(f"A505 {connection.vendor}: first_queries={len(first_sql)}, "
              f"continuation_45={len(sql)}, continuation_245={len(bigger)}, "
              "first_select_limit=21, continuation_select_limit=22, returned=20/20/5")

    def test_insert_before_boundary_requires_refresh(self):
        first = self.first()
        self.separate_commit(lambda: Classroom.objects.create(teacher_id=self.teacher.pk, name="aaa"))
        self.assertEqual(self.next(first).status_code, 404)
        self.first()

    def test_delete_before_boundary_requires_refresh(self):
        first = self.first()
        self.separate_commit(lambda: Classroom.objects.filter(pk=first[0].pk).delete())
        self.assertEqual(self.next(first).status_code, 404)

    def test_insert_after_boundary_is_visible(self):
        first = self.first()
        added = self.separate_commit(lambda: Classroom.objects.create(teacher_id=self.teacher.pk, name="room-019z"))
        response = self.next(first)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["rooms"][0].pk, added.pk)

    def test_boundary_token_bound_to_actor_filter_section_and_page(self):
        first = self.first()
        self.assertEqual(self.next(first, q="room-02").status_code, 404)
        self.assertEqual(self.next(first, page=3).status_code, 404)
        self.assertEqual(self.next(first, after=first.continuation + "x").status_code, 404)
        self.assertEqual(self.next(first, section="other").status_code, 404)
        self.client.force_login(self.teacher)
        self.assertEqual(self.next(first).status_code, 404)

    def test_history_and_enrollment_fragments(self):
        Classroom.objects.all().update(archived_at=timezone.now(), archived_by=self.admin)
        history = self.first(tab="history")
        self.assertEqual(self.next(history, tab="history").status_code, 200)
        self.assertEqual(self.next(history).status_code, 404)
        room = history[0]
        User.objects.bulk_create([User(username=f"a505_{i:03d}") for i in range(25)])
        learners = User.objects.filter(username__startswith="a505_").exclude(pk__in=[self.teacher.pk, self.admin.pk])
        Enrollment.objects.bulk_create([Enrollment(classroom=room, student=student) for student in learners])
        url = reverse("admin_class", args=[room.pk])
        page = self.client.get(url).context["page"]
        response = self.client.get(url, {"section": "records", "page": 2, "after": page.continuation})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["page"]), 5)

    def test_first_page_limits_and_numeric_fallback(self):
        first = self.first()
        response = self.client.get(self.url, {"section": "rooms", "page": 2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["rooms"]), 20)
        self.assertEqual(self.client.get(self.url, {"page": 0}).status_code, 404)
        self.assertEqual(self.client.get(self.url, {"page": 2**31}).status_code, 404)
        self.assertEqual(self.client.get(self.url, {"page": 4}).status_code, 404)
