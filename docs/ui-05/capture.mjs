// UI-05 A01 凭证录入工作台：真实 Chrome（headless + CDP）证据采集与断言。
//
//   A01_PHASE=before  node docs/ui-05/capture.mjs   改造前基线与回归基线
//   A01_PHASE=after   node docs/ui-05/capture.mjs   改造后回归、A01 全流程与断言
//
// 运行前需启动 UI 线服务（Dev.ps1 -Lane UI，http://127.0.0.1:8002），并设置
// A01_PASSWORD 为 demo 账号密码。脚本只使用合成账号与隔离库，不写正式数据。

import { spawn } from "node:child_process";
import { mkdtemp, mkdir, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as wait } from "node:timers/promises";

const phase = process.env.A01_PHASE === "before" ? "before" : "after";
const origin = "http://127.0.0.1:8002";
const devtools = "http://127.0.0.1:9377";
const out = "E:/software/kuaiji/v030-ui/docs/ui-05";
const password = process.env.A01_PASSWORD;
const ACCOUNTS = { student: "demo_student01", second: "demo_student02", third: "demo_student03", teacher: "demo_teacher" };
if (!password) throw new Error("A01_PASSWORD is required");

const shotsDir = join(out, "shots");
await mkdir(shotsDir, { recursive: true });
const profile = await mkdtemp(join(tmpdir(), "a01-chrome-"));
const chrome = spawn("C:/Program Files/Google/Chrome/Application/chrome.exe", [
  "--headless=new", "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
  "--hide-scrollbars", "--force-color-profile=srgb", "--disable-gpu",
  "--remote-debugging-port=9377", "--user-data-dir=" + profile, "about:blank",
], { stdio: "ignore", windowsHide: true });

const report = { phase, checks: [], shots: [], http: [], errors: [] };
const note = (name, ok, detail) => {
  report.checks.push({ name, ok, detail });
  if (!ok) console.log(`[FAIL] ${name} :: ${JSON.stringify(detail).slice(0, 400)}`);
};

async function until(fn, label, ms = 30000) {
  const deadline = Date.now() + ms;
  let last;
  while (Date.now() < deadline) {
    try { const value = await fn(); if (value) return value; } catch (error) { last = error; }
    await wait(80);
  }
  throw new Error("timeout: " + label + " " + (last?.message || ""));
}

let socket, seq = 0;
const pending = new Map();
const pageErrors = [];
const guard = (promise, label, ms = 15000) => Promise.race([
  promise,
  wait(ms).then(() => { throw new Error("cdp timeout: " + label); }),
]);
const cdp = (method, params = {}) => guard(new Promise((resolve, reject) => {
  pending.set(++seq, { resolve, reject });
  socket.send(JSON.stringify({ id: seq, method, params }));
}), method);

function attach(ws) {
  const local = { seq: 0, pending: new Map() };
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    local.pending.set(++local.seq, { resolve, reject });
    ws.send(JSON.stringify({ id: local.seq, method, params }));
  });
  ws.addEventListener("message", ({ data }) => {
    const message = JSON.parse(data);
    if (!message.id) {
      if (message.method === "Page.javascriptDialogOpening") {
        send("Page.handleJavaScriptDialog", { accept: true }).catch(() => {});
      }
      return;
    }
    const entry = local.pending.get(message.id);
    local.pending.delete(message.id);
    if (message.error) entry.reject(new Error(JSON.stringify(message.error)));
    else entry.resolve(message.result);
  });
  return send;
}

