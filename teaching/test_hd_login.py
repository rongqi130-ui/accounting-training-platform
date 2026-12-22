from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse


class HDLoginTests(TestCase):
    def test_login_assets(self):
        page = self.client.get(reverse("login"))
        self.assertContains(page, "山东外国语职业技术大学")
        self.assertContains(page, "csrfmiddlewaretoken")
        image = self.client.get(reverse("login_calculator"))
        self.assertEqual(image["Content-Type"], "image/png")
        self.assertTrue(next(iter(image.streaming_content)).startswith(b"\x89PNG"))

    def test_role_options_are_rendered(self):
        page = self.client.get(reverse("login"))
        for value, label in (("admin", "管理员"), ("teacher", "教师"), ("student", "学生")):
            self.assertContains(page, f'<input type="radio" name="role" value="{value}">{label}</label>')

    def test_matching_roles_and_auto_detection(self):
        group = Group.objects.create(name="teachers")
        for role in ("teacher", "admin", "student"):
            user = User.objects.create_user(role, password="example", is_superuser=role == "admin")
            if role == "teacher":
                user.groups.add(group)
            for selected in (role, ""):
                response = self.client.post(reverse("login"), {
                    "username": role, "password": "example", "role": selected, "next": "/practice/",
                })
                self.assertRedirects(response, "/practice/", fetch_redirect_response=False)
                self.client.logout()

    def test_failed_login(self):
        User.objects.create_user("learner", password="example")
        for role, password in (("admin", "example"), ("student", "wrong")):
            page = self.client.post(reverse("login"), {
                "username": "learner", "password": password, "role": role,
            })
            self.assertContains(page, 'role="alert"')
            self.assertNotIn("_auth_user_id", self.client.session)
