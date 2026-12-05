from getpass import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from teaching.models import Classroom, Enrollment, Team
from teaching.services import TEACHER_GROUP


class Command(BaseCommand):
    help = "创建用于本地演示的教师账号、学生账号、两个班级和三个实训小组。"

    def handle(self, *args, **options):
        password = getpass("为本地演示账号设置密码（至少 12 个字符）：")
        if len(password) < 12 or password != getpass("再次输入演示密码："):
            raise CommandError("密码太短或两次输入不一致。")
        with transaction.atomic():
            self.provision(password)
        self.stdout.write(self.style.SUCCESS(
            "已创建 demo_teacher、demo_other_teacher、demo_student01 至 demo_student09。"
        ))

    def provision(self, password):
        users = get_user_model().objects
        names = ["demo_teacher", "demo_other_teacher", *(
            f"demo_student{number:02}" for number in range(1, 10)
        )]
        if users.filter(username__in=names).exists():
            raise CommandError("演示账号已存在，请直接登录或使用新的本地数据库。")
        teacher_group, _ = Group.objects.get_or_create(name=TEACHER_GROUP)
        for classroom_name, teacher_name, groups in (
            ("会计实训一班", names[0], (names[2:5], names[5:8])),
            ("会计实训二班", names[1], (names[8:11],)),
        ):
            teacher = users.create_user(username=teacher_name, password=password)
            teacher.groups.add(teacher_group)
            classroom = Classroom.objects.create(name=classroom_name, teacher=teacher)
            for index, group_names in enumerate(groups, start=1):
                team = Team.objects.create(classroom=classroom, name=f"第 {index} 组")
                for student_name in group_names:
                    student = users.create_user(username=student_name, password=password)
                    Enrollment.objects.create(classroom=classroom, student=student, team=team)
