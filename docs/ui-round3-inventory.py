"""第三次双线整合专项源码完整性核查。

在整合工作树内运行，逐项核对两条开发线的功能入口是否同时存在，
并检查共享模板的调用点与样式片段是否完整。
只读取文件与 Git 对象，不写数据库、不改动源码。
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "ui-round3-inventory.json"

FILES = {
    "资源中心模型": "teaching/models.py",
    "资源中心视图": "teaching/resource_views.py",
    "资源中心路由": "teaching/resource_urls.py",
    "七步编辑器视图": "teaching/case_editor_views.py",
    "七步编辑器表单": "teaching/case_editor_forms.py",
    "动态评分引擎": "teaching/dynamic_grading.py",
    "评分规则": "teaching/scoring_rules.py",
    "试评分视图": "teaching/scoring_views.py",
    "动态账套": "teaching/accounting_books.py",
    "动态凭证": "teaching/dynamic_vouchers.py",
    "附件校验": "teaching/attachment_validation.py",
    "迁移0006": "teaching/migrations/0006_dynamic_voucher.py",
    "教师工作台模板": "teaching/templates/teaching/dashboard.html",
    "资源中心模板": "teaching/templates/teaching/resources/index.html",
    "案例编辑器模板": "teaching/templates/teaching/resources/editor.html",
    "试评分模板": "teaching/templates/teaching/resources/scoring_test.html",
    "学生工作台模板": "practice/templates/practice/home.html",
    "学生导航": "practice/templates/practice/student_navigation.html",
    "自主实训目录": "practice/templates/practice/catalog.html",
    "历史成绩模板": "practice/templates/practice/history.html",
    "成绩详情模板": "practice/templates/practice/result.html",
    "错题记录模板": "practice/templates/practice/mistakes.html",
    "错题详情模板": "practice/templates/practice/mistake_detail.html",
    "公共评分明细模板": "practice/templates/practice/grading_details.html",
    "公共评分明细样式": "practice/templates/practice/grading_details.css",
    "实训样式": "practice/templates/practice/practice.css",
    "自动保存脚本": "practice/templates/practice/autosave.js",
}

# 每条：(名称, 文件, 必须命中的正则, 说明)
TOKENS = [
    ("动态凭证单语句读取", "teaching/dynamic_vouchers.py",
     r"order_by\(\"lines__position\"\)\.values\(", "表头与分录由同一 ORM 语句一次取出"),
    ("动态凭证并发专项断言", "teaching/test_voucher_snapshot_reads.py",
     r'assertIn\("LEFT OUTER JOIN"', "专项测试断言实际 SQL 为单条 LEFT OUTER JOIN"),
    ("动态凭证创建", "teaching/dynamic_vouchers.py",
     r"def create_voucher", "创建入口"),
    ("动态凭证修改", "teaching/dynamic_vouchers.py",
     r"def update_voucher|def revise_voucher|def save_voucher", "修改入口"),
    ("账套初始化", "teaching/accounting_books.py",
     r"def initialize", "账套初始化入口"),
    ("动态评分入口", "teaching/dynamic_grading.py",
     r"def grade_", "评分函数"),
    ("七步编辑器步骤", "teaching/case_editor_views.py",
     r"STEP|step", "分步流程"),
    ("UI-04-R1 逐项解析", "practice/templates/practice/grading_details.html",
     r"item\.explanation", "每个检查项渲染自己的解析"),
    ("UI-04-R1 取消 regroup", "practice/templates/practice/grading_details.html",
     r"(?!)", "不得出现 regroup"),
    ("UI-04-R1 保序分段", "practice/templates/practice/grading_details.html",
     r"ifchanged item\.business", "按载荷顺序分段"),
    ("UI-04-R1 空业务兜底", "practice/templates/practice/grading_details.html",
     r"未分类评分项", "空业务文本兜底"),
    ("UI-04-R1 作用域样式", "practice/templates/practice/grading_details.css",
     r"\.sp-grading", "样式限定在 .sp-grading"),
    ("UI-04 中性得分", "practice/templates/practice/practice.css",
     r"\.sp-score \{", "统一中性得分类"),
]

FORBIDDEN = [
    ("旧分档类名", r"sp-score--(good|mid|low)", "*.html,*.css"),
    ("旧明细样式", r"sp-detail-table|sp-details", "*.html,*.css"),
    ("无依据分档文案", r"及格线|优秀线|通过率|合格率", "*.html"),
]

CALL_SITES = {
    "practice/templates/practice/result.html": "practice/grading_details",
    "practice/templates/practice/mistake_detail.html": "practice/grading_details",
    "teaching/templates/teaching/resources/scoring_test.html": "practice/grading_details",
}


def read(rel):
    path = ROOT / rel
    return path.read_text(encoding="utf-8") if path.is_file() else None


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8")


def main():
    results = {"files": [], "tokens": [], "forbidden": [], "call_sites": [], "failures": []}

    for name, rel in FILES.items():
        exists = (ROOT / rel).is_file()
        results["files"].append({"name": name, "path": rel, "exists": exists})
        if not exists:
            results["failures"].append(f"缺失文件：{rel}（{name}）")

    for name, rel, pattern, note in TOKENS:
        text = read(rel)
        if text is None:
            results["tokens"].append({"name": name, "path": rel, "ok": False, "note": "文件缺失"})
            results["failures"].append(f"{name}：文件缺失 {rel}")
            continue
        if name == "UI-04-R1 取消 regroup":
            ok = "regroup" not in text
        else:
            ok = re.search(pattern, text) is not None
        results["tokens"].append({"name": name, "path": rel, "ok": ok, "note": note})
        if not ok:
            results["failures"].append(f"{name}：未命中 {rel}")

    for name, pattern, globs in FORBIDDEN:
        hits = []
        for glob in globs.split(","):
            for path in ROOT.rglob(glob.strip()):
                if any(part in {".git", "docs", "__pycache__"} for part in path.parts):
                    continue
                try:
                    text = path.read_text(encoding="utf-8")
                except (UnicodeDecodeError, OSError):
                    continue
                for match in re.finditer(pattern, text):
                    line = text[: match.start()].count("\n") + 1
                    hits.append(f"{path.relative_to(ROOT).as_posix()}:{line}")
        results["forbidden"].append({"name": name, "pattern": pattern, "hits": hits})
        if hits:
            results["failures"].append(f"{name} 残留：{hits[:5]}")

    for rel, token in CALL_SITES.items():
        text = read(rel) or ""
        ok = token in text
        results["call_sites"].append({"path": rel, "includes": token, "ok": ok})
        if not ok:
            results["failures"].append(f"公共模板调用点未引入样式：{rel}")

    head = git("rev-parse", "HEAD").stdout.strip()
    parents = git("rev-list", "--parents", "-n", "1", "HEAD").stdout.strip().split()[1:]
    results["head"] = head
    results["parents"] = parents
    results["tree"] = git("rev-parse", "HEAD^{tree}").stdout.strip()
    if len(parents) != 2:
        results["failures"].append(f"整合提交父级数量异常：{parents}")

    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"HEAD {head[:7]} 树 {results['tree'][:12]} 父级 {[p[:7] for p in parents]}")
    print(f"文件 {sum(1 for f in results['files'] if f['exists'])}/{len(results['files'])}")
    print(f"令牌 {sum(1 for t in results['tokens'] if t['ok'])}/{len(results['tokens'])}")
    print(f"禁用项 {sum(1 for f in results['forbidden'] if not f['hits'])}/{len(results['forbidden'])}")
    print(f"调用点 {sum(1 for c in results['call_sites'] if c['ok'])}/{len(results['call_sites'])}")
    if results["failures"]:
        print("失败：")
        for item in results["failures"]:
            print("  -", item)
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