const evaluate = async (expression) => {
  const result = await cdp("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, userGesture: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.text + " " + (result.exceptionDetails.exception?.description || ""));
  return result.result.value;
};

const goto = async (path) => {
  pageErrors.length = 0;
  await cdp("Page.navigate", { url: origin + path });
  await until(async () => evaluate("document.readyState === 'complete'"), "navigate " + path);
  await wait(200);
};

const viewport = (width, height) => cdp("Emulation.setDeviceMetricsOverride", {
  width, height, deviceScaleFactor: 1, mobile: width < 500,
});

const shot = async (name) => {
  const metrics = await cdp("Page.getLayoutMetrics");
  const size = metrics.cssContentSize;
  const { data } = await cdp("Page.captureScreenshot", {
    format: "png", captureBeyondViewport: true,
    clip: { x: 0, y: 0, width: Math.ceil(size.width), height: Math.ceil(size.height), scale: 1 },
  });
  await writeFile(join(shotsDir, name + ".png"), Buffer.from(data, "base64"));
  report.shots.push(name);
};

const login = async (role) => {
  const username = ACCOUNTS[role] || role;
  await cdp("Network.clearBrowserCookies");
  await cdp("Page.navigate", { url: origin + "/login/" });
  await until(async () => evaluate(
    "document.readyState === 'complete' && !!document.querySelector('form input[name=password]')"), "login form");
  await evaluate(`(() => {
    const form = document.querySelector("form");
    form.querySelector('input[name="username"]').value = ${JSON.stringify(username)};
    form.querySelector('input[name="password"]').value = ${JSON.stringify(password)};
    form.submit();
    return true;
  })()`);
  try {
    await until(async () => (await evaluate("location.pathname")) !== "/login/", "login " + username, 20000);
  } catch (error) {
    const body = await evaluate("document.body.innerText.slice(0, 300)").catch(() => "unreadable");
    throw new Error("login failed for " + username + " at " + (await evaluate("location.href").catch(() => "?")) + " :: " + body);
  }
  await wait(250);
};

// 页面几何：页面级横向溢出、表格是否在可滚动容器内、固定元素的遮挡。
const LAYOUT = `(() => {
  const doc = document.documentElement;
  const tables = [...document.querySelectorAll("table")].map(table => {
    const scrollable = (() => {
      for (let node = table.parentElement; node && node !== document.body; node = node.parentElement) {
        if (/(auto|scroll)/.test(getComputedStyle(node).overflowX)) return true;
      }
      return false;
    })();
    return { fits: table.scrollWidth <= table.clientWidth + 1, scrollable };
  });
  const wide = [...document.querySelectorAll("body *")].filter(node => {
    const box = node.getBoundingClientRect();
    return box.width > 0 && box.right > doc.clientWidth + 1;
  }).map(node => node.className || node.tagName);
  return {
    title: document.title,
    h1: (document.querySelector("h1")?.textContent || "").trim(),
    h1count: document.querySelectorAll("h1").length,
    overflow: doc.scrollWidth - doc.clientWidth,
    scrollWidth: doc.scrollWidth,
    clientWidth: doc.clientWidth,
    tables,
    brokenTables: tables.filter(row => !row.fits && !row.scrollable).length,
    wide: wide.slice(0, 5),
    navCurrent: [...document.querySelectorAll('[aria-current="page"]')].map(n => n.textContent.trim()),
  };
})()`;

const REGRESSION = [
  ["regress-student-dashboard", "/"],
  ["regress-practice-home", "/practice/"],
  ["regress-practice-catalog", "/practice/cases/"],
  ["regress-practice-history", "/practice/history/"],
  ["regress-practice-mistakes", "/practice/mistakes/"],
];

const A01_PAGES = [
  ["a01-practice", "/practice/1/edit/"],
  ["a01-class-task", "/tasks/1/vouchers/"],
];

const prefix = phase === "before" ? "before-" : "after-";

async function regression() {
  await login("student");
  for (const [label, path] of REGRESSION) {
    for (const [width, height] of [[1920, 1080], [390, 844]]) {
      if (width === 390 && !["regress-practice-home", "regress-practice-catalog"].includes(label)) continue;
      await viewport(width, height);
      await goto(path);
      const data = await evaluate(LAYOUT);
      note(`${label} @${width} has no page-level horizontal overflow`, data.overflow <= 1, data);
      note(`${label} @${width} raises no script error`, pageErrors.length === 0, pageErrors.slice(0, 3));
      await shot(`${prefix}${label}-${width}x${height}`);
    }
  }
}

async function a01Layout() {
  await login("student");
  for (const [label, path] of A01_PAGES) {
    for (const [width, height] of [[1920, 1080], [1366, 768], [390, 844]]) {
      await viewport(width, height);
      await goto(path);
      const data = await evaluate(LAYOUT);
      note(`${label} @${width} has no page-level horizontal overflow`, data.overflow <= 1, data);
      note(`${label} @${width} has a single non-empty h1`, data.h1count === 1 && data.h1.length > 0, data);
      note(`${label} @${width} raises no script error`, pageErrors.length === 0, pageErrors.slice(0, 3));
      await shot(`${prefix}${label}-${width}x${height}`);
    }
  }
}

// 改造前的错误态基线：直接提交空表单，服务端返回字段错误。
async function a01Errors() {
  await login("student");
  await viewport(1920, 1080);
  await goto("/practice/1/edit/");
  await evaluate(`(() => {
    const form = document.getElementById("practice-draft");
    const button = document.createElement("button");
    button.type = "submit"; button.name = "action"; button.value = "submit";
    form.append(button);
    button.click();
    return true;
  })()`);
  await until(async () => evaluate("document.readyState === 'complete' && document.querySelectorAll('.errorlist').length > 0"), "error state", 20000);
  await wait(300);
  const data = await evaluate(`(() => ({
    lists: document.querySelectorAll(".errorlist").length,
    items: [...document.querySelectorAll(".errorlist li")].map(li => li.textContent.trim()),
    marked: document.querySelectorAll('[aria-invalid="true"]').length,
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }))()`);
  note(`${prefix}error state lists the field errors`, data.lists >= 3, data);
  await shot(`${prefix}a01-practice-errors-1920x1080`);
  report.http.push({ step: "errors", ...data });
}

async function a01Flow() {
  await login("student");
  await viewport(1920, 1080);
  await goto("/practice/1/edit/");

  const shell = await evaluate(`(() => {
    const form = document.getElementById("practice-draft");
    const entries = [...document.querySelectorAll(".a01-entry")];
    const field = name => document.querySelector('[name="' + name + '"]');
    const box = node => { const r = node.getBoundingClientRect(); return { w: Math.round(r.width), h: Math.round(r.height) }; };
    return {
      entries: entries.length,
      anchors: entries.map(entry => entry.id),
      memo: box(field("A01-01-memo")),
      account: box(field("A01-01-debit_account")),
      amount: box(field("A01-01-debit_amount")),
      amountAlign: getComputedStyle(field("A01-01-debit_amount")).textAlign,
      amountFont: getComputedStyle(field("A01-01-debit_amount")).fontFamily,
      radius: getComputedStyle(field("A01-01-memo")).borderRadius,
      toolbar: box(document.querySelector(".a01-toolbar")),
      railWidth: box(document.querySelector(".wb-rail")).w,
      statusText: document.getElementById("draft-status").textContent.trim(),
      submitButtons: [...form.querySelectorAll('button[name="action"]')].map(b => b.value),
      revision: form.elements.revision.value,
      csrf: !!form.querySelector('input[name="csrfmiddlewaretoken"]'),
      accountOptions: [...field("A01-01-debit_account").options].map(o => o.value + ":" + o.textContent.trim()),
    };
  })()`);
  note("the voucher page renders three entry cards", shell.entries === 3, shell);
  note("every entry card is addressable from the rail", shell.anchors.every(id => id && id.startsWith("voucher-A01-")), shell.anchors);
  note("the toolbar stays on the 48px grid", shell.toolbar.h >= 48 && shell.toolbar.h <= 64, shell.toolbar);
  note("the dark rail keeps its 224px width", shell.railWidth === 224, shell.railWidth);
  note("inputs use the 4px radius and the compact height", shell.radius === "4px" && shell.memo.h <= 36 && shell.account.h <= 36, shell);
  note("amounts are right aligned monospaced figures",
    shell.amountAlign === "right" && /Source Code Pro|Consolas|monospace/.test(shell.amountFont), shell);
  note("the form keeps its csrf token, revision field and both submit actions",
    shell.csrf && shell.revision !== undefined && shell.submitButtons.join() === "save,submit", shell);
  note("account choices keep the five-case chart of accounts", shell.accountOptions.length === 6, shell.accountOptions);
  const payload = await evaluate(`(() => {
    const form = document.getElementById("practice-draft");
    const keys = [...new FormData(form).keys()].sort();
    return { keys, count: keys.length };
  })()`);
  const expected = ["csrfmiddlewaretoken", "revision"];
  for (const code of ["A01-01", "A01-02", "A01-03"]) {
    for (const field of ["memo", "debit_account", "debit_amount", "credit_account", "credit_amount"]) {
      expected.push(`${code}-${field}`);
    }
  }
  note("the practice form still posts the same 17 field names as before",
    payload.count === expected.length && expected.every(name => payload.keys.includes(name)), payload);
  report.http.push({ step: "shell", ...shell });

  // 1. 金额校验：只填借方、金额不平，提交应被服务端拦下。
  await evaluate(`(() => {
    const set = (name, value) => {
      const field = document.querySelector('[name="' + name + '"]');
      field.value = value;
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.dispatchEvent(new Event("change", { bubbles: true }));
    };
    set("A01-01-memo", "行政部门购买办公用品");
    set("A01-01-debit_account", "6602");
    set("A01-01-debit_amount", "600.00");
    set("A01-01-credit_account", "1002");
    set("A01-01-credit_amount", "500.00");
    return true;
  })()`);
  await wait(200);
  const unbalanced = await evaluate(`(() => ({
    state: document.querySelector('#voucher-A01-01 [data-a01-balance]')?.dataset.state,
    text: document.querySelector('#voucher-A01-01 [data-a01-balance]')?.textContent.trim(),
    total: document.querySelector('[data-a01-total="diff"]')?.textContent.trim(),
  }))()`);
  note("the live balance hint reports the difference", unbalanced.state === "unbalanced" && /100\.00/.test(unbalanced.text || ""), unbalanced);

  await evaluate(`(() => {
    const form = document.getElementById("practice-draft");
    const button = document.createElement("button");
    button.type = "submit"; button.name = "action"; button.value = "submit";
    form.append(button);
    button.click();
    return true;
  })()`);
  await until(async () => evaluate("document.readyState === 'complete' && document.querySelectorAll('.errorlist').length > 0"), "unbalanced submit", 20000);
  await wait(300);
  const blocked = await evaluate(`(() => ({
    items: [...document.querySelectorAll(".errorlist li")].map(li => li.textContent.trim()),
    marked: document.querySelectorAll('[aria-invalid="true"]').length,
    entries: document.querySelectorAll(".a01-entry").length,
  }))()`);
  note("an unbalanced voucher is rejected with a server-side message",
    blocked.items.some(text => text.includes("借贷金额不平")), blocked);
  note("rejected fields are marked for assistive technology", blocked.marked > 0, blocked);
  note("the rejection keeps the three entry cards on screen", blocked.entries === 3, blocked);
  await shot(`${prefix}a01-practice-unbalanced-1920x1080`);

  // 2. 正确填写三笔业务，检查借贷平衡提示与自动保存。
  await goto("/practice/1/edit/");
  const filled = await evaluate(`(() => {
    const set = (name, value) => {
      const field = document.querySelector('[name="' + name + '"]');
      field.value = value;
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.dispatchEvent(new Event("change", { bubbles: true }));
    };
    set("A01-01-memo", "行政部门购买办公用品");
    set("A01-01-debit_account", "6602");
    set("A01-01-debit_amount", "600.00");
    set("A01-01-credit_account", "1002");
    set("A01-01-credit_amount", "600.00");
    set("A01-02-memo", "完成主营业务服务并收款");
    set("A01-02-debit_account", "1002");
    set("A01-02-debit_amount", "2000.00");
    set("A01-02-credit_account", "6001");
    set("A01-02-credit_amount", "2000.00");
    set("A01-03-memo", "从银行提取备用现金");
    set("A01-03-debit_account", "1001");
    set("A01-03-debit_amount", "500.00");
    set("A01-03-credit_account", "1002");
    set("A01-03-credit_amount", "500.00");
    return {
      states: [...document.querySelectorAll("[data-a01-balance]")].map(node => node.dataset.state),
      debit: document.querySelector('[data-a01-total="debit"]').textContent.trim(),
      credit: document.querySelector('[data-a01-total="credit"]').textContent.trim(),
      diff: document.querySelector('[data-a01-total="diff"]').textContent.trim(),
      status: document.getElementById("draft-status").dataset.state,
    };
  })()`);
  note("all three entries report a balanced voucher", filled.states.every(state => state === "balanced"), filled);
  note("the page totals add up to 3,100.00 on both sides",
    filled.debit === "3100.00" && filled.credit === "3100.00" && filled.diff === "0.00", filled);
  note("typing switches the draft state to unsaved", filled.status === "dirty", filled);
  await shot(`${prefix}a01-practice-filled-1920x1080`);

  await until(async () => (await evaluate(`document.getElementById("draft-status").dataset.state`)) === "saved", "autosave", 15000);
  const saved = await evaluate(`(() => ({
    state: document.getElementById("draft-status").dataset.state,
    text: document.getElementById("draft-status").textContent.trim(),
    revision: document.getElementById("practice-draft").elements.revision.value,
  }))()`);
  note("the autosave reaches the saved state with a new revision",
    saved.state === "saved" && saved.text === "已保存" && Number(saved.revision) >= 1, saved);
  await shot(`${prefix}a01-practice-saved-1920x1080`);

  // 3. 刷新后从服务器恢复。
  await goto("/practice/1/edit/");
  const reloaded = await evaluate(`(() => {
    const value = name => document.querySelector('[name="' + name + '"]').value;
    return {
      memo: value("A01-01-memo"),
      amount: value("A01-02-debit_amount"),
      revision: document.getElementById("practice-draft").elements.revision.value,
      state: document.getElementById("draft-status").dataset.state,
      balances: [...document.querySelectorAll("[data-a01-balance]")].map(node => node.dataset.state),
      total: document.querySelector('[data-a01-total="debit"]').textContent.trim(),
    };
  })()`);
  note("a reload restores every saved value from the server",
    reloaded.memo === "行政部门购买办公用品" && reloaded.amount === "2000.00", reloaded);
  note("the restored page recomputes the balance hints",
    reloaded.balances.every(state => state === "balanced") && reloaded.total === "3100.00", reloaded);
  await shot(`${prefix}a01-practice-reload-1920x1080`);
  report.http.push({ step: "autosave", filled, saved, reloaded });

  // 4. 保存失败与重试：拦截自动保存请求，确认失败态、保留输入与重试路径。
  await cdp("Network.setBlockedURLs", { urls: ["*autosave*"] });
  await evaluate(`(() => {
    const memo = document.querySelector('[name="A01-03-memo"]');
    memo.value = "保存失败演练";
    memo.dispatchEvent(new Event("input", { bubbles: true }));
    return true;
  })()`);
  await until(async () => (await evaluate(`document.getElementById("draft-status").dataset.state`)) === "failed",
    "failed save", 25000);
  const failed = await evaluate(`(() => ({
    state: document.getElementById("draft-status").dataset.state,
    text: document.getElementById("draft-status").textContent.trim(),
    retryHidden: document.getElementById("draft-retry").hidden,
    memo: document.querySelector('[name="A01-03-memo"]').value,
  }))()`);
  note("a blocked save is reported as a failure, not as success",
    failed.state === "failed" && failed.text.includes("保存失败"), failed);
  note("the failed save keeps the typed value and offers a retry", failed.memo === "保存失败演练" && failed.retryHidden === false, failed);
  await shot(`${prefix}a01-practice-save-failed-1920x1080`);
  await cdp("Network.setBlockedURLs", { urls: [] });
  await evaluate(`(() => { document.getElementById("draft-retry").click(); return true; })()`);
  await until(async () => (await evaluate(`document.getElementById("draft-status").dataset.state`)) === "saved",
    "retry save", 25000);
  const retried = await evaluate(`(() => ({
    state: document.getElementById("draft-status").dataset.state,
    text: document.getElementById("draft-status").textContent.trim(),
    revision: document.getElementById("practice-draft").elements.revision.value,
  }))()`);
  note("retrying after the block clears the failure and saves", retried.state === "saved" && retried.text === "已保存", retried);
  report.http.push({ step: "failed-save", failed, retried });

  // 5. 提交评分。
  await evaluate(`(() => {
    const form = document.getElementById("practice-draft");
    const button = document.createElement("button");
    button.type = "submit"; button.name = "action"; button.value = "submit";
    form.append(button);
    button.click();
    return true;
  })()`);
  await until(async () => evaluate("location.pathname.endsWith('/result/')"), "submit to result", 25000);
  await wait(400);
  const result = await evaluate(`(() => ({
    path: location.pathname,
    score: document.querySelector(".a01-result-score, .wb-count, .sp-summary strong")?.textContent.trim(),
    details: document.querySelectorAll(".spg-table tbody tr").length,
    reports: document.querySelectorAll(".sp-report section").length,
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }))()`);
  note("a valid submission lands on the result page", /\/result\/$/.test(result.path), result);
  note("the result page keeps its grading detail and report blocks", result.details > 0 && result.reports >= 5, result);
  await shot(`${prefix}a01-result-1920x1080`);
  report.http.push({ step: "submit", ...result });
}

async function twoTabs() {
  await login("second");
  await viewport(1920, 1080);
  await goto("/practice/2/edit/");
  const second = await cdp("Target.createTarget", { url: origin + "/practice/2/edit/" });
  const target = await until(async () => {
    const list = await (await fetch(devtools + "/json/list")).json();
    return list.find(row => row.id === second.targetId && row.webSocketDebuggerUrl);
  }, "second tab");
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener("open", resolve, { once: true });
    ws.addEventListener("error", reject, { once: true });
  });
  const tabSend = attach(ws);
  const tabEval = async (expression) => {
    const result = await tabSend("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.text);
    return result.result.value;
  };
  await tabSend("Runtime.enable");
  await tabSend("Emulation.setDeviceMetricsOverride", { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });
  await until(async () => tabEval("document.readyState === 'complete' && !!document.getElementById('draft-status')"), "tab B ready");
  await wait(300);

  const aStamp = "标签甲 " + Date.now();
  await evaluate(`(() => {
    const memo = document.querySelector('[name="A01-02-memo"]');
    memo.value = ${JSON.stringify(aStamp)};
    memo.dispatchEvent(new Event("input", { bubbles: true }));
  })()`);
  await until(async () => (await evaluate(`document.getElementById("draft-status").dataset.state`)) === "saved", "tab A save", 15000);
  const aRevision = await evaluate(`document.getElementById("practice-draft").elements.revision.value`);

  const bStamp = "标签乙 " + Date.now();
  await tabEval(`(() => {
    const memo = document.querySelector('[name="A01-03-memo"]');
    memo.value = ${JSON.stringify(bStamp)};
    memo.dispatchEvent(new Event("input", { bubbles: true }));
  })()`);
  await tabSend("Page.bringToFront");
  const conflicted = await until(async () => {
    const text = await tabEval(`document.getElementById("draft-status").textContent.trim()`);
    return text.includes("另一份草稿已保存到服务器") ? text : null;
  }, "tab B conflict", 20000);
  const bState = await tabEval(`(() => {
    const form = document.getElementById("practice-draft");
    return { memo: document.querySelector('[name="A01-03-memo"]').value,
             state: document.getElementById("draft-status").dataset.state,
             text: document.getElementById("draft-status").textContent.trim(),
             compareHidden: document.getElementById("draft-compare").hidden,
             reviewHidden: document.getElementById("draft-review").hidden,
             revision: form.elements.revision.value };
  })()`);
  note("the second tab keeps its own input after the conflict", bState.memo === bStamp, bState);
  note("the conflict is announced in the status line and marked in data-state",
    conflicted.includes("本标签页的修改仍保留") && bState.state === "conflict", bState);
  note("the conflict offers the server-draft review button", bState.reviewHidden === false, bState);
  note("the second tab still holds the stale revision", Number(bState.revision) < Number(aRevision), { aRevision, bState });
  const shotB = await tabSend("Page.getLayoutMetrics");
  const sizeB = shotB.cssContentSize;
  const pngB = await tabSend("Page.captureScreenshot", {
    format: "png", captureBeyondViewport: true,
    clip: { x: 0, y: 0, width: Math.ceil(sizeB.width), height: Math.ceil(sizeB.height), scale: 1 },
  });
  await writeFile(join(shotsDir, `${prefix}a01-conflict-second-tab-1920x1080.png`), Buffer.from(pngB.data, "base64"));
  report.shots.push(`${prefix}a01-conflict-second-tab-1920x1080`);

  await tabEval(`(() => { document.getElementById("draft-review").click(); return true; })()`);
  await until(async () => {
    try { return (await tabEval(`document.getElementById("draft-status").dataset.state`)) === "recovery"; } catch { return false; }
  }, "recovery state", 20000);
  await wait(400);
  const recovery = await tabEval(`(() => {
    const form = document.getElementById("practice-draft");
    return {
      state: document.getElementById("draft-status").dataset.state,
      text: document.getElementById("draft-status").textContent.trim(),
      compareHidden: document.getElementById("draft-compare").hidden,
      differences: [...document.querySelectorAll("#draft-differences li")].map(li => li.textContent.trim()),
      restoreHidden: document.getElementById("draft-restore").hidden,
      useServerHidden: document.getElementById("draft-use-server").hidden,
      locked: [...form.querySelectorAll("input:not([type=hidden]), select")].filter(el => el.name).every(el => el.disabled),
    };
  })()`);
  note("the recovery view offers both choices plus the difference list",
    recovery.restoreHidden === false && recovery.useServerHidden === false
    && recovery.compareHidden === false && recovery.differences.length > 0, recovery);
  note("the recovery view locks the form against accidental edits", recovery.locked === true, recovery);
  note("the difference list names each business by its voucher code",
    recovery.differences.every(text => /^A01-0\d /.test(text)), recovery.differences);
  await tabEval(`(() => { document.querySelector("#draft-compare summary").click(); return true; })()`);
  await wait(300);
  const pngR = await tabSend("Page.captureScreenshot", {
    format: "png", captureBeyondViewport: true,
    clip: { x: 0, y: 0, width: Math.ceil(sizeB.width), height: Math.ceil(sizeB.height), scale: 1 },
  });
  await writeFile(join(shotsDir, `${prefix}a01-conflict-recovery-1920x1080.png`), Buffer.from(pngR.data, "base64"));
  report.shots.push(`${prefix}a01-conflict-recovery-1920x1080`);

  await tabEval(`(() => { window.confirm = () => true; document.getElementById("draft-use-server").click(); return true; })()`);
  await wait(700);
  const restored = await tabEval(`(() => {
    const form = document.getElementById("practice-draft");
    return { memo: document.querySelector('[name="A01-03-memo"]').value,
             state: document.getElementById("draft-status").dataset.state,
             locked: [...form.querySelectorAll("input:not([type=hidden]), select")].filter(el => el.name).every(el => el.disabled) };
  })()`);
  note("keeping the server draft replaces the local value and unlocks the form",
    restored.memo === "" && restored.state === "saved" && restored.locked === false, restored);
  const pngS = await tabSend("Page.captureScreenshot", {
    format: "png", captureBeyondViewport: true,
    clip: { x: 0, y: 0, width: Math.ceil(sizeB.width), height: Math.ceil(sizeB.height), scale: 1 },
  });
  await writeFile(join(shotsDir, `${prefix}a01-conflict-restored-1920x1080.png`), Buffer.from(pngS.data, "base64"));
  report.shots.push(`${prefix}a01-conflict-restored-1920x1080`);
  report.http.push({ step: "two-tabs", aRevision, bState, recovery, restored });
  await tabSend("Target.closeTarget", { targetId: second.targetId });
}

