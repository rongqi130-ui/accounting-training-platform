# 开发计划与版本迭代

| 迭代 | 执行顺序 | 完成条件 |
| --- | --- | --- |
| [v0.1.0 首版教学试用](https://gogs.swut.cn/202401070931/accounting-training-platform/issues?milestone=1) | #1 确认范围与案例 → #2 共享教学与权限 → #3 基础会计、#4 财务分岗 → #5 集成与试用 | 两条模拟案例跑通，完成越权、退回重提、重复操作回归及课堂试用验收 |
| [v0.2.0 试用改进与模块扩展](https://gogs.swut.cn/202401070931/accounting-training-platform/issues?milestone=2) | #6 汇总反馈、安排改进，评估新增案例、岗位或报表 | 明确扩展范围和验收标准，完成首版回归 |

两个实训模块共享班级、案例、任务与反馈，通过明确接口交换数据。先用最小教学案例验证流程，再依据课堂试用反馈安排扩展。

首版采用 Python / Django 模块化单体与服务端模板，本地开发使用 SQLite，部署目标为 PostgreSQL。共享教学、基础会计和财务分岗分别维护所属业务数据。

A01 与 B01 的案例、分岗和评分采用 [工单 #1 定稿](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/1#issuecomment-4)。[工单 #2](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/2#issuecomment-6) 先交付建班、发布个人或小组任务、学生查看任务和教师反馈。用模拟班级完成演示和回归后，在工单 #5 安排试用班级和日期。两个里程碑当前均无截止日期。

首版已完成开发回归及本地端到端联调，课堂试用尚待安排。结果和试用步骤见 [首版验收清单](v0.1-acceptance.md)。

## 待排期

历史数据导入与历史时间调整保留在 [R-07、R-08](requirements.md#后续需求待选期) 中，当前迭代按首版试用计划推进。后续启动时，先用历史数据样本确认字段映射、时间含义与修订规则。
