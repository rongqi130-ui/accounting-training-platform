/**
 * UI-05-R1 金额专项：直接 require 线上使用的 voucher_workspace.js，
 * 断言展示层解析/合计与服务端 VoucherForm 契约一致，且全部用整数分值计算。
 *
 * 运行：node scripts/amounts.test.js
 */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..");
const SOURCE = path.join("E:/software/kuaiji/v030-ui",
  "basic_accounting/templates/basic_accounting/voucher_workspace.js");
const { parseAmount, formatCents, entrySummary, summarize } = require(SOURCE);

const results = [];
function check(name, fn) {
  try {
    fn();
    results.push({ name, ok: true });
  } catch (error) {
    results.push({ name, ok: false, detail: String(error.message || error) });
  }
}
const amount = (raw) => parseAmount(raw);
const row = (debit, credit) => ({ debit: parseAmount(debit), credit: parseAmount(credit) });

// 1. 全部为空
check("F03-01 全部为空：不计为平衡", () => {
  assert.deepEqual(amount(""), { kind: "empty" });
  const summary = summarize([row("", ""), row("", ""), row("", "")]);
  assert.equal(summary.state, "empty");
  assert.equal(summary.diffText, "—");
  assert.equal(summary.debitText, "—");
  assert.ok(summary.hint.includes("尚未填写"));
  summary.entries.forEach((entry) => assert.equal(entry.state, "empty"));
});

// 2. 仅填写借方
check("F03-02 仅填写借方：部分填写", () => {
  assert.equal(entrySummary(amount("600"), amount("")).state, "partial");
  assert.equal(entrySummary(amount("600"), amount("")).text, "仅填借方 600.00");
  const summary = summarize([row("600", ""), row("", ""), row("", "")]);
  assert.equal(summary.state, "incomplete");
  assert.equal(summary.debitText, "600.00");
  assert.equal(summary.creditText, "0.00");
  assert.ok(summary.hint.includes("3 笔"));
});

// 3. 仅填写贷方
check("F03-03 仅填写贷方：部分填写", () => {
  assert.equal(entrySummary(amount(""), amount("600")).state, "partial");
  assert.equal(entrySummary(amount(""), amount("600")).text, "仅填贷方 600.00");
  assert.equal(summarize([row("", "600")]).state, "incomplete");
});

// 4. 合法整数
check("F03-04 合法整数", () => {
  assert.deepEqual(amount("600"), { kind: "ok", cents: 60000 });
  assert.equal(formatCents(60000), "600.00");
  assert.equal(entrySummary(amount("600"), amount("600")).state, "balanced");
});

// 5. 合法两位小数
check("F03-05 合法两位小数", () => {
  assert.deepEqual(amount("600.25"), { kind: "ok", cents: 60025 });
  assert.deepEqual(amount("0.01"), { kind: "ok", cents: 1 });
  assert.deepEqual(amount("12.3"), { kind: "ok", cents: 1230 });
});

// 6. 精度敏感金额
check("F03-06 0.10 与 0.20 精确比较", () => {
  const summary = summarize([row("0.10", "0.20")]);
  assert.equal(summary.difference, -10);
  assert.equal(summary.entries[0].text, "差额 0.10");
  assert.equal(summary.state, "unbalanced");
  assert.equal(summary.diffText, "0.10");
  // 0.1 + 0.2 用浮点会得到 0.30000000000000004，这里必须是整数分值相加。
  assert.equal(summarize([row("0.10", "0.10"), row("0.20", "0.20")]).difference, 0);
});

// 7. 零金额
check("F03-07 零金额不得计为平衡", () => {
  assert.deepEqual(amount("0"), { kind: "error", reason: "range" });
  assert.deepEqual(amount("0.00"), { kind: "error", reason: "range" });
  const summary = summarize([row("0", "0")]);
  assert.equal(summary.state, "invalid");
  assert.equal(summary.diffText, "—");
});

// 8. 负金额
check("F03-08 负金额不得计为平衡", () => {
  assert.deepEqual(amount("-600"), { kind: "error", reason: "range" });
  assert.deepEqual(amount("-0.01"), { kind: "error", reason: "range" });
  assert.equal(summarize([row("-600", "-600")]).state, "invalid");
});

// 9. 非法字符
check("F03-09 非法字符", () => {
  assert.deepEqual(amount("abc"), { kind: "error", reason: "format" });
  assert.deepEqual(amount("6 00"), { kind: "error", reason: "format" });
  assert.deepEqual(amount("600元"), { kind: "error", reason: "format" });
  assert.deepEqual(amount("."), { kind: "error", reason: "format" });
  assert.deepEqual(amount(" "), { kind: "error", reason: "format" });
  assert.equal(summarize([row("abc", "600")]).state, "invalid");
});

// 10. 三位及更多小数
check("F03-10 小数位超限且不舍入", () => {
  assert.deepEqual(amount("600.255"), { kind: "error", reason: "scale" });
  assert.deepEqual(amount("600.250"), { kind: "error", reason: "scale" });
  assert.deepEqual(amount("0.005"), { kind: "error", reason: "scale" });
  assert.equal(entrySummary(amount("600.255"), amount("600.255")).text, "小数位超出两位");
});

// 11. 科学计数法（与服务端一致：接受）
check("F03-11 科学计数法与后端一致", () => {
  assert.deepEqual(amount("1e3"), { kind: "ok", cents: 100000 });
  assert.deepEqual(amount("1.5e2"), { kind: "ok", cents: 15000 });
  assert.deepEqual(amount("1e-2"), { kind: "ok", cents: 1 });
  assert.deepEqual(amount("1e15"), { kind: "error", reason: "range" });
});