// 错题链路：故意把第三笔金额写错，提交后应进入错题记录并跳到错题详情。
async function mistakeChain() {
  await login("second");
  await viewport(1920, 1080);
  await goto("/practice/2/edit/");
  await evaluate(`(() => {
    const set = (name, value) => {
      const field = document.querySelector('[name="' + name + '"]');
      field.value = value;
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.dispatchEvent(new Event("change", { bubbles: true }));
    };
    set("A01-01-memo", "行政部门购买办公用品");
    set("A01-01-debit_account", "6602");
    set("A01-01-debit_amount", "600.00");
    set("A01-01-credit_account", "1002");
    set("A01-01-credit_amount", "600.00");
    set("A01-02-memo", "完成主营业务服务并收款");
    set("A01-02-debit_account", "1002");
    set("A01-02-debit_amount", "2000.00");
    set("A01-02-credit_account", "6001");
    set("A01-02-credit_amount", "2000.00");
    set("A01-03-memo", "从银行提取备用现金");
    set("A01-03-debit_account", "1001");
    set("A01-03-debit_amount", "400.00");
    set("A01-03-credit_account", "1002");
    set("A01-03-credit_amount", "400.00");
    return true;
  })()`);
  await until(async () => (await evaluate(`document.getElementById("draft-status").dataset.state`)) === "saved", "mistake draft save", 15000);
  await evaluate(`(() => {
    const form = document.getElementById("practice-draft");
    const button = document.createElement("button");
    button.type = "submit"; button.name = "action"; button.value = "submit";
    form.append(button);
    button.click();
    return true;
  })()`);
  await until(async () => evaluate("location.pathname.endsWith('/result/')"), "mistake submit", 25000);
  await wait(400);
  const result = await evaluate(`(() => ({
    path: location.pathname,
    mistakesLink: !!document.querySelector('a[href="/practice/mistakes/"]'),
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }))()`);
  note("the partial submission offers the mistake-record entry", result.mistakesLink, result);
  await shot(`${prefix}a01-result-partial-1920x1080`);

  await goto("/practice/mistakes/");
  const mistakes = await evaluate(`(() => ({
    rows: document.querySelectorAll("tbody tr").length,
    first: document.querySelector("tbody tr")?.textContent.replace(/\\s+/g, " ").trim().slice(0, 80),
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }))()`);
  note("the wrong voucher shows up in the mistake list", mistakes.rows >= 1, mistakes);
  await shot(`${prefix}a01-mistakes-1920x1080`);

  const href = await evaluate(`document.querySelector("tbody tr a")?.getAttribute("href") || ""`);
  await goto(href);
  const detail = await evaluate(`(() => ({
    path: location.pathname,
    rows: document.querySelectorAll(".spg-table tbody tr").length,
    reasons: document.querySelectorAll(".spg-reason").length,
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }))()`);
  note("the mistake detail keeps its deducted rows and reasons", detail.rows >= 1 && detail.reasons >= 1, detail);
  await shot(`${prefix}a01-mistake-detail-1920x1080`);
  report.http.push({ step: "mistakes", result, mistakes, detail });
}

