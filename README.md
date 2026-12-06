# 大数据与会计综合实训教学平台

面向「大数据与会计」课程。教师发布模拟案例、跟踪进度并评阅。学生完成账务练习和分岗协作。

| 模块 | 首版目标 |
| --- | --- |
| 共享教学 | 班级、小组、案例发布、任务进度与教师反馈 |
| 基础会计实训 | 原始单据识读、凭证录入校验、账簿与试算平衡 |
| 财务分岗实训 | 制单、审核、出纳交接、退回重提与操作留痕 |

v0.1.0 的两类案例可在本地完整演示，课堂试用待安排。A01 支持凭证录入、总账、试算平衡表及两张简式财务报表。B01 支持三人分岗、审核退回、模拟付款、账务结果和交接留痕。两个案例共用班级、发布任务和教师评阅。

## v0.2.0 学生自主实训

学生从顶部「自主实训」进入，选择 A01 开启个人账套。通过「保存进度并返回」退出，可在首页继续填制凭证。提交后即时查看分数、参考分录、账簿及报表。已完成的练习可在「历史记录」查看，并可再次开练。每人每案例保留一份进行中的草稿。

自主成绩和教师发布任务分别保存。B01 由教师通过班级任务发布，继续按三人分岗执行。升级已有本地数据库时执行下面的迁移命令，已初始化的演示账号可直接登录。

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
- 用 `demo_student01` 登录，在 A01 填制凭证并查看报表。
- 用教师账号打开第一组 B01 任务的分岗工作台，分配 `demo_student01` 制单、`demo_student02` 审核和 `demo_student03` 出纳。分别登录完成申请、审核和模拟付款。
- 切回教师账号查看两个案例的结果，在任务详情中退回或通过。退回需要填写理由，历史提交与反馈可回看。

演示命令同时创建会计实训二班及其独立教师账号 `demo_other_teacher`。发布按当时的名单生成任务，小组案例要求每位学生已分组且每组恰好三人。首个小组任务发布后锁定分组，避免事后变更分组带来历史作答访问变化。

使用 `.\.venv\Scripts\python.exe manage.py test` 运行首版回归测试。

## 开发文档

- [软件需求](docs/requirements.md)
- [教学业务流程](docs/workflows.md)
- [开发计划与版本迭代](docs/development-plan.md)
- [开发日志](docs/development-log.md)
- [A01 操作与验收手册](docs/a01-guide.md)
- [B01 操作与验收手册](docs/b01-guide.md)
- [首版联调与课堂试用清单](docs/v0.1-acceptance.md)
- [Gogs 工单](https://gogs.swut.cn/202401070931/accounting-training-platform/issues)
- [Gogs 里程碑](https://gogs.swut.cn/202401070931/accounting-training-platform/milestones)
