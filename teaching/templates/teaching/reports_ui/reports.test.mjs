/* 3B-3-UI-01：报表展示层纯函数测试。
 *
 * Run: node reports.test.mjs
 * 覆盖任务书的前端一致性要求：金额只做展示格式化、null 不得变成 0、
 * 负数保留负号、诊断分组、查询代次隔离。
 */
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const source = readFileSync(new URL("./reports.js", import.meta.url), "utf8");
const sandbox = {window: {}, Intl, Date, Number, Object, Math, Set, AbortController};
vm.createContext(sandbox);
vm.runInContext(source, sandbox);
const ui = sandbox.window.ReportsUI;

const cases = [];
const test = (name, fn) => {
  try {
    fn();
    cases.push(["PASS", name]);
  } catch (error) {
    cases.push(["FAIL", name + " :: " + error.message]);
  }
};

test("null is rendered as a dash, never as zero", () => {
  assert.equal(ui.formatAmount(null), "—");
  assert.equal(ui.formatAmount(undefined), "—");
  assert.equal(ui.formatAmount(""), "—");
  assert.equal(ui.formatAmount(0), "—");
  assert.equal(ui.formatAmount("0.00"), "0.00");
});

test("amounts keep two decimals and group thousands", () => {
  assert.equal(ui.formatAmount("67500.00"), "67,500.00");
  assert.equal(ui.formatAmount("1234567.89"), "1,234,567.89");
  assert.equal(ui.formatAmount("0.50"), "0.50");
});

test("negative amounts keep the minus sign", () => {
  assert.equal(ui.formatAmount("-80000.00"), "-80,000.00");
  assert.equal(ui.formatAmount("-0.01"), "-0.01");
});

test("malformed amounts fall back to the dash", () => {
  assert.equal(ui.formatAmount("1234"), "—");
  assert.equal(ui.formatAmount("1,234.00"), "—");
  assert.equal(ui.isAmount("1234.00"), true);
  assert.equal(ui.isAmount("-0.05"), true);
});

test("column reasons are explained, unknown reasons stay generic", () => {
  assert.match(ui.columnReason("period_not_start_from_january"), /1 月 1 日/);
  assert.match(ui.columnReason("cross_year_period_unsupported"), /跨年度/);
  assert.match(ui.columnReason("opening_incomplete"), /期初/);
  assert.match(ui.columnReason("unknown_code"), /不可用/);
});

test("severity maps to block / degrade / info levels", () => {
  assert.equal(ui.severityMeta("block_report").level, "block");
  assert.equal(ui.severityMeta("block_item").level, "block");
  assert.equal(ui.severityMeta("degrade_column").level, "degrade");
  assert.equal(ui.severityMeta("warn").level, "warn");
  assert.equal(ui.severityMeta("info").level, "info");
  assert.equal(ui.severityMeta(null).level, "info");
});

test("checks are grouped in block, degrade, warn, info order", () => {
  const groups = ui.groupChecks([
    {code: "C19b", severity: "degrade_column"},
    {code: "C14c", severity: "info"},
    {code: "C03b", severity: "block_report"},
  ]);
  assert.equal(groups.map(group => group.level).join(","), "block,degrade,info");
  assert.equal(groups[0].items[0].check.code, "C03b");
});

test("only block_report blocks a whole report", () => {
  assert.equal(ui.hasBlockingCheck([{severity: "block_report"}]), true);
  assert.equal(ui.hasBlockingCheck([{severity: "block_item"}]), false);
  assert.equal(ui.hasBlockingCheck([{severity: "degrade_column"}]), false);
  assert.equal(ui.hasBlockingCheck([]), false);
});

test("blocked items are collected from block_item checks", () => {
  const ids = ui.blockedItemIds([
    {severity: "block_item", target: {item: "BS_CASH"}},
    {severity: "block_item", target: {}},
    {severity: "info", target: {item: "BS_INVENTORY"}},
  ]);
  assert.deepEqual(ids, ["BS_CASH"]);
});

test("target text names columns, accounts and reports", () => {
  const text = ui.targetText({
    columns: ["year_opening"], account: "6117", name: "其他收益",
    amount: "10000.00", report: "income_statement",
  });
  assert.match(text, /年初余额/);
  assert.match(text, /6117 其他收益/);
  assert.match(text, /10,000.00/);
  assert.match(text, /利润表/);
});

test("an all-null report is treated as empty", () => {
  assert.equal(ui.isEmptyReport({items: [{amounts: {period: null, ytd: null}}]}), true);
  assert.equal(ui.isEmptyReport({items: [{amounts: {period: "0.00"}}]}), false);
  assert.equal(ui.isEmptyReport({items: []}), true);
  assert.equal(ui.isEmptyReport(null), true);
});

test("a new round invalidates earlier tickets but shares one generation", () => {
  const gate = ui.createGate();
  const first = gate.begin();
  assert.equal(gate.isCurrent(first), true);
  const second = gate.begin();
  assert.equal(gate.isCurrent(first), false);
  assert.equal(gate.isCurrent(second), true);
  assert.equal(first.generation + 1, second.generation);
});

test("closing the gate invalidates in-flight tickets", () => {
  const gate = ui.createGate();
  const ticket = gate.begin();
  gate.close();
  assert.equal(gate.isCurrent(ticket), false);
});

test("backend severity degrade_item maps to the degrade group", () => {
  // 正式后端用 degrade_item 表示单项目降级（如 C17 利息明细证据不足）。
  assert.equal(ui.severityMeta("degrade_item").level, "degrade");
  assert.match(ui.severityMeta("degrade_item").label, /降级/);
});

test("degrade_item checks sort into the degrade group, not info", () => {
  const groups = ui.groupChecks([
    {code: "C17", severity: "degrade_item"},
    {code: "C19b", severity: "degrade_column"},
  ]);
  const degrade = groups.find(group => group.level === "degrade");
  assert.ok(degrade, "应存在 degrade 分组");
  // vm 沙箱里的数组来自另一个 realm，deepEqual 会因原型不同而失败，比较字符串更稳。
  assert.equal(degrade.items.map(entry => entry.check.code).join(","), "C17,C19b");
});

test("backend column reason for a blocked report is explained", () => {
  // 后端在利润表阻断时把本期列标记为 income_statement_blocked。
  assert.match(ui.columnReason("income_statement_blocked"), /阻断|不出数/);
});

test("only a report with no figures at all counts as empty", () => {
  // 真实零金额必须与“无数据”区分：全为 "0.00" 不是空报表。
  assert.equal(ui.isEmptyReport({items: [{amounts: {closing: "0.00", year_opening: "0.00"}}]}), false);
  assert.equal(ui.isEmptyReport({items: [{amounts: {closing: null, year_opening: null}}]}), true);
});

const failures = cases.filter(([status]) => status === "FAIL");
for (const [status, name] of cases) console.log(status + " " + name);
console.log(`\n${cases.length - failures.length}/${cases.length} passed`);
if (failures.length) process.exit(1);