// 开始练习：无草稿的学生从案例目录 POST 开始，落到新的 A01 工作台。
async function startPractice() {
  await login("third");
  await viewport(1920, 1080);
  await goto("/practice/cases/");
  const started = await evaluate(`(() => {
    const form = document.querySelector('form[action*="/start/"]');
    if (!form) return { found: false };
    form.submit();
    return { found: true, action: form.getAttribute("action") };
  })()`);
  await until(async () => evaluate("location.pathname.includes('/edit/')"), "start practice", 20000);
  await wait(300);
  const page = await evaluate(`(() => ({
    path: location.pathname,
    entries: document.querySelectorAll(".a01-entry").length,
    empty: [...document.querySelectorAll(".a01-entry input, .a01-entry select")].every(el => !el.value),
    status: document.getElementById("draft-status").dataset.state,
    total: document.querySelector('[data-a01-total="debit"]').textContent.trim(),
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }))()`);
  note("a fresh attempt opens an empty voucher workspace",
    page.entries === 3 && page.empty === true && page.total === "0.00", page);
  note("a fresh attempt starts with nothing pending to save", page.status === "saved", page);
  await shot(`${prefix}a01-started-1920x1080`);
  report.http.push({ step: "start", started, ...page });
}

// 班级任务入口：填一笔并「保存草稿」，确认表单载荷与跳转行为未变。
async function classTaskSave() {
  await login("student");
  await viewport(1920, 1080);
  await goto("/tasks/1/vouchers/");
  const shell = await evaluate(`(() => ({
    entries: document.querySelectorAll(".a01-entry").length,
    buttons: [...document.querySelectorAll('button[name="action"]')].map(b => b.value),
    revision: !!document.querySelector('input[name="revision"]'),
    draftVersion: !!document.querySelector('input[name="draft_version"]'),
    csrf: !!document.querySelector('input[name="csrfmiddlewaretoken"]'),
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }))()`);
  note("the class-task voucher page keeps its revision and draft_version fields",
    shell.entries === 3 && shell.revision && shell.draftVersion && shell.csrf, shell);
  note("the class-task voucher page keeps both submit actions",
    shell.buttons.includes("save") && shell.buttons.includes("submit"), shell.buttons);

  await evaluate(`(() => {
    const set = (name, value) => {
      const field = document.querySelector('[name="' + name + '"]');
      field.value = value;
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.dispatchEvent(new Event("change", { bubbles: true }));
    };
    set("A01-01-memo", "行政部门购买办公用品");
    set("A01-01-debit_account", "6602");
    set("A01-01-debit_amount", "600.00");
    set("A01-01-credit_account", "1002");
    set("A01-01-credit_amount", "600.00");
    return true;
  })()`);
  await wait(200);
  const payload = await evaluate(`(() => {
    const form = document.querySelector("form.a01-form");
    const data = new FormData(form);
    return { pairs: [...data.keys()].sort(), memo: data.get("A01-01-memo"),
             debit: data.get("A01-01-debit_amount"), balance: document.querySelector('#voucher-A01-01 [data-a01-balance]').dataset.state };
  })()`);
  note("the posted payload carries the same voucher field names as before",
    payload.pairs.includes("A01-01-memo") && payload.pairs.includes("A01-01-debit_account")
    && payload.pairs.includes("A01-01-debit_amount") && payload.pairs.includes("A01-01-credit_account")
    && payload.pairs.includes("A01-01-credit_amount") && payload.pairs.includes("revision")
    && payload.pairs.includes("draft_version") && payload.pairs.includes("csrfmiddlewaretoken"), payload);
  await shot(`${prefix}a01-class-task-filled-1920x1080`);

  await evaluate(`(() => {
    const form = document.querySelector("form.a01-form");
    const button = document.createElement("button");
    button.type = "submit"; button.name = "action"; button.value = "save";
    form.append(button);
    button.click();
    return true;
  })()`);
  await until(async () => evaluate("document.readyState === 'complete' && !!document.querySelector('.messages')"), "class task save", 25000);
  await wait(300);
  const after = await evaluate(`(() => ({
    path: location.pathname,
    messages: [...document.querySelectorAll(".messages li")].map(li => li.textContent.trim()),
    memo: document.querySelector('[name="A01-01-memo"]').value,
    draftVersion: document.querySelector('input[name="draft_version"]').value,
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  }))()`);
  note("saving the class-task draft reports success and keeps the typed values",
    after.messages.some(text => text.includes("草稿已保存")) && after.memo === "行政部门购买办公用品", after);
  note("saving the class-task draft advances draft_version", Number(after.draftVersion) >= 1, after);
  await shot(`${prefix}a01-class-task-saved-1920x1080`);
  report.http.push({ step: "class-task", shell, payload, after });
}

