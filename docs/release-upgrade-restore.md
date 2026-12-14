# V0.3.0 数据库升级、备份与恢复

## 演练范围

从 V0.2.2 既有 Chrome 验收数据库创建只读快照，在副本内补充代表性的班级、A01 已提交凭证与 B01 任务。阶段推进经过 `teaching.0008_discardedvoucherrequest`、`0009_teaching_publish`、`0010_dynamic_training`。另在 0008 和 0009 版本补充教师账套、动态任务、学生账套与附件，验证升级前后的相同主键及原字段。候选也从空库应用了全部迁移。

V0.2.2 文件保留原样。演练比较原用户、班级、任务、提交、实训作答及得分的实际数据，检查现有账套及冻结设置。用 SQLite 快照备份并恢复到另一文件，恢复库执行完整性与外键检查，并对附件字节重新计算 SHA-256。演练覆盖历史验收副本与补充的合成记录，正式历史库的样本仍需在审批后按同一流程复核。

## 升级窗口

1. 核对批准的源码提交、数据库路径、持久卷和服务运行账号。确认当前业务版本和 Django 迁移记录。把承诺保留的用户、班级、任务、提交、成绩、账套及附件条数记录在受限位置。
2. 暂停入口写入并等待正在保存、评分或提交的请求完成。停止旧应用后做切换前快照。将备份放到私有目录和独立受控存储，记录文件 SHA-256、时间、源码版本和 SQLite 版本。备份后先恢复到独立目录验证。
3. 对恢复出的副本运行新版升级和检查。确认迁移后旧行仍可读取，旧 A01、B01、自主实训和附件可访问，最终迁移到 0010。核对数据库完整性和外键。
4. 在批准窗口将维护中的目标库升级后执行配置检查和静态收集。运行候选服务，先用授权验收账号核对登录、任务、报表与附件，再开放会话。
5. 保留升级前最后一份经验证的快照。上线后按校方保留策略与恢复点目标定时备份，定期恢复演练。把数据库和附件放在同一一致性快照中。本版本的业务附件是数据库 BLOB，没有要单独同步的附件目录。

以下命令在设置了对应生产环境变量的目录执行。先核对数据库路径，再执行实际迁移。

```console
python manage.py showmigrations --plan
python manage.py migrate --plan
python manage.py migrate --noinput
python manage.py check --deploy --fail-level ERROR
python manage.py makemigrations --check --dry-run
python manage.py collectstatic --noinput
```

## 一致性备份及恢复

使用 SQLite Backup API 从数据库连接取得一致性快照，可把以下示例保存为 `sqlite_snapshot.py`，参数分别是源库及新输出文件。目标目录和文件权限由运维预先设置。恢复时也用同样命令把备份复制到一个尚不存在的文件，然后在服务停止时切换数据目录。[SQLite Online Backup API](https://www.sqlite.org/backup.html)

```python
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

source = Path(sys.argv[1]).resolve(strict=True)
target = Path(sys.argv[2]).resolve()
if target == source or not source.is_file() or target.exists():
    raise SystemExit("Use an existing source database and a new destination.")
with target.open("xb"):
    pass
with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as reader:
    with closing(sqlite3.connect(target)) as writer:
        reader.backup(writer)
        if writer.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise SystemExit("Backup failed integrity validation.")
        if writer.execute("PRAGMA foreign_key_check").fetchone():
            raise SystemExit("Backup contains foreign key errors.")
```

恢复后核对备份 SHA-256、迁移记录、关键表计数和抽样主键，在独立浏览器会话核对已提交成绩与附件。若需回滚，先停止新版本与入口写入，保全当前库及升级后新增记录，再运行原应用与原版本备份。恢复升级前快照会回到该快照时点，之后的新作答和成绩需要按批准的处置方案处理。不要对运行中的 SQLite 单独复制主文件来替代一致性备份。
