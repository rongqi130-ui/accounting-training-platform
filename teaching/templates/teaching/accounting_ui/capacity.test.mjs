/* UI-06-I7: exercises the G-10 capacity wording without a browser DOM.
 *
 * Run: node capacity.test.mjs
 * The rules checked here are the ones the contract fixes: no figure without a
 * receipt, whole-book and query counts are labelled, only the voucher
 * dimension carries a used/limit/remaining line, and a rejection always names
 * the dimension and a next step.
 */
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const source = readFileSync(new URL("./capacity.js", import.meta.url), "utf8");
const sandbox = {window: {}, Intl, Date, Number, Object, Math, Set};
vm.createContext(sandbox);
vm.runInContext(source, sandbox);
const capacity = sandbox.window.AccountingCapacity;

const cases = [];
const test = (name, fn) => { try { fn(); cases.push(["PASS", name]); } catch (error) { cases.push(["FAIL", name + " :: " + error.message]); } };

test("unknown observation draws no number", () => {
  assert.equal(capacity.summarize(null).state, "unknown");
  assert.equal(capacity.summarize(null).value, null);
  assert.match(capacity.summaryLine(null), /未取得可靠统计/);
});

test("1,899 stays below the near threshold", () => {
  const observation = {value: 1899, source: "book", basis: "book", at: "2026-12-13T06:00:00Z"};
  assert.equal(capacity.summarize(observation).state, "ok");
  assert.equal(capacity.summaryLine(observation).includes("剩余 101 张"), true);
});

test("1,900 and 1,999 report near the limit", () => {
  for (const value of [1900, 1999]) {
    const observation = {value, source: "book", basis: "book", at: "2026-12-13T06:00:00Z"};
    const note = capacity.statusNote(observation);
    assert.equal(note.level, "near");
    assert.match(note.text, /接近上限 2000 张/);
    assert.match(note.text, /全账套凭证统计/);
  }
});

test("a successful read of exactly 2,000 reports the boundary and keeps the result", () => {
  const observation = {value: 2000, source: "ledger-query", basis: "query", end: "2026-12-31", at: "2026-12-13T06:00:00Z"};
  const note = capacity.statusNote(observation);
  assert.equal(note.level, "limit");
  assert.match(note.text, /已达到查询上限 2000 张/);
  assert.match(note.text, /已完整显示/);
  assert.doesNotMatch(note.text, /拒绝/);
});

test("a rejected query is not reported as a successful boundary read", () => {
  const observation = {value: 2000, source: "ledger-rejection", basis: "query", end: "2026-12-31", rejected: true};
  const note = capacity.statusNote(observation);
  assert.match(note.text, /服务端拒绝了本次读取/);
  assert.match(note.text, /提前结束日期/);
});

test("whole-book figures are never called a query result", () => {
  const note = capacity.statusNote({value: 2000, basis: "book"});
  assert.match(note.text, /全账套凭证统计/);
  assert.doesNotMatch(note.text, /本次查询/);
});

test("each capacity scope names the dimension and a next step", () => {
  const params = {scope: "vouchers", limit: 2000, actual: 2001, end: "2026-12-31", truncated: true};
  const rejection = capacity.rejection(params);
  assert.equal(rejection.label, "正式凭证");
  assert.match(rejection.text, /截至 2026-12-31/);
  assert.match(rejection.text, /上限 2000/);
  assert.match(rejection.text, /至少 2001/);
  assert.match(rejection.text, /提前结束日期/);
  const lines = capacity.rejection({scope: "lines", limit: 20000, actual: 20001, end: "2026-12-31"});
  assert.match(lines.text, /凭证分录/);
  const entries = capacity.rejection({scope: "entries", limit: 5000, actual: 5001, end: "2026-12-31"});
  assert.match(entries.text, /明细行/);
});

test("byte scopes print bytes and source-level advice", () => {
  const response = capacity.rejection({scope: "response", limit: 8388608, actual: 9000000});
  assert.match(response.text, /8388608 字节/);
  assert.match(response.text, /9000000 字节/);
  const snapshot = capacity.rejection({scope: "snapshot_total", limit: 8388608, actual: 9000000});
  assert.match(snapshot.text, /账套快照/);
  assert.match(snapshot.text, /核对账套来源/);
});

test("an unknown or empty scope falls back instead of guessing", () => {
  assert.match(capacity.rejection(undefined).text, /超出系统处理能力/);
  assert.match(capacity.rejection({scope: "mystery"}).text, /超出系统处理能力/);
  assert.match(capacity.rejection({scope: "vouchers"}).text, /上限|提前结束日期/);
});

test("limits mirror the published service constants", () => {
  assert.deepEqual(
    {vouchers: capacity.LIMITS.vouchers, lines: capacity.LIMITS.lines, entries: capacity.LIMITS.entries,
      accounts: capacity.LIMITS.accounts, depth: capacity.LIMITS.depth},
    {vouchers: 2000, lines: 20000, entries: 5000, accounts: 2000, depth: 64},
  );
});

test("a same-book write invalidates a held query even with no visible observation", () => {
  const summary = {dataset: {}, removeAttribute() {}};
  const page = {
    dataset: {actorScope: "fixture-actor", bookId: "book-a"},
    matches: () => true,
    querySelector: selector => selector === "[data-capacity-summary]" ? summary : null,
  };
  let channel;
  sandbox.document = {querySelector: () => page};
  sandbox.window.addEventListener = () => {};
  sandbox.BroadcastChannel = class {
    constructor() { channel = this; }
  };
  let generation = 1;
  let active = true;
  const controller = capacity.create({scope: page, onLedgerWrite() {
    if (!active) return false;
    active = false;
    generation++;
    return true;
  }});
  controller.publish("observed", {basis: "query", value: 4});
  const oldTicket = generation;
  controller.publish("unknown", {reason: "pending"});
  channel.onmessage({data: "book-b"});
  assert.equal(generation, oldTicket, "a different book must leave the query active");
  channel.onmessage({data: "book-a"});
  if (generation === oldTicket) controller.publish("observed", {basis: "query", value: 4});
  assert.equal(summary.dataset.state, "unknown", "a delayed pre-write receipt must not restore the count");
  assert.match(summary.textContent, /凭证已更新/);
  channel.onmessage({data: "book-a"});
  assert.equal(generation, oldTicket + 1, "duplicate notifications while stale are idle");
  const freshTicket = ++generation;
  active = true;
  if (generation === freshTicket) controller.publish("observed", {basis: "query", value: 5});
  assert.match(summary.textContent, /已使用 5 张.*剩余 1995/);
});

for (const [status, name] of cases) console.log(status.padEnd(5), name);
const failed = cases.filter(([status]) => status === "FAIL");
console.log(`\n${cases.length - failed.length}/${cases.length} passed`);
if (failed.length) process.exitCode = 1;