// B01 回归：分岗工作台不属于本轮改造，页面必须保持原样可打开。
async function b01Regression() {
  await login("student");
  await viewport(1920, 1080);
  for (const [label, path] of [["b01-task", "/tasks/7/"], ["b01-payment", "/tasks/7/payment/"]]) {
    await goto(path);
    const data = await evaluate(LAYOUT);
    note(`${label} still renders without overflow`, data.overflow <= 1 && data.h1.length > 0, data);
    note(`${label} raises no script error`, pageErrors.length === 0, pageErrors.slice(0, 3));
    await shot(`${prefix}${label}-1920x1080`);
  }
}

try {
  await until(async () => (await fetch(devtools + "/json/version")).json(), "chrome");
  const targets = await (await fetch(devtools + "/json/list")).json();
  socket = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, { once: true });
    socket.addEventListener("error", reject, { once: true });
  });
  socket.addEventListener("message", ({ data }) => {
    const message = JSON.parse(data);
    if (!message.id) {
      if (message.method === "Page.javascriptDialogOpening") {
        // 草稿表单的 beforeunload 守卫会阻塞渲染进程，必须放行。
        cdp("Page.handleJavaScriptDialog", { accept: true }).catch(() => {});
      }
      if (message.method === "Runtime.exceptionThrown") pageErrors.push(message.params.exceptionDetails.text);
      if (message.method === "Runtime.consoleAPICalled" && message.params.type === "error")
        pageErrors.push("console.error: " + JSON.stringify(message.params.args.map(a => a.value ?? a.description)));
      return;
    }
    const entry = pending.get(message.id);
    pending.delete(message.id);
    if (message.error) entry.reject(new Error(JSON.stringify(message.error)));
    else entry.resolve(message.result);
  });
  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await cdp("Network.enable");

  if (phase === "before") {
    console.log("regression baseline");
    await regression();
    console.log("a01 baseline");
    await a01Layout();
    console.log("a01 error baseline");
    await a01Errors();
  } else if (process.env.A01_SKIP_FLOW) {
    console.log("regression");
    await regression();
    console.log("a01 layout");
    await a01Layout();
  } else {
    console.log("regression");
    await regression();
    console.log("a01 layout");
    await a01Layout();
    console.log("a01 error state");
    await a01Errors();
    console.log("a01 flow");
    await a01Flow();
    console.log("two tabs");
    await twoTabs();
    console.log("mistake chain");
    await mistakeChain();
    console.log("start practice");
    await startPractice();
    console.log("class task");
    await classTaskSave();
    console.log("b01");
    await b01Regression();
  }

  await writeFile(join(out, `chrome-report-${phase}.json`), JSON.stringify(report, null, 2), "utf-8");
  const failed = report.checks.filter(row => !row.ok);
  console.log(`phase=${phase} checks=${report.checks.length} failed=${failed.length} shots=${report.shots.length}`);
  if (failed.length) process.exitCode = 1;
} catch (error) {
  report.fatal = String((error && error.stack) || error);
  await writeFile(join(out, `chrome-report-${phase}.json`), JSON.stringify(report, null, 2), "utf-8");
  console.error("FATAL", error);
  process.exitCode = 1;
} finally {
  try { socket?.close(); } catch { /* ignore */ }
  chrome.kill("SIGKILL");
}
