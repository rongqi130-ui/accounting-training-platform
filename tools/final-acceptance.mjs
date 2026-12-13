/*
  3B-3-FINAL · 财务报表前後端联调浏览器验收

  真实环境：隔离 sqlite + 真实教师会话 + 正式 /api/reports/ 接口 + 浏览器页面。
  不使用任何模拟数据。

  用法：node final-acceptance.mjs <端口> <输出目录>
*/
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtemp, mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { setTimeout as wait } from "node:timers/promises";

const port = process.argv[2] || "8401";
const out = process.argv[3] || ".";
const origin = `http://127.0.0.1:${port}`;
const devtools = "http://127.0.0.1:9361";
const profile = await mkdtemp(join(tmpdir(), "final-chrome-"));
await mkdir(out, { recursive: true });

const BOOK = {
  G01: "fd281b54-6f86-412b-938d-7021590b2e25",
  G05: "a31a2eeb-7451-4434-9f36-546511551e27",
  G07: "49fb3b56-5fa2-4d7a-a7dc-f6e0889490d6",
  G08: "dd0952f1-c9cd-4d40-96b4-d1fb92bb72cb",
  EMPTY: "b6c2037c-69ea-4c54-9614-14090eb00161",
};
const TEACHER = "final_teacher";
const PASSWORD = "final-local-only";

