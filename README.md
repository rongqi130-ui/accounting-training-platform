# 大数据与会计综合实训教学平台

面向「大数据与会计」课程。教师发布模拟案例、跟踪进度并评阅。学生完成账务练习和分岗协作。

| 模块 | 首版目标 |
| --- | --- |
| 共享教学 | 班级、小组、案例发布、任务进度与教师反馈 |
| 基础会计实训 | 原始单据识读、凭证录入校验、账簿与试算平衡 |
| 财务分岗实训 | 制单、审核、出纳交接、退回重提与操作留痕 |

v0.1.0 开发中。共享教学已支持班级、小组、案例发布、作答、退回重提和评阅。A01 支持凭证录入、总账、试算平衡表及两张简式财务报表。B01 当前通过文本作答演示共享教学流程，岗位流转由 #4 接入。

## 本地运行

在 PowerShell 中运行，使用 Python 3.10 或更新版本及 Django 5.2。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

在 [本地教学平台](http://127.0.0.1:8000/) 登录。创建演示数据时输入的密码用于本地演示账号。

- 用 `demo_teacher` 登录，进入会计实训一班，发布 A01 个人任务和 B01 小组任务。
- 用 `demo_student01` 登录，在 A01 填制凭证并查看报表，或在 B01 提交第一组的文字作答。第一组的 `demo_student02` 能看到组内作答，第二组的 `demo_student04` 只看到自己和本组的任务。
- 切回教师账号，在任务详情中退回或通过。退回需要填写理由，学生重提后仍可查看历次作答和反馈。

演示命令同时创建会计实训二班及其独立教师账号 `demo_other_teacher`。发布按当时的名单生成任务，小组案例要求每位学生已分组且每组恰好三人。首个小组任务发布后锁定分组，避免事后变更分组带来历史作答访问变化。

使用 `.\.venv\Scripts\python.exe manage.py test` 运行共享教学回归测试。

## 开发文档

- [软件需求](docs/requirements.md)
- [教学业务流程](docs/workflows.md)
- [开发计划与版本迭代](docs/development-plan.md)
- [开发日志](docs/development-log.md)
- [A01 操作与验收手册](docs/a01-guide.md)
- [Gogs 工单](https://gogs.swut.cn/202401070931/accounting-training-platform/issues)
- [Gogs 里程碑](https://gogs.swut.cn/202401070931/accounting-training-platform/milestones)
