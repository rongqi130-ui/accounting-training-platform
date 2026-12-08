"""用服务端 VoucherForm 实测每个金额输入是否被接受，输出对照 JSON。

不修改任何业务代码，只调用 basic_accounting.forms.VoucherForm。
"""
import json
import os
import sys
from pathlib import Path

import django

ROOT = Path(os.environ["R1_ROOT"])
sys.path[:0] = [str(ROOT / "env"), str(ROOT / "tree-defect")]
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "r1_settings")
os.environ.setdefault("R1_STATE", "state-fix")
django.setup()

from basic_accounting.forms import VoucherForm  # noqa: E402

cases = json.loads((ROOT / "scripts" / "cases.json").read_text(encoding="utf-8"))["cases"]
rows = []
for raw in cases:
    form = VoucherForm({"A01-01-debit_amount": raw}, prefix="A01-01")
    valid = form.is_valid()
    value = form.cleaned_data.get("debit_amount") if valid else None
    messages = [] if valid else [str(m) for m in form.errors.get("debit_amount", [])]
    rows.append({"raw": raw, "valid": valid,
                 "value": format(value, "f") if value is not None else None,
                 "errors": messages})
out = ROOT / "evidence" / "backend-contract.json"
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
for row in rows:
    print(f"{row['raw']!r:14} valid={row['valid']!s:5} {row['value'] or row['errors']}")
