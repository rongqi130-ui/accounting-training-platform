"""初始化 RELEASE-DEMO 教学演示资源与体验数据。

仅限明确指定的隔离演示环境。重复执行不产生重复案例、班级、任务或提交，
不覆盖已有用户数据，不删除已有教学记录；已有账号保留原密码。
"""
import os
from getpass import getpass

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from teaching.demo.provision import provision


class Command(BaseCommand):
    help = "初始化教学演示案例、演示账号、班级任务与真实实训数据（仅限隔离演示环境，可重复执行）。"

    def add_arguments(self, parser):
        parser.add_argument("--password", help="演示账号密码（至少 12 个字符），仅对新建账号生效；"
                                               "也可用环境变量 TEACHING_DEMO_PASSWORD 或交互输入。")
        parser.add_argument("--confirm-isolated-demo", action="store_true",
                            help="显式确认当前数据库为隔离演示数据库（必需）。")

    def handle(self, *args, **options):
        module = getattr(settings, "SETTINGS_MODULE", "") or os.environ.get("DJANGO_SETTINGS_MODULE", "")
        if "production" in module:
            raise CommandError("生产配置下禁止初始化演示数据。")
        if not options["confirm_isolated_demo"]:
            raise CommandError("请确认当前为隔离演示数据库，并附加 --confirm-isolated-demo 后重试；"
                               "正式数据库不得初始化演示账号及任务。")
        password = options["password"] or os.environ.get("TEACHING_DEMO_PASSWORD")
        if password is None:
            password = getpass("为演示账号设置密码（至少 12 个字符，仅对新建账号生效）：")
            if password != getpass("再次输入演示密码："):
                raise CommandError("两次输入不一致。")
        if len(password) < 12:
            raise CommandError("密码至少 12 个字符。")
        with transaction.atomic():
            summary = provision(password, self.stdout.write)
        self.stdout.write(self.style.SUCCESS(
            "教学演示数据初始化完成：" + "，".join(f"{name}={value}" for name, value in summary.items())
        ))
        self.stdout.write("教师：demo_teacher（一班，含动态案例）、demo_other_teacher（二班）；"
                          "学生：demo_student01 至 demo_student12。账号场景见 docs/release-demo/README.md。")