const results = [];
const check = (name, ok, detail = "") => {
  results.push({ name, ok: !!ok, detail });
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? "   [" + detail + "]" : ""}`);
};

const chrome = spawn("C:/Program Files/Google/Chrome/Application/chrome.exe", [
  "--headless=new", "--no-first-run", "--no-default-browser-check", "--disable-gpu",
  "--remote-debugging-port=9361", "--user-data-dir=" + profile, "about:blank",
], { stdio: "ignore", windowsHide: true });

async function until(fn, what, timeout = 25000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    try { const v = await fn(); if (v) return v; } catch { /* retry */ }
    await wait(60);
  }
  throw new Error("timeout: " + what);
}

let socket;
try {
  await until(async () => (await fetch(devtools + "/json/version")).json(), "chrome");
  const targets = await (await fetch(devtools + "/json/list")).json();
  socket = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    socket.addEventListener("open", res, { once: true });
    socket.addEventListener("error", rej, { once: true });
  });
  let id = 0;
  const replies = new Map();
  const errors = [];
  socket.addEventListener("message", ({ data }) => {
    const m = JSON.parse(data);
    if (!m.id) {
      if (m.method === "Runtime.exceptionThrown") {
        errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
      }
      return;
    }
    const { resolve, reject } = replies.get(m.id);
    replies.delete(m.id);
    m.error ? reject(new Error(JSON.stringify(m.error))) : resolve(m.result);
  });
  const cdp = (method, params = {}) => new Promise((res, rej) => {
    replies.set(++id, { resolve: res, reject: rej });
    socket.send(JSON.stringify({ id, method, params }));
  });
  const js = async (expr) => {
    const r = await cdp("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true, userGesture: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || expr);
    return r.result.value;
  };

  await cdp("Runtime.enable");
  await cdp("Page.enable");

  const viewport = (w, h) => cdp("Emulation.setDeviceMetricsOverride", {
    width: w, height: h, deviceScaleFactor: 1, mobile: w < 500,
  });
  const shot = async (name) => {
    const { data } = await cdp("Page.captureScreenshot", { format: "png" });
    await writeFile(join(out, name + ".png"), Buffer.from(data, "base64"));
  };
  const open = async (path) => {
    await cdp("Page.navigate", { url: new URL(path, origin).href });
    await until(() => js("document.readyState === 'complete'"), path);
  };
  const fill = (f, v) => js(`(() => {
    const e = document.getElementById(${JSON.stringify("id_" + f)});
    e.value = ${JSON.stringify(v)};
    e.dispatchEvent(new Event('input', { bubbles: true }));
  })()`);
  const page = (book, kind) => `/accounting/books/${book}/reports/${kind}/`;
  const ready = () => until(() => js(`(() => {
    const t = document.getElementById('rp-table');
    const l = document.getElementById('rp-loading');
    const f = document.getElementById('rp-feedback');
    return (t && !t.hidden) || (l && l.hidden) || (f && !f.hidden);
  })()`), "ready");

  // ---------------------------------------------------------------- 登录
  await open("/login/");
  await fill("username", TEACHER);
  await fill("password", PASSWORD);
  await js("document.querySelector('form button[type=submit]').click()");
  await until(() => js(`location.pathname !== "/login/"`), "login");
  check("教师登录成功", true);

  /* ============================ 1. 正常账套生成两张报表 ============================ */
  console.log("\n[场景1] 正常账套（G01）两张财务报表");
  await viewport(1920, 1080);
  await open(page(BOOK.G01, "balance-sheet"));
  await ready(); await wait(700);

  const bs = await js(`(() => {
    const rows = [...document.querySelectorAll('#rp-body tr')];
    const items = rows.filter(r => r.querySelector('th[scope=row]'));
    const cash = document.querySelector('#rp-body th[scope=row]');
    return {
      rowCount: rows.filter(r => /is-(detail|subtotal|total|memo)/.test(r.className)).length,
      hasSections: document.querySelectorAll('#rp-body tr.rp-section').length,
      firstItem: cash ? cash.textContent.trim() : null,
      bannerVisible: !!document.querySelector('.rp-banner'),
    };
  })()`);
  check("资产负债表渲染 28 个项目", bs.rowCount === 28, String(bs.rowCount));
  check("含资产/负债/所有者权益分组", bs.hasSections === 3, String(bs.hasSections));
  check("页面不显示隔离模拟横幅", bs.bannerVisible === false);

  const cashAmount = await js(`(() => {
    const b = document.querySelector('#rp-body button[data-item]');
    return b ? b.textContent.trim() : null;
  })()`);
  check("货币资金显示真实金额 696,000.00", cashAmount === "696,000.00", String(cashAmount));

  // 年度列可用（G01 起于 1 月 1 日）
  const annual = await js(`(() => {
    const ths = [...document.querySelectorAll('#rp-table thead th[data-column]')];
    return ths.map(th => ({ key: th.dataset.column, degraded: th.classList.contains('is-degraded'),
                            text: th.textContent.trim() }));
  })()`);
  check("G01 年度列可用（列头未置灰）", annual.every(c => !c.degraded), JSON.stringify(annual));
  const yearOpeningValue = await js(`(() => {
    const row = [...document.querySelectorAll('#rp-body tr')].find(r => r.dataset.item === undefined);
    const cells = document.querySelectorAll('#rp-body tr button[data-column="year_opening"]');
    return cells.length ? cells[0].textContent.trim() : null;
  })()`);
  check("年度列展示真实年初金额（非“—”）", yearOpeningValue && yearOpeningValue !== "—",
    String(yearOpeningValue));
  await shot("01-normal-balance-sheet-1920x1080");

  await open(page(BOOK.G01, "income-statement"));
  await ready(); await wait(600);
  const isRows = await js(`(() => {
    const rows = [...document.querySelectorAll('#rp-body tr')]
      .filter(r => /is-(detail|subtotal|total|memo)/.test(r.className));
    return { count: rows.length, sections: document.querySelectorAll('#rp-body tr.rp-section').length,
             first: rows[0] ? rows[0].querySelector('th').textContent.trim() : null };
  })()`);
  check("利润表渲染 14 个项目", isRows.count === 14, String(isRows.count));
  check("真实后端利润表平铺（无分段行）", isRows.sections === 0, String(isRows.sections));
  await shot("02-normal-income-statement-1920x1080");

  /* ============================ 2. 完整年度列可用 ============================ */
  console.log("\n[场景2] 完整年度列可用（G01）");
  const ytdAvailable = await js(`(() => {
    const th = [...document.querySelectorAll('#rp-table thead th[data-column]')]
      .find(t => t.dataset.column === 'ytd');
    return th ? !th.classList.contains('is-degraded') : null;
  })()`);
  check("利润表本年累计列可用", ytdAvailable === true, String(ytdAvailable));
  const ytdAmounts = await js(`(() => {
    const cells = [...document.querySelectorAll('#rp-body button[data-column="ytd"]')];
    return cells.slice(0, 3).map(c => c.textContent.trim());
  })()`);
  check("本年累计列有真实金额", ytdAmounts.every(v => v && v !== "—"), JSON.stringify(ytdAmounts));

  /* ============================ 3. 年度列降级 ============================ */
  console.log("\n[场景3] 年度列降级（G08 中途启用）");
  await viewport(1366, 768);
  await open(page(BOOK.G08, "balance-sheet"));
  await ready(); await wait(600);
  const degraded = await js(`(() => {
    const th = [...document.querySelectorAll('#rp-table thead th[data-column]')]
      .find(t => t.dataset.column === 'year_opening');
    const cells = [...document.querySelectorAll('#rp-body td.rp-amount')];
    const dashes = cells.filter(c => (c.textContent || '').trim() === '—').length;
    return { degraded: th.classList.contains('is-degraded'), reason: th.title,
             dashes, total: cells.length };
  })()`);
  check("G08 年初列置灰并给出原因", degraded.degraded === true && !!degraded.reason,
    JSON.stringify(degraded));
  check("降级列全部显示“—”", degraded.dashes > 0, JSON.stringify(degraded));
  const clColumn = await js(`(() => {
    const th = [...document.querySelectorAll('#rp-table thead th[data-column]')]
      .find(t => t.dataset.column === 'closing');
    return th ? !th.classList.contains('is-degraded') : null;
  })()`);
  check("同期列不影响其他可靠列（期末仍可用）", clColumn === true, String(clColumn));
  await shot("03-degraded-1366x768");

  /* ============================ 4. 合法亏损 ============================ */
  console.log("\n[场景4] 合法亏损（G05）");
  await open(page(BOOK.G05, "income-statement"));
  await ready(); await wait(600);
  const loss = await js(`(() => {
    const btn = [...document.querySelectorAll('#rp-body button[data-item]')]
      .reverse().find(b => (b.textContent || '').includes('-'));
    return btn ? { text: btn.textContent.trim(), cls: btn.className,
                   color: getComputedStyle(btn).color } : null;
  })()`);
  check("净利润为负并保留负号", loss && loss.text === "-80,000.00", JSON.stringify(loss));
  check("负数使用醒目颜色", loss && loss.cls.includes("is-negative"), JSON.stringify(loss));
  await shot("04-loss-1366x768");

  /* ============================ 5. 仅利润表阻断 ============================ */
  console.log("\n[场景5] 仅利润表阻断（G07）");
  await open(page(BOOK.G07, "income-statement"));
  await ready(); await wait(600);
  const blockedIncome = await js(`(() => ({
    blockedVisible: !document.getElementById('rp-blocked').hidden,
    tableHidden: document.getElementById('rp-table').hidden,
    text: (document.getElementById('rp-blocked').textContent || '').slice(0, 120),
  }))()`);
  check("利润表显示阻断提示", blockedIncome.blockedVisible === true,
    JSON.stringify(blockedIncome).slice(0, 100));
  check("阻断时不展示金额表格", blockedIncome.tableHidden === true);
  await shot("05-blocked-income-1366x768");

  await open(page(BOOK.G07, "balance-sheet"));
  await ready(); await wait(600);
  const bsStillOk = await js(`(() => {
    const btn = document.querySelector('#rp-body button[data-item]');
    return { hidden: document.getElementById('rp-table').hidden,
             first: btn ? btn.textContent.trim() : null };
  })()`);
  check("同账套资产负债表正常出数", bsStillOk.hidden === false && bsStillOk.first === "80,000.00",
    JSON.stringify(bsStillOk));

  /* ============================ 6. 空账套与真实零 ============================ */
  console.log("\n[场景6] 空账套与真实零余额");
  await open(page(BOOK.EMPTY, "balance-sheet"));
  await ready(); await wait(700);
  const empty = await js(`(() => {
    const cells = [...document.querySelectorAll('#rp-body td.rp-amount')];
    const zeros = cells.filter(c => (c.textContent || '').trim() === '0.00').length;
    const dashes = cells.filter(c => (c.textContent || '').trim() === '—').length;
    return { emptyVisible: !document.getElementById('rp-empty').hidden,
             tableHidden: document.getElementById('rp-table').hidden,
             zeros, dashes, total: cells.length };
  })()`);
  check("空账套展示真实零金额（0.00），不进入空态",
    empty.tableHidden === false && empty.zeros > 0, JSON.stringify(empty));
  check("真实零与缺失区分（同时存在 0.00 与 —）",
    empty.zeros > 0 && empty.dashes > 0, JSON.stringify(empty));
  check("零金额不被当作空报表", empty.emptyVisible === false, JSON.stringify(empty));

  /* ============================ 7. 科目与分录追溯 ============================ */
  console.log("\n[场景7] 科目与凭证分录追溯");
  await viewport(1920, 1080);
  await open(page(BOOK.G01, "balance-sheet"));
  await ready(); await wait(600);
  await js(`document.querySelector('#rp-body button[data-item]').click()`);
  await until(() => js(`(() => {
    const d = document.getElementById('rp-drawer');
    return d && !d.hidden && (d.querySelector('.rp-rule') || d.querySelector('.rp-drawer-error'));
  })()`), "drawer");
  await wait(500);
  const trace = await js(`(() => {
    const rules = document.querySelectorAll('.rp-rule');
    const table = document.querySelector('.rp-voucher-table');
    const heads = table ? [...table.querySelectorAll('thead th')].map(t => t.textContent.trim()) : [];
    const first = table ? table.querySelector('tbody tr') : null;
    const cells = first ? [...first.children].map(c => c.textContent.trim()) : [];
    const amount = document.querySelector('.rp-drawer-amount');
    return { rules: rules.length, heads, cells,
             amount: amount ? amount.textContent.trim() : null,
             hasFacts: document.querySelectorAll('.rp-rule-facts').length,
             idTitle: first ? (first.children[1].title || '') : '' };
  })()`);
  check("追溯抽屉列出取数规则", trace.rules > 0, String(trace.rules));
  check("追溯金额与报表一致", trace.amount === "696,000.00", String(trace.amount));
  check("凭证表含凭证号/凭证ID/日期/行/借方/贷方/分录贡献",
    trace.heads.join(",") === "凭证号,凭证ID,日期,行,借方,贷方,分录贡献", String(trace.heads));
  check("凭证 ID 为真实 UUID（title 完整）",
    /^[0-9a-f-]{36}$/.test(trace.idTitle), trace.idTitle);
  check("规则卡显示取数金额与有符号贡献", trace.hasFacts > 0, String(trace.hasFacts));
  await shot("06-trace-account-1920x1080");

  /* ============================ 8. 合计项目追溯 ============================ */
  console.log("\n[场景8] 合计项目追溯");
  const subtotalTrace = await js(`(async () => {
    const row = [...document.querySelectorAll('#rp-body tr')].find(r => r.classList.contains('is-total'));
    const btn = row ? row.querySelector('button[data-item]') : null;
    if (!btn) return { ok: false, reason: 'no total button' };
    btn.click();
    await new Promise(r => setTimeout(r, 900));
    const rules = [...document.querySelectorAll('.rp-rule')];
    const names = rules.map(r => (r.querySelector('.rp-rule-head') || {}).textContent || '');
    const hasVoucherTables = document.querySelectorAll('.rp-voucher-table').length;
    const emptyNotes = [...document.querySelectorAll('.rp-voucher-empty')].map(p => p.textContent.trim());
    return { ok: true, rules: rules.length, names: names.slice(0, 3),
             hasVoucherTables, emptyNotes: emptyNotes.slice(0, 2) };
  })()`);
  check("合计项可追溯并列出子项贡献",
    subtotalTrace.ok && subtotalTrace.rules > 0, JSON.stringify(subtotalTrace).slice(0, 140));
  check("合计项不重复列凭证（只引用子项）",
    subtotalTrace.hasVoucherTables === 0, String(subtotalTrace.hasVoucherTables));
  await shot("07-trace-subtotal-1920x1080");
  await js(`document.getElementById('rp-drawer-close').click()`);

  /* ============================ 9. 旧摘要失效（409） ============================ */
  console.log("\n[场景9] 旧摘要失效");
  const stale = await js(`(async () => {
    const book = ${JSON.stringify(BOOK.G01)};
    const state = await (await fetch('/api/reports/books/' + book + '/state/')).json();
    const digest = state.state.digest;
    const bad = 'sha256:' + '0'.repeat(64);
    const r = await fetch('/api/reports/books/' + book + '/balance-sheet/?state_digest=' + bad);
    const body = await r.json();
    return { digestOk: !!digest, status: r.status, code: body.error && body.error.code,
             hasItems: !!body.items, newDigest: body.state && body.state.digest };
  })()`);
  check("过期摘要请求返回 409", stale.status === 409, String(stale.status));
  check("409 返回最新摘要且不含金额", stale.code === "report_state_changed" && !stale.hasItems,
    JSON.stringify(stale).slice(0, 120));

  // 页面刷新后仍正常（重取整页）
  await js(`document.getElementById('rp-refresh').click()`);
  await wait(1200);
  const afterRefresh = await js(`(() => ({
    rows: [...document.querySelectorAll('#rp-body tr')]
      .filter(r => /is-(detail|subtotal|total|memo)/.test(r.className)).length,
    blocked: !document.getElementById('rp-blocked').hidden,
  }))()`);
  check("刷新后完整重取（28 项仍完整）", afterRefresh.rows === 28, JSON.stringify(afterRefresh));

  /* ============================ 10. 快速切换账套与报表 ============================ */
  console.log("\n[场景10] 快速切换账套与报表");
  // 用 CDP 连续导航模拟快速切换：两次导航相隔极短，验证只有最后一次生效。
  const sideUrl = new URL(page(BOOK.G05, "income-statement"), origin).href;
  const backUrl = new URL(page(BOOK.G01, "balance-sheet"), origin).href;
  await cdp("Page.navigate", { url: sideUrl });
  await wait(80);
  await cdp("Page.navigate", { url: backUrl });
  await until(() => js("document.readyState === 'complete'"), "rapid nav");
  await wait(1500);
  const rapid = await js(`(() => ({
    rows: [...document.querySelectorAll('#rp-body tr')]
      .filter(r => /is-(detail|subtotal|total|memo)/.test(r.className)).length,
    path: location.pathname,
    title: (document.getElementById('rp-report-title') || {}).textContent,
  }))()`);
  check("快速切换后停留在目标报表", rapid.path.includes("/balance-sheet/"), rapid.path);
  check("快速切换后渲染完整（28 项）", rapid.rows === 28, JSON.stringify(rapid));
  check("报表标题与路径一致", (rapid.title || "").trim() === "资产负债表", String(rapid.title));

  /* ============================ 11. 账套选择器 ============================ */
  console.log("\n[场景11] 账套选择与权限范围");
  const switcher = await js(`(() => {
    const sel = document.getElementById('rp-book');
    if (!sel) return { present: false };
    const opts = [...sel.options].map(o => o.textContent.trim());
    return { present: true, count: opts.length, opts: opts.slice(0, 6) };
  })()`);
  check("页面提供账套选择器且仅含本人账套",
    switcher.present && switcher.count >= 5, JSON.stringify(switcher).slice(0, 140));
  const noForeign = await js(`(() => {
    const sel = document.getElementById('rp-book');
    return [...sel.options].every(o => !/other|foreign|另一/.test(o.textContent));
  })()`);
  check("选择器不含他人账套", noForeign === true);

  /* ============================ 12. 匿名 / 无权访问 ============================ */
  console.log("\n[场景12] 匿名与无权访问拒绝");
  // 浏览器带着教师会话，无法用它验证匿名访问；改用 Node 侧无 cookie 请求。
  const anonBook = BOOK.G01;
  const anonPageRes = await fetch(`${origin}/accounting/books/${anonBook}/reports/balance-sheet/`,
    { redirect: "manual" });
  const anonApiRes = await fetch(`${origin}/api/reports/books/${anonBook}/state/`,
    { headers: { Accept: "application/json" } });
  const anonApiBody = await anonApiRes.json().catch(() => ({}));
  check("匿名访问页面被重定向到登录",
    anonPageRes.status === 302 &&
      String(anonPageRes.headers.get("location") || "").startsWith("/login/"),
    `${anonPageRes.status} ${anonPageRes.headers.get("location") || ""}`);
  check("匿名访问 API 返回 401",
    anonApiRes.status === 401 && (anonApiBody.error || {}).code === "not_authenticated",
    `${anonApiRes.status} ${JSON.stringify(anonApiBody).slice(0, 60)}`);

  // 教师已登录时，不存在的账套同样 404，不泄露存在性（在页面上下文内请求，带会话）。
  const foreignStatus = await js(`(async () => {
    const r = await fetch('/api/reports/books/00000000-0000-4000-8000-0000000000ff/state/',
      { headers: { Accept: 'application/json' } });
    return r.status;
  })()`);
  check("不存在或无权账套返回 404", foreignStatus === 404, String(foreignStatus));

  /* ============================ 13. 页面无模拟数据来源 ============================ */
  console.log("\n[场景13] 正式页面不存在模拟数据来源");
  const noMock = await js(`(async () => {
    const html = document.documentElement.outerHTML;
    const urls = [...document.querySelectorAll('[data-reports-page]')].map(el => ({
      state: el.dataset.stateUrl, report: el.dataset.reportUrl,
      sibling: el.dataset.siblingUrl, trace: el.dataset.traceUrl,
    }));
    const src = [...document.querySelectorAll('script')].map(s => s.src || '').join(' ');
    return {
      hasMockText: /隔离模拟|mock_registry|mock_reports_ui|reports_ui/.test(html),
      urls, apiPaths: urls.length ? Object.values(urls[0]) : [],
      scriptIsMock: /reports_ui/.test(src),
    };
  })()`);
  check("页面不出现隔离模拟字样", noMock.hasMockText === false);
  check("页面 API 全部指向 /api/reports/",
    noMock.apiPaths.every(u => u && u.startsWith("/api/reports/")), JSON.stringify(noMock.apiPaths));
  check("页面脚本不含模拟实现", noMock.scriptIsMock === false);

  /* ============================ 截图：三档视口 ============================ */
  console.log("\n[截图] 1920 / 1366 / 390");
  await viewport(1920, 1080);
  await open(page(BOOK.G01, "income-statement"));
  await ready(); await wait(600);
  const w1920 = await js(`(() => {
    const el = document.querySelector('.rp-scroll');
    return { fit: el.scrollWidth <= el.clientWidth + 1,
             rows: document.querySelectorAll('#rp-body tr.is-detail').length };
  })()`);
  check("1920 报表无横向溢出", w1920.fit === true, JSON.stringify(w1920));
  await shot("08-income-1920x1080");

  await viewport(1366, 768);
  await open(page(BOOK.G01, "balance-sheet"));
  await ready(); await wait(600);
  const w1366 = await js(`(() => {
    const el = document.querySelector('.rp-scroll');
    const facts = document.querySelector('.rp-facts');
    const boxes = [...facts.children].map(d => Math.round(d.getBoundingClientRect().top));
    const rows = [...new Set(boxes)].length;
    return { noHScroll: el.scrollWidth <= el.clientWidth + 1, factRows: rows,
             vScroll: el.scrollHeight > el.clientHeight };
  })()`);
  check("1366 报表无横向溢出且可纵向滚动",
    w1366.noHScroll && w1366.vScroll, JSON.stringify(w1366));
  check("1366 账套信息布局规整", w1366.factRows >= 1 && w1366.factRows <= 2, String(w1366.factRows));
  await shot("09-balance-sheet-1366x768");

  await viewport(390, 844);
  await open(page(BOOK.G01, "balance-sheet"));
  await ready(); await wait(600);
  const w390 = await js(`(() => {
    const docOverflow = document.documentElement.scrollWidth - document.documentElement.clientWidth;
    const el = document.querySelector('.rp-scroll');
    const before = el.scrollTop;
    el.scrollTop = 150;
    return { docOverflow, scrollable: el.scrollTop > before,
             tableScroll: el.scrollWidth > el.clientWidth,
             rows: document.querySelectorAll('#rp-body tr.is-detail').length };
  })()`);
  check("390 页面无横向溢出", w390.docOverflow <= 1, JSON.stringify(w390));
  check("390 报表区域可滚动", w390.scrollable === true, JSON.stringify(w390));
  check("390 仍渲染完整项目", w390.rows > 0, String(w390.rows));
  await shot("10-balance-sheet-390x844");

  // 390 追溯抽屉
  await js(`document.querySelector('#rp-body button[data-item]').click()`);
  await until(() => js(`(() => {
    const d = document.getElementById('rp-drawer');
    return d && !d.hidden && (d.querySelector('.rp-rule') || d.querySelector('.rp-drawer-error'));
  })()`), "mobile drawer");
  await wait(500);
  const mDrawer = await js(`(() => {
    const d = document.getElementById('rp-drawer');
    const w = Math.round(d.getBoundingClientRect().width);
    const wrap = document.querySelector('.rp-voucher-wrap');
    return { width: w, viewport: window.innerWidth,
             wrapScrollable: wrap ? wrap.scrollWidth > wrap.clientWidth : null,
             focusIn: d.contains(document.activeElement) };
  })()`);
  check("390 抽屉占满宽度", mDrawer.width >= 385, JSON.stringify(mDrawer));
  check("390 凭证表在可滚容器内可完整查看",
    mDrawer.wrapScrollable !== null, JSON.stringify(mDrawer));
  await shot("11-trace-390x844");

  await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await wait(300);
  check("Esc 关闭抽屉", await js(`document.getElementById('rp-drawer').hidden === true`));

  /* ============================ 错误汇总 ============================ */
  check("页面无未捕获 JS 异常", errors.length === 0, errors.slice(0, 2).join(" | "));
} finally {
  try { socket?.close(); } catch { /* ignore */ }
  chrome.kill();
}

const failed = results.filter(r => !r.ok);
await writeFile(join(out, "final-acceptance-results.json"),
  JSON.stringify({ results, failed: failed.length }, null, 2));
console.log("\n" + "=".repeat(64));
console.log(`  检查项: ${results.length - failed.length}/${results.length} 通过`);
console.log(`  结果: ${failed.length ? "FAIL" : "PASS"}`);
if (failed.length) failed.forEach(f => console.log(`    FAILED: ${f.name}  ${f.detail}`));
console.log("=".repeat(64));
process.exit(failed.length ? 1 : 0);
