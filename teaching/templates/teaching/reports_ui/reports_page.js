/* K0 动态账套报表页面控制器（3B-3-UI-01）。
 * 约束：不计算任何会计结果；null 渲染为“—”；同一轮查询共享查询代次；
 * 只有账套切换、刷新和 409 重取才递增代次，迟到响应一律丢弃。
 */
(() => {
  "use strict";

  const UI = window.ReportsUI;
  const root = document.querySelector("[data-reports-page]");
  if (!root || !UI) return;

  const kind = root.dataset.reportKind;
  const displayOnly = root.dataset.displayOnly === "1";
  const gate = UI.createGate();
  const byId = id => document.getElementById("rp-" + id);
  const wrap = byId("table-wrap");
  const loading = byId("loading");
  const table = byId("table");
  const tbody = byId("body");
  const blocked = byId("blocked");
  const empty = byId("empty");
  const feedback = byId("feedback");
  const diagnostics = byId("diagnostics");
  const diagCount = byId("diag-count");
  const drawer = byId("drawer");
  const overlay = byId("overlay");
  const drawerBody = byId("drawer-body");
  const closeButton = byId("drawer-close");

  const SECTION_LABELS = {assets: "资产", liabilities: "负债", equity: "所有者权益"};
  const BASIS_LABELS = {
    closing_net: "期末净额",
    period_net: "本期发生净额",
    interest_detail: "利息明细（其中项）",
    formula: "合计引用",
  };

  let retryBudget = 1;
  let round = 0;
  let currentDigest = null;
  let lastFocus = null;
  let traceController = null;

  class RequestError extends Error {
    constructor(status, payload) {
      super((payload && payload.error && payload.error.code) || "request_failed");
      this.status = status;
      this.payload = payload;
      this.code = payload && payload.error ? payload.error.code : null;
      this.publicMessage = payload && payload.error ? payload.error.message : "";
      this.params = payload && payload.error ? payload.error.params : null;
    }
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  const timeFormat = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai", dateStyle: "medium", timeStyle: "medium",
  });

  function shortDigest(digest) {
    return typeof digest === "string" && digest.startsWith("sha256:")
      ? digest.slice(0, 19) : UI.DASH;
  }

  function timeText(value) {
    const date = typeof value === "string" ? new Date(value) : null;
    return date && Number.isFinite(date.getTime()) ? timeFormat.format(date) : UI.DASH;
  }

  async function request(url, signal) {
    const response = await fetch(url, {
      signal, credentials: "same-origin", cache: "no-store", redirect: "error",
      headers: {Accept: "application/json"},
    });
    const type = (response.headers.get("Content-Type") || "").toLowerCase();
    if (!type.startsWith("application/json")) throw new RequestError(response.status, null);
    const payload = await response.json();
    if (!response.ok) throw new RequestError(response.status, payload);
    return payload;
  }

  function showFeedback(text, level) {
    feedback.textContent = text || "";
    feedback.className = "au-feedback" + (level ? " au-" + level : "");
    feedback.hidden = !text;
  }

  function setLoading(on) {
    wrap.setAttribute("aria-busy", on ? "true" : "false");
    loading.hidden = !on;
    if (on) table.hidden = true;
  }

  const PERIOD_UNAVAILABLE = "期间不可用";

  /** 会计期间文案只认接口返回的 book.period，缺失时明确标注不可用。 */
  function periodText(book) {
    const period = (book || {}).period;
    if (!period || !period.start || !period.end) return PERIOD_UNAVAILABLE;
    return period.start + " 至 " + period.end;
  }

  /**
   * 期间在三个位置同时出现：标题行、账套信息、表头说明（caption）。
   * 必须一次全部更新，否则切换账套/刷新后会留下旧期间。
   */
  function renderPeriod(book) {
    const available = !!((book || {}).period || {}).start;
    const text = periodText(book);
    for (const node of [byId("period"), byId("period-inline")]) {
      if (!node) continue;
      node.textContent = text;
      node.classList.toggle("is-unavailable", !available);
    }
    const caption = table ? table.querySelector(".rp-caption") : null;
    if (caption && caption.dataset.title) {
      // 用模板给出的固定标题重算，避免反复剥括号导致文案漂移。
      caption.textContent = caption.dataset.title + "（" + text + "）";
    }
  }

  function renderSummary(stateBody) {
    const state = stateBody.state || {};
    byId("digest").textContent = shortDigest(state.digest);
    byId("digest-foot").textContent = shortDigest(state.digest);
    byId("generated").textContent = timeText(state.generated_at);
    byId("checks-version").textContent = state.checks_version || UI.DASH;
    renderPeriod(stateBody.book || {});
  }

  function renderColumns(columns) {
    const headers = table.querySelectorAll("thead th[data-column]");
    headers.forEach(header => {
      const meta = (columns || []).find(column => column.key === header.dataset.column);
      const reason = header.querySelector(".rp-col-reason");
      const degraded = !meta || meta.available === false;
      header.classList.toggle("is-degraded", degraded);
      if (degraded) {
        const text = meta && meta.reason ? UI.columnReason(meta.reason) : "该列本次不可用";
        header.title = text;
        reason.textContent = text;
        reason.hidden = false;
      } else {
        header.removeAttribute("title");
        reason.textContent = "";
        reason.hidden = true;
      }
    });
  }

  function amountCell(row, column, options) {
    const cell = el("td", "rp-amount");
    const amount = row.amounts ? row.amounts[column.key] : null;
    const text = UI.formatAmount(amount);
    if (options.static) {
      cell.append(el("span", "rp-amount-text", text));
      return cell;
    }
    const button = el("button", "rp-amount-btn" + (UI.isAmount(amount) ? "" : " is-null"), text);
    button.type = "button";
    if (UI.isAmount(amount) && amount.startsWith("-")) button.classList.add("is-negative");
    button.dataset.item = row.id;
    button.dataset.column = column.key;
    button.dataset.label = row.label;
    button.dataset.columnLabel = column.label;
    button.setAttribute("aria-label",
      row.label + " · " + column.label + " " + text + "，查看金额追溯");
    cell.append(button);
    return cell;
  }

  function renderRows(payload, blockedItems) {
    const columns = payload.columns || [];
    tbody.replaceChildren();
    let section = null;
    for (const row of payload.items || []) {
      if (row.section && row.section !== section) {
        section = row.section;
        const sectionRow = el("tr", "rp-section");
        const heading = el("th", "", SECTION_LABELS[section] || section);
        heading.scope = "row";
        heading.colSpan = columns.length + 1;
        sectionRow.append(heading);
        tbody.append(sectionRow);
      }
      const isBlockedItem = blockedItems.has(row.id);
      const tr = el("tr", "is-" + (row.type || "detail") + (isBlockedItem ? " is-blocked" : ""));
      const label = el("th", "", row.label);
      label.scope = "row";
      label.style.paddingInlineStart = (10 + Math.max(0, (row.level || 1) - 1) * 14) + "px";
      if (isBlockedItem) label.title = "该项目本次不可评定";
      tr.append(label);
      for (const column of columns) {
        const staticCell = isBlockedItem || column.available === false;
        tr.append(amountCell(row, column, {static: staticCell}));
      }
      tbody.append(tr);
    }
  }

  function showBlocked(checks) {
    blocked.replaceChildren();
    blocked.append(el("h3", "", "本次暂不出数"));
    blocked.append(el("p", "",
      "这张报表还有需要处理的问题，处理前不显示金额，以免给出不准确的数。"));
    const list = el("ul");
    for (const check of checks.filter(item => item.severity === "block_report")) {
      const target = UI.targetText(check.target);
      list.append(el("li", "", (check.code ? check.code + " · " : "") + (check.message || "") +
        (target ? "（" + target + "）" : "") + " " + UI.ownerText(check.owner)));
    }
    blocked.append(list);
    blocked.hidden = false;
  }

  function showEmpty() {
    empty.replaceChildren();
    empty.append(el("h3", "", "本期暂无金额"));
    empty.append(el("p", "", "这个账套在所选期间还没有登记期初余额或记账凭证，因此本期报表没有可显示的数。"));
    empty.append(el("p", "", "显示为“—”的项目，表示该项暂时取不到数，不代表金额为零。"));
    empty.append(el("p", "", "先补登期初余额或记账凭证，再点右上角“刷新”即可看到报表。"));
    empty.hidden = false;
  }

  function renderReport(payload) {
    currentDigest = payload.state.digest;
    byId("digest").textContent = shortDigest(currentDigest);
    byId("digest-foot").textContent = shortDigest(currentDigest);
    byId("generated").textContent = timeText(payload.state.generated_at);
    byId("checks-version").textContent = payload.state.checks_version || UI.DASH;
    renderColumns(payload.columns);

    const blockedReport = UI.hasBlockingCheck(payload.checks);
    const isEmpty = !blockedReport && UI.isEmptyReport(payload);
    resetBody();
    blocked.hidden = true;
    empty.hidden = true;

    if (blockedReport) {
      showBlocked(payload.checks);
      table.hidden = true;
      return;
    }
    if (isEmpty) {
      showEmpty();
      table.hidden = true;
      return;
    }
    renderRows(payload, new Set(UI.blockedItemIds(payload.checks)));
    table.hidden = false;
  }

  function resetBody() {
    tbody.replaceChildren();
  }

  /** 合并两处诊断，按 code + target 去重，保留后端原始严重度与责任方。 */
  function mergeChecks(primary, secondary) {
    const merged = [];
    const seen = new Set();
    for (const check of [...(Array.isArray(primary) ? primary : []),
                         ...(Array.isArray(secondary) ? secondary : [])]) {
      if (!check) continue;
      const identity = (check.code || "") + "|" + JSON.stringify(check.target || {});
      if (seen.has(identity)) continue;
      seen.add(identity);
      merged.push(check);
    }
    return merged;
  }

  function renderDiagnostics(checks) {
    diagnostics.replaceChildren();
    const groups = UI.groupChecks(checks);
    const total = Array.isArray(checks) ? checks.length : 0;
    diagCount.textContent = total ? "共 " + total + " 条" : "无异常";
    if (!groups.length) {
      diagnostics.append(el("p", "rp-muted", "本次未发现异常。"));
      return;
    }
    for (const group of groups) {
      const section = el("section", "rp-diag-group");
      const heading = el("h3");
      heading.append(el("span", "rp-tag is-" + group.level, group.label));
      heading.append(el("span", "", group.items.length + " 条"));
      section.append(heading);
      const list = el("ul", "rp-diag-list");
      for (const entry of group.items) {
        const check = entry.check;
        const item = el("li", "rp-diag-item is-" + entry.meta.level);
        const meta = el("div", "rp-diag-meta");
        meta.append(el("span", "rp-tag is-" + entry.meta.level, check.code || "—"));
        meta.append(el("span", "", UI.ownerText(check.owner)));
        const target = UI.targetText(check.target);
        if (target) meta.append(el("span", "", target));
        item.append(meta);
        item.append(el("p", "", check.message || ""));
        list.append(item);
      }
      section.append(list);
      diagnostics.append(section);
    }
  }

  function failureText(error) {
    if (error instanceof RequestError) {
      if (error.status === 404) return "无法访问该账套（404），请返回账套管理重新选择。";
      if (error.status === 401) return "登录状态已失效，请重新登录后再读取报表。";
      if (error.status === 422) return error.publicMessage || "该账套超出报表容量限制，请联系教师。";
      if (error.status >= 500) return "报表自检或数据读取失败（" + error.status + "），请稍后重试。";
      return error.publicMessage || "报表读取失败（" + error.status + "），请点击“刷新”重试。";
    }
    return "报表读取失败，请检查网络后点击“刷新”重试。";
  }

  function renderFailure(error) {
    tbody.replaceChildren();
    table.hidden = true;
    blocked.hidden = true;
    empty.hidden = true;
    showFeedback(failureText(error), "error");
    diagnostics.replaceChildren(el("p", "rp-muted", "报表读取失败，诊断暂不可用。"));
    diagCount.textContent = "";
    byId("digest").textContent = UI.DASH;
    byId("digest-foot").textContent = UI.DASH;
    byId("generated").textContent = UI.DASH;
  }

  async function load(options) {
    const keepRetry = Boolean(options && options.keepRetry);
    const notice = options && options.notice;
    if (!keepRetry) retryBudget = 1;
    const ticket = gate.begin();
    round = ticket.generation;
    closeDrawer();
    setLoading(true);
    showFeedback("", "");
    blocked.hidden = true;
    empty.hidden = true;
    diagnostics.replaceChildren(el("p", "rp-muted", "正在读取诊断…"));
    diagCount.textContent = "";
    try {
      const stateBody = await request(root.dataset.stateUrl, ticket.signal);
      if (!gate.isCurrent(ticket)) return;
      currentDigest = stateBody.state.digest;
      renderSummary(stateBody);
      const query = "?state_digest=" + encodeURIComponent(currentDigest);
      const results = await Promise.all([
        request(root.dataset.reportUrl + query, ticket.signal),
        request(root.dataset.siblingUrl + query, ticket.signal),
      ]);
      if (!gate.isCurrent(ticket)) return;
      const own = results[0];
      const sibling = results[1];
      if (own.state.digest !== currentDigest || sibling.state.digest !== currentDigest) {
        throw new RequestError(409, {
          error: {code: "report_state_changed", message: "两张报表的数据版本不一致。"},
        });
      }
      renderReport(own);
      // 诊断来源有两处：`state/` 的 diagnostics 覆盖全账套（含仅影响本表之外
      // 的提示），报表响应 checks 只含本表相关项。只渲染后者会丢掉状态接口
      // 已给出的诊断（例如 C17 利息明细提示），因此合并去重后一起展示。
      renderDiagnostics(mergeChecks(stateBody.diagnostics, own.checks));
      if (notice) showFeedback(notice, "warn");
    } catch (error) {
      if (!gate.isCurrent(ticket) || error.name === "AbortError") return;
      if (error.code === "report_state_changed" && retryBudget > 0) {
        retryBudget -= 1;
        return load({keepRetry: true, notice: "数据版本已变化，已整页重新读取。"});
      }
      renderFailure(error);
    } finally {
      if (gate.isCurrent(ticket)) setLoading(false);
    }
  }

  function openDrawer(trigger) {
    lastFocus = trigger || document.activeElement;
    drawer.hidden = false;
    overlay.hidden = false;
    drawerBody.replaceChildren(el("p", "rp-muted", "正在读取追溯…"));
    closeButton.focus();
  }

  function closeDrawer() {
    if (traceController) {
      traceController.abort();
      traceController = null;
    }
    if (drawer.hidden) return;
    drawer.hidden = true;
    overlay.hidden = true;
    if (lastFocus && typeof lastFocus.focus === "function") lastFocus.focus();
    lastFocus = null;
  }

  function traceNote() {
    return displayOnly
      ? "本账套为展示模拟数据：金额与凭证引用仅用于界面验收，不作为会计验收基准。"
      : "追溯只读已校验凭证，与报表同源同快照；未提供逐笔凭证引用时显示“未提供”。";
  }

  function renderTrace(payload, button) {
    drawerBody.replaceChildren();
    drawerBody.append(el("p", "rp-drawer-subject",
      (button.dataset.label || payload.item) + " · " + (button.dataset.columnLabel || payload.column)));
    drawerBody.append(el("p", "rp-drawer-meta",
      "数据版本 " + shortDigest(payload.state.digest) + " · 规则 " + (payload.rules || []).length +
      " 条 · 凭证引用 " + (payload.total_vouchers || 0) + " 条"));
    const amount = el("p", "rp-drawer-amount", UI.formatAmount(payload.amount));
    if (UI.isAmount(payload.amount) && payload.amount.startsWith("-")) amount.classList.add("is-negative");
    drawerBody.append(amount);
    drawerBody.append(el("p", "rp-drawer-note", traceNote()));

    for (const rule of payload.rules || []) {
      const card = el("section", "rp-rule");
      const head = el("div", "rp-rule-head");
      if (rule.account) {
        head.append(el("span", "rp-mono", rule.account));
        head.append(el("span", "", rule.name || ""));
        head.append(el("span", "rp-tag", BASIS_LABELS[rule.basis] || rule.basis || "取数"));
      } else {
        head.append(el("span", "", rule.name || rule.item || "合计引用"));
        head.append(el("span", "rp-tag", BASIS_LABELS[rule.basis] || "合计引用"));
      }
      const sign = rule.sign === -1 ? "− " : "";
      head.append(el("span", "rp-rule-amount", sign + UI.formatAmount(rule.amount)));
      card.append(head);
      // 真实后端同时给出取数金额 amount 与已应用方向/重分类的有符号贡献 contribution。
      // 两者口径不同，分开标明，避免读者把 amount 直接相加。
      if (rule.contribution !== undefined && rule.contribution !== null) {
        const facts = el("p", "rp-rule-facts");
        facts.append(el("span", "", "取数金额 " + UI.formatAmount(rule.amount)));
        facts.append(el("span", "", "有符号贡献 " + UI.formatAmount(rule.contribution)));
        card.append(facts);
      }
      const vouchers = Array.isArray(rule.vouchers) ? rule.vouchers : [];
      if (!vouchers.length) {
        card.append(el("p", "rp-voucher-empty", rule.account
          ? "未提供逐笔凭证引用。"
          : "合计项只引用子项贡献，不重复凭证引用。"));
      } else {
        const voucherTable = el("table", "rp-voucher-table");
        const thead = el("thead");
        const headRow = el("tr");
        for (const title of ["凭证号", "凭证ID", "日期", "行", "借方", "贷方", "分录贡献"]) {
          const th = el("th", "", title);
          th.scope = "col";
          headRow.append(th);
        }
        thead.append(headRow);
        voucherTable.append(thead);
        const voucherBody = el("tbody");
        for (const voucher of vouchers) {
          const row = el("tr");
          // 凭证号与凭证 ID 来自账套真实凭证；ID 便于回查原始分录。
          row.append(el("td", "", voucher.number || UI.DASH));
          const idCell = el("td", "rp-voucher-id", voucher.id ? String(voucher.id).slice(0, 8) : UI.DASH);
          if (voucher.id) idCell.title = String(voucher.id);
          row.append(idCell);
          row.append(el("td", "", voucher.date || UI.DASH));
          row.append(el("td", "", String(voucher.position === undefined ? UI.DASH : voucher.position)));
          row.append(el("td", "", UI.formatAmount(voucher.debit)));
          row.append(el("td", "", UI.formatAmount(voucher.credit)));
          // 分录贡献：该分录对本项目的实际有符号影响；重分类排除的分录为空。
          const contrib = voucher.contribution;
          const contribCell = el("td", "rp-voucher-contribution",
            contrib === null || contrib === undefined ? "" : UI.formatAmount(contrib));
          row.append(contribCell);
          voucherBody.append(row);
        }
        voucherTable.append(voucherBody);
        // 包一层横向滚动容器：抽屉窄时借贷两列仍可完整查看，不被裁切。
        const voucherWrap = el("div", "rp-voucher-wrap");
        voucherWrap.tabIndex = 0;
        voucherWrap.setAttribute("role", "region");
        voucherWrap.setAttribute("aria-label", "来源凭证明细，可用方向键横向滚动");
        voucherWrap.append(voucherTable);
        card.append(voucherWrap);
      }
      drawerBody.append(card);
    }
    if (payload.truncated) {
      // 展示条数受 200 张上限约束，但金额按全部贡献计算，需向读者说明二者不同。
      const shown = (payload.rules || []).reduce(
        (sum, rule) => sum + (Array.isArray(rule.vouchers) ? rule.vouchers.length : 0), 0);
      drawerBody.append(el("p", "rp-drawer-note",
        "来源凭证共 " + payload.total_vouchers + " 张，列表仅展示其中 " + shown +
        " 张；上方金额已按全部凭证的贡献计算，不受列表截断影响。"));
    } else if (payload.total_vouchers) {
      drawerBody.append(el("p", "rp-drawer-note",
        "来源凭证共 " + payload.total_vouchers + " 张，已全部列出。"));
    }
    renderTraceChecks(payload.checks);
  }

  function renderTraceChecks(checks) {
    if (!Array.isArray(checks) || !checks.length) return;
    for (const group of UI.groupChecks(checks)) {
      for (const entry of group.items) {
        drawerBody.append(el("p", "rp-drawer-note",
          (entry.check.code ? entry.check.code + " · " : "") + (entry.check.message || "")));
      }
    }
  }

  function renderTraceError(error, button) {
    drawerBody.replaceChildren();
    drawerBody.append(el("p", "rp-drawer-subject",
      (button.dataset.label || "") + " · " + (button.dataset.columnLabel || "")));
    const box = el("div", "rp-drawer-error");
    if (error instanceof RequestError && error.code === "report_column_unavailable") {
      const reason = error.params && error.params.reason;
      box.append(el("p", "", error.publicMessage || "该列不可用，不能提供追溯金额。"));
      box.append(el("p", "", "原因：" + (reason ? UI.columnReason(reason) : "项目或列本次不可评定")));
      box.append(el("p", "", "页面不展示不可信的追溯金额，也不用 0 替代。"));
    } else if (error instanceof RequestError && error.status === 400) {
      box.append(el("p", "", error.publicMessage || "追溯参数不完整，请刷新后重试。"));
    } else if (error instanceof RequestError && error.status === 404) {
      box.append(el("p", "", "账套不存在或无权访问。"));
    } else {
      box.append(el("p", "", "追溯读取失败，请稍后重试。"));
    }
    drawerBody.append(box);
  }

  async function loadTrace(button) {
    const params = new URLSearchParams({
      report: kind,
      item: button.dataset.item,
      column: button.dataset.column,
      state_digest: currentDigest || "",
    });
    const roundAtOpen = round;
    traceController = new AbortController();
    try {
      const payload = await request(root.dataset.traceUrl + "?" + params.toString(),
        traceController.signal);
      if (roundAtOpen !== round) return;
      renderTrace(payload, button);
    } catch (error) {
      if (error.name === "AbortError" || roundAtOpen !== round) return;
      if (error.code === "report_state_changed") {
        closeDrawer();
        load({notice: "数据版本已变化，已重新读取报表，请重新打开追溯。"});
        return;
      }
      renderTraceError(error, button);
    }
  }

  function trapFocus(event) {
    if (drawer.hidden) return;
    if (event.key === "Escape") {
      event.preventDefault();
      closeDrawer();
      return;
    }
    if (event.key !== "Tab") return;
    const focusables = drawer.querySelectorAll(
      "button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])");
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  // 账套信息区：宽屏默认展开（信息一屏可见），窄屏默认折叠，
  // 把首屏留给报表主体；用户可随时点开。
  (function initSummary() {
    const summary = document.getElementById("rp-summary");
    if (summary) summary.open = window.matchMedia("(min-width: 721px)").matches;
  })();

  byId("refresh").addEventListener("click", () => load());
  byId("book").addEventListener("change", event => {
    if (event.target.value) window.location.assign(event.target.value);
  });
  overlay.addEventListener("click", closeDrawer);
  closeButton.addEventListener("click", closeDrawer);
  drawer.addEventListener("keydown", trapFocus);
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !drawer.hidden) closeDrawer();
  });
  tbody.addEventListener("click", event => {
    const button = event.target.closest("button[data-item]");
    if (!button || button.disabled || table.hidden) return;
    openDrawer(button);
    loadTrace(button);
  });

  load();
})();