// 12. 千分位与空格
check("F03-12 千分位拒绝、首尾空白接受", () => {
  assert.deepEqual(amount("1,234.50"), { kind: "error", reason: "format" });
  assert.deepEqual(amount(" 600 "), { kind: "ok", cents: 60000 });
  assert.deepEqual(amount("600."), { kind: "ok", cents: 60000 });
  assert.deepEqual(amount(".5"), { kind: "ok", cents: 50 });
  assert.deepEqual(amount("+600"), { kind: "ok", cents: 60000 });
  assert.deepEqual(amount("1_000"), { kind: "ok", cents: 100000 });
  assert.deepEqual(amount("６００"), { kind: "ok", cents: 60000 });
});

// 13. 最大合法金额
check("F03-13 最大合法金额", () => {
  assert.deepEqual(amount("99999999.99"), { kind: "ok", cents: 9999999999 });
  assert.equal(formatCents(9999999999), "99999999.99");
});

// 14. 超出允许范围
check("F03-14 超出允许范围", () => {
  assert.deepEqual(amount("100000000"), { kind: "error", reason: "range" });
  assert.deepEqual(amount("999999999.99"), { kind: "error", reason: "range" });
});

// 15. 多笔差额抵消
check("F03-15 整体差额为 0 但单笔不平", () => {
  const summary = summarize([row("500", "600"), row("200", "100"), row("", "")]);
  assert.equal(summary.state, "incomplete");
  const complete = summarize([row("500", "600"), row("200", "100"), row("50", "50")]);
  assert.equal(complete.difference, 0);
  assert.equal(complete.state, "offset");
  assert.equal(complete.diffText, "0.00");
  assert.ok(complete.hint.includes("未平衡"));
  assert.equal(complete.entries[0].state, "unbalanced");
  assert.equal(complete.entries[1].state, "unbalanced");
  assert.equal(complete.entries[2].state, "balanced");
});

// 16. 草稿恢复后的重算
check("F03-16 恢复后按新值重算", () => {
  const restored = summarize([row("600", "600"), row("2000", "2000"), row("500", "500")]);
  assert.equal(restored.state, "balanced");
  assert.equal(restored.debitText, "3100.00");
  const changed = summarize([row("600", "600"), row("2000", "2000"), row("400", "500")]);
  assert.equal(changed.state, "unbalanced");
  assert.equal(changed.diffText, "100.00");
});

// 附加：全部为 0 时合计不得显示 0.00 已平衡
check("F03-17 全空时合计不显示 0.00", () => {
  const summary = summarize([row("", ""), row("", "")]);
  assert.equal(summary.debitText, "—");
  assert.equal(summary.creditText, "—");
  assert.equal(summary.diffText, "—");
  assert.equal(summary.state, "empty");
});

// 附加：完全平衡
check("F03-18 三笔完全平衡", () => {
  const summary = summarize([row("600", "600"), row("2000", "2000"), row("500", "500")]);
  assert.equal(summary.state, "balanced");
  assert.equal(summary.diffText, "0.00");
  assert.equal(summary.hint, "");
});

// 附加：存在非法金额时合计不得把非法输入当成 0.00
check("F03-19 非法金额时合计显示不可用", () => {
  const summary = summarize([row("abc", ""), row("", "")]);
  assert.equal(summary.state, "invalid");
  assert.equal(summary.debitText, "—");
  assert.equal(summary.creditText, "—");
  assert.equal(summary.diffText, "—");
  const mixed = summarize([row("600", "600"), row("600.255", "600")]);
  assert.equal(mixed.state, "invalid");
  assert.equal(mixed.debitText, "—");
  assert.equal(mixed.creditText, "—");
});

// 附加：与服务端契约逐条对照
check("F03-20 与服务端 VoucherForm 判定一致", () => {
  const backend = JSON.parse(
    fs.readFileSync(path.join(ROOT, "evidence", "backend-contract.json"), "utf8"));
  for (const item of backend) {
    const parsed = parseAmount(item.raw);
    // 空值在服务端是允许的（字段非必填），展示层对应「未填写」，不算判定冲突。
    const displayRejected = parsed.kind === "error";
    assert.equal(displayRejected, !item.valid,
      `输入 ${JSON.stringify(item.raw)} 展示判定 ${parsed.kind} 与服务端 ${item.valid} 不一致`);
    if (parsed.kind === "ok") {
      // 服务端返回的是 Decimal 的普通写法（如 "600"），统一换算成分再比。
      assert.equal(parsed.cents, Math.round(Number(item.value) * 100),
        `输入 ${JSON.stringify(item.raw)} 金额不一致`);
    }
  }
});

const failed = results.filter((item) => !item.ok);
const report = {
  total: results.length,
  passed: results.length - failed.length,
  failed: failed.length,
  cases: results,
};
fs.mkdirSync(path.join(ROOT, "evidence"), { recursive: true });
fs.writeFileSync(path.join(ROOT, "evidence", "amounts-node.json"),
  JSON.stringify(report, null, 1), "utf8");
for (const item of results) {
  console.log(`${item.ok ? "PASS" : "FAIL"} ${item.name}${item.ok ? "" : " :: " + item.detail}`);
}
console.log(`\n${report.passed}/${report.total} 通过，失败 ${report.failed}`);
process.exit(failed.length ? 1 : 0);
