/* 教师动态凭证列表（P04）与凭证录入工作台（P03）。
 *
 * 所有数据来自既有 /api/books/ 接口：列表读摘要回执，录入台读 context 与凭证
 * 详情回执，保存只调用既有创建/修改接口。金额合计复用 UI-05 的整数分值算法
 * （window.VoucherMath），仅作录入提示，不作为核算依据。
 */
(() => {
  "use strict";

  const root = document.querySelector("[data-accounting-page]");
  if (!root) return;

  const page = root.dataset.accountingPage;
  const byId = (id) => document.getElementById("au-" + id);
  const zeroUuid = "00000000-0000-0000-0000-000000000000";
  const isUuid = (value) =>
    typeof value === "string" && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(value);
  const isCount = (value) => Number.isSafeInteger(value) && value >= 0;
  const actor = root.dataset.actorScope;
  const NUMBER_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_-]{0,29}$/;
  const MAX_ROWS = 30;

  // ---------------------------------------------------------------- 公共

  class RequestError extends Error {
    constructor(status, code, fields, field, current, params) {
      super(code || "Unexpected response");
      this.status = status;
      this.code = code || "";
      this.fields = fields || null;
      this.field = field || "";
      this.current = current;
      this.params = params;
    }
  }

  async function request(url, options) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(url, {
        ...options,
        signal: controller.signal,
        credentials: "same-origin",
        redirect: "error",
        cache: "no-store",
      });
      const type = (response.headers.get("Content-Type") || "").toLowerCase();
      if (!type.startsWith("application/json")) throw new RequestError(response.status);
      const data = await response.json();
      if (!response.ok) {
        const detail = data && data.error ? data.error : {};
        throw new RequestError(response.status, detail.code, detail.fields, detail.field, data?.current, detail.params);
      }
      return { data, status: response.status };
    } finally {
      clearTimeout(timeout);
    }
  }

  function feedback(text, level = "") {
    const box = byId("feedback");
    if (!box) return;
    box.className = "au-feedback" + (level ? " au-" + level : "");
    box.textContent = text;
    box.hidden = !text;
  }

  function describe(error, label) {
    if (error.status === 401 || error.status === 403) {
      return "会话已失效或当前身份无权访问。请重新登录后再试。";
    }
    if (error.status === 404) {
      return "账套或凭证不存在，也可能无权访问。可返回凭证列表。";
    }
    return label + "读取失败，请重试。";
  }

  function serviceSupport() {
    try {
      return JSON.parse(root.dataset.capacityService || "{}");
    } catch {
      return {};
    }
  }

  function shortStamp(value) {
    const date = typeof value === "string" ? new Date(value) : null;
    if (!date || !Number.isFinite(date.getTime())) return "—";
    const parts = new Intl.DateTimeFormat("zh-CN", {
      timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hour12: false,
    }).formatToParts(date);
    const pick = (type) => (parts.find((part) => part.type === type) || {}).value || "";
    return pick("month") + "-" + pick("day") + " " + pick("hour") + ":" + pick("minute");
  }

  function facts(pairs) {
    return pairs.map(([label, value]) => {
      const span = document.createElement("span");
      span.className = "au-fact";
      const strong = document.createElement("strong");
      strong.textContent = value;
      span.append(label + "：", strong);
      return span;
    });
  }

  async function fillBookBar() {
    const node = byId("bookbar-text");
    if (!node) return null;
    try {
      const { data } = await request(root.dataset.bookDetail);
      const period = data.period ? data.period.start + " 至 " + data.period.end : "期间不可用";
      node.replaceChildren(...facts([
        ["企业", (data.company && data.company.name) || "企业名称未提供"],
        ["期间", period],
        ["来源", typeof data.title === "string" && data.title ? data.title : "—"],
      ]));
      return data;
    } catch {
      node.textContent = "账套上下文读取失败，可返回账套管理重试。";
      return null;
    }
  }

  // ---------------------------------------------------------------- 列表

  function setupList() {
    const collection = root.dataset.voucherCollection;
    const contextUrl = root.dataset.voucherContext;
    const editorPattern = root.dataset.editorPattern;
    const PAGE_SIZE = 20;
    // The list receipt counts vouchers under the current filter, not the whole
    // book, so this page states the dimensions but publishes no used figure.
    const listCapacity = window.AccountingCapacity
      ? window.AccountingCapacity.create({ scope: root, service: serviceSupport() }) : null;
    listCapacity?.publish("unknown", { reason: "unsupported" });

    const queryState = new URLSearchParams(location.search);
    const requestedPage = Number(queryState.get("page"));
    let page = Number.isSafeInteger(requestedPage) && requestedPage > 0 && requestedPage <= 2147483647 ?
      requestedPage : 1;
    let status = ["draft", "ready"].includes(queryState.get("status")) ? queryState.get("status") : "";
    let number = NUMBER_PATTERN.test(queryState.get("number") || "") ? queryState.get("number").toUpperCase() : "";
    const discardReceiptKey = "accounting-ui.voucher-discard-result." + root.dataset.bookId + "." + actor;
    let discardReceipt;
    try {
      discardReceipt = sessionStorage.getItem(discardReceiptKey);
      sessionStorage.removeItem(discardReceiptKey);
    } catch { /* Optional receipt banner. */ }
    let data = null;
    let generation = 0;
    let businesses = new Map();
    let contextLoaded = false;

    const rows = byId("vrows");
    const table = byId("vtable");
    const pager = byId("pagination");
    const retry = byId("retry");
    const search = byId("search");
    const numberInput = byId("number");
    const reset = byId("reset");
    const segments = Array.from(document.querySelectorAll(".au-segment"));

    const editorUrl = (id) => editorPattern.replace(zeroUuid, id);
    const filtered = () => Boolean(status || number);

    async function loadContext() {
      try {
        const { data: context } = await request(contextUrl);
        businesses = new Map((context.businesses || []).map((row) => [row.id, row]));
      } catch {
        businesses = new Map();
      }
      contextLoaded = true;
    }

    function acceptList(payload, requested) {
      const pagination = payload && payload.pagination;
      if (!pagination || pagination.page !== requested
        || !isCount(pagination.total) || !isCount(pagination.pages)) return false;
      if (!Array.isArray(payload.items)) return false;
      return payload.items.every((item) =>
        isUuid(item.id)
        && (item.number === null || typeof item.number === "string")
        && (item.date === null || typeof item.date === "string")
        && (item.business_id === null || isUuid(item.business_id))
        && typeof item.memo === "string"
        && (item.status === "draft" || item.status === "ready")
        && isCount(item.revision)
        && typeof item.created_at === "string" && typeof item.updated_at === "string"
        && isCount(item.line_count)
        && (item.debit_total === null || typeof item.debit_total === "string")
        && (item.credit_total === null || typeof item.credit_total === "string"));
    }

    function businessLabel(item) {
      if (!item.business_id) return "—";
      const business = businesses.get(item.business_id);
      if (business) return business.number;
      return contextLoaded ? "业务不可用" : "—";
    }

    function render() {
      if (!data) return;
      rows.replaceChildren();
      for (const item of data.items) {
        const draft = item.status === "draft";
        const row = byId("voucher-row").content.cloneNode(true);
        const values = {
          number: item.number || "未编号",
          updated: "更新于 " + shortStamp(item.updated_at),
          date: item.date || "—",
          memo: item.memo || "—",
          business: businessLabel(item),
          debit: item.debit_total === null ? "—" : item.debit_total,
          credit: item.credit_total === null ? "—" : item.credit_total,
          lines: String(item.line_count),
          revision: (draft ? "r" : "v") + item.revision,
        };
        for (const [key, value] of Object.entries(values)) {
          row.querySelector('[data-field="' + key + '"]').textContent = value;
        }
        const badge = row.querySelector('[data-field="status"]');
        badge.textContent = draft ? "草稿" : "正式凭证";
        badge.dataset.state = draft ? "draft" : "ready";
        const open = row.querySelector("[data-open]");
        const backlink = new URLSearchParams({ page: String(page) });
        if (status) backlink.set("status", status);
        if (number) backlink.set("number", number);
        open.href = editorUrl(item.id) + "?" + backlink;
        open.textContent = draft ? "继续录入" : "查看凭证";
        open.setAttribute("aria-label", open.textContent + " " + (item.number || "未编号"));
        rows.append(row);
      }

      const total = data.pagination.total;
      byId("page-label").textContent =
        "服务端第 " + data.pagination.page + " / " + data.pagination.pages + " 页 · 共 "
        + total + " 张凭证（每页 " + PAGE_SIZE + " 条）";
      table.hidden = !data.items.length;
      pager.hidden = !total;
      byId("previous").disabled = data.pagination.page <= 1;
      byId("next").disabled = data.pagination.page >= data.pagination.pages;
      if (!total) {
        feedback(filtered()
          ? "当前筛选条件下暂无匹配凭证。请切换状态筛选或清空精确凭证编号后重试。"
          : "当前账套尚未录入任何凭证。可点击右上角“新建凭证”录入第一张记账凭证。");
      } else if (!data.items.length) {
        feedback("该页暂无凭证，请返回有效页。");
      } else {
        feedback("");
      }
    }

    async function load(requested) {
      const ticket = ++generation;
      page = requested;
      data = null;
      rows.replaceChildren();
      table.hidden = pager.hidden = retry.hidden = true;
      numberInput.disabled = search.disabled = reset.disabled = true;
      feedback("正在读取当前账套凭证列表…", "info");
      const query = new URLSearchParams({ page: String(requested), page_size: String(PAGE_SIZE) });
      if (status) query.set("status", status);
      if (number) query.set("number", number);
      try {
        const { data: result, status: http } = await request(collection + "?" + query.toString());
        if (ticket !== generation) return;
        if (http !== 200 || !acceptList(result, requested)) throw new Error("Invalid voucher list");
        if (result.pagination.pages && requested > result.pagination.pages) {
          return load(result.pagination.pages);
        }
        data = result;
        numberInput.disabled = search.disabled = reset.disabled = false;
        render();
        if (discardReceipt) {
          feedback(discardReceipt === "deleted" ? "草稿已废弃。" : "已核对废弃结果，服务器已无该草稿。", "success");
          discardReceipt = null;
        }
      } catch (error) {
        if (ticket !== generation) return;
        feedback(describe(error, "凭证列表"), "error");
        retry.hidden = false;
      }
    }

    for (const button of segments) {
      button.addEventListener("click", () => {
        status = button.dataset.status || "";
        for (const other of segments) {
          other.setAttribute("aria-pressed", String(other === button));
        }
        load(1);
      });
    }
    search.addEventListener("click", () => {
      number = numberInput.value.trim().toUpperCase();
      load(1);
    });
    numberInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        search.click();
      }
    });
    reset.addEventListener("click", () => {
      status = "";
      number = "";
      numberInput.value = "";
      for (const button of segments) {
        button.setAttribute("aria-pressed", String((button.dataset.status || "") === ""));
      }
      load(1);
    });
    byId("previous").addEventListener("click", () => load(page - 1));
    byId("next").addEventListener("click", () => load(page + 1));
    retry.addEventListener("click", () => load(page));

    fillBookBar();
    numberInput.value = number;
    for (const button of segments) {
      button.setAttribute("aria-pressed", String((button.dataset.status || "") === status));
    }
    loadContext().then(() => load(page));
  }

  // ---------------------------------------------------------------- 录入台

  const TEACHER_MESSAGES = {
    format: "金额格式有误，请输入正数。",
    scale: "小数位超出两位。",
    range: "金额须在 0.01 至 999,999,999,999.99 之间。",
  };
  const BALANCE_LABELS = {
    empty: "未填写",
    balanced: "借贷平衡",
    unbalanced: "借贷不平",
    invalid: "金额有误",
  };

  function setupEditor() {
    const math = window.VoucherMath;
    const form = byId("voucher");
    if (!math || !form) return;

    const contextUrl = root.dataset.voucherContext;
    const collection = root.dataset.voucherCollection;
    const voucherPattern = root.dataset.voucherPattern;
    const editorPattern = root.dataset.editorPattern;
    const bookId = root.dataset.bookId;
    const initialId = root.dataset.voucherId || "";
    const taskLocked = root.dataset.taskLocked === "true";
    const autoSave = root.dataset.studentEditor === "true" && !taskLocked;
    let autoTimer;
    // I7: the editor only publishes a whole-book voucher count; it never
    // derives one from the page it is editing.
    const capacity = window.AccountingCapacity
      ? window.AccountingCapacity.create({ scope: root, service: serviceSupport() }) : null;
    let capacityStale = false;

    // A write changes the whole-book count, so the figure from before the
    // write may no longer hold. It is dropped rather than adjusted by hand.
    function invalidateCapacity() {
      if (!capacity) return;
      capacityStale = true;
      window.AccountingCapacity.notifyWrite(bookId);
      capacity.publish("unknown", { reason: "unavailable" });
    }

    const numberInput = byId("number");
    const dateInput = byId("date");
    const businessSelect = byId("business");
    const memoInput = byId("memo");
    const linesBody = byId("lines");

    let accounts = [];
    let postable = new Set();
    let businesses = [];
    let documents = [];
    let period = null;
    let ready = false;
    let voucher = null;
    let documentIds = [];
    let savedSignature = "";
    let saving = false;
    let blocked = false;
    let readonly = false;
    let editingReady = false;
    let conflict = null;
    let operation = null;
    let pending = null;
    let notice = null;
    let allowLeave = false;
    let tabId = null;

    const TAB_KEY = "accounting-ui.voucher-tab";
    const CREATE_PREFIX = "accounting-ui.voucher-create.";
    const UPDATE_PREFIX = "accounting-ui.voucher-update.";
    const CREATE_KEY = CREATE_PREFIX + bookId;
    const updateKey = (id) => UPDATE_PREFIX + bookId + "." + id;
    const scopedKey = (key) => key + "." + actor;
    const fieldsLocked = () => taskLocked || readonly || !ready || saving || Boolean(pending || conflict);
    const documentPanel = window.VoucherDocuments.create({
      byId, contextUrl, fieldsLocked, getReferences: () => documentIds, changeReference,
    });

    const csrf = () => (form.elements.csrfmiddlewaretoken ? form.elements.csrfmiddlewaretoken.value : "");
    const jsonHeaders = () => ({ "Content-Type": "application/json", "X-CSRFToken": csrf() });
    const newKey = () => (crypto.randomUUID ? crypto.randomUUID() : fallbackKey());
    const voucherUrl = (id) => voucherPattern.replace(zeroUuid, id);
    const editorUrl = (id) => editorPattern.replace(zeroUuid, id);

    function fallbackKey() {
      const bytes = crypto.getRandomValues(new Uint8Array(16));
      bytes[6] = (bytes[6] & 15) | 64;
      bytes[8] = (bytes[8] & 63) | 128;
      return Array.from(bytes, (value) => value.toString(16).padStart(2, "0"))
        .join("").replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, "$1-$2-$3-$4-$5");
    }

    /** 与接口 DECIMAL_PATTERN 一致：正数、最多 12 位整数、最多两位小数。 */
    function parseAmount(raw) {
      const text = String(raw == null ? "" : raw).replace(/^[ \t]+|[ \t]+$/g, "");
      if (text === "") return { kind: "empty" };
      if (!/^(?:\d+(?:\.\d+)?|\.\d+)$/.test(text)) return { kind: "error", reason: "format" };
      const [whole, fraction = ""] = text.split(".");
      if (fraction.length > 2) return { kind: "error", reason: "scale" };
      if (whole.length > 12) return { kind: "error", reason: "range" };
      const cents = Number(whole) * 100 + Number((fraction + "00").slice(0, 2));
      if (!Number.isSafeInteger(cents) || cents <= 0) return { kind: "error", reason: "range" };
      return { kind: "ok", cents };
    }

    function readRows() {
      return Array.from(linesBody.querySelectorAll("tr")).map((tr) => {
        const fields = tr.querySelectorAll("input");
        return {
          tr,
          select: tr.querySelector("select"),
          account: tr.querySelector("select").value,
          debitField: fields[0],
          creditField: fields[1],
          debit: fields[0].value,
          credit: fields[1].value,
        };
      });
    }

    function amountInput(value, label) {
      const input = document.createElement("input");
      input.type = "text";
      input.inputMode = "decimal";
      input.autocomplete = "off";
      input.spellcheck = false;
      input.maxLength = 18;
      input.value = value == null ? "" : String(value);
      input.setAttribute("aria-label", label);
      input.addEventListener("input", refresh);
      return input;
    }

    function createRow(values = {}) {
      const tr = document.createElement("tr");
      const indexCell = document.createElement("td");
      indexCell.className = "au-line-index";

      const accountCell = document.createElement("td");
      const select = document.createElement("select");
      select.className = "au-line-account";
      select.append(new Option("未选择", ""));
      for (const account of accounts) {
        if (!account.postable) continue;
        select.append(new Option(account.code + " " + account.name, account.code));
      }
      select.value = values.account || "";
      select.addEventListener("change", refresh);
      accountCell.append(select);

      const debitCell = document.createElement("td");
      const debit = amountInput(values.debit, "借方金额");
      const badge = document.createElement("span");
      badge.className = "au-line-badge";
      badge.dataset.state = "empty";
      debitCell.append(debit, badge);

      const creditCell = document.createElement("td");
      creditCell.append(amountInput(values.credit, "贷方金额"));

      const removeCell = document.createElement("td");
      removeCell.className = "au-col-remove";
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "wb-button au-remove";
      remove.textContent = "移除";
      remove.addEventListener("click", () => {
        tr.remove();
        renumber();
        refresh();
      });
      removeCell.append(remove);

      tr.append(indexCell, accountCell, debitCell, creditCell, removeCell);
      linesBody.append(tr);
      renumber();
      return tr;
    }

    function renumber() {
      const list = Array.from(linesBody.querySelectorAll("tr"));
      list.forEach((tr, index) => {
        tr.querySelector(".au-line-index").textContent = String(index + 1);
        const remove = tr.querySelector(".au-remove");
        remove.setAttribute("aria-label", "移除第 " + (index + 1) + " 行分录");
      });
      byId("add").disabled = fieldsLocked() || list.length >= MAX_ROWS;
    }

    function fillFields(source) {
      numberInput.value = source.number || "";
      dateInput.value = source.date || "";
      businessSelect.value = source.business_id || "";
      memoInput.value = source.memo || "";
    }

    function renderLines(lines) {
      linesBody.replaceChildren();
      for (const line of lines) {
        createRow({ account: line.account || "", debit: line.debit || "", credit: line.credit || "" });
      }
      if (!lines.length) createRow();
      renumber();
    }

    function showWorkingCopy(source) {
      documentIds = source.document_ids.slice();
      fillFields(source);
      renderLines(source.lines);
      renderBusiness();
    }

    function workingCopy() {
      return {
        number: numberInput.value,
        date: dateInput.value,
        business_id: businessSelect.value,
        memo: memoInput.value,
        document_ids: documentIds.slice(),
        lines: readRows().map(({ account, debit, credit }) => ({ account, debit, credit })),
      };
    }

    function signature() {
      return JSON.stringify({
        number: numberInput.value.trim().toUpperCase(),
        date: dateInput.value || "",
        business_id: businessSelect.value || "",
        memo: memoInput.value.trim(),
        document_ids: documentIds.slice(),
        lines: readRows().map((row) => [row.account, row.debit.trim(), row.credit.trim()]),
      });
    }

    const isDirty = () => signature() !== savedSignature;

    function setNotice(kind, text) {
      notice = text ? { kind, text } : null;
    }

    const stateNames = { reopen: "退回草稿", discard: "废弃草稿" };
    const listDestination = new URL(byId("back").href);
    const incoming = new URLSearchParams(location.search);
    for (const field of ["page", "status", "number"]) {
      if (incoming.has(field)) listDestination.searchParams.set(field, incoming.get(field));
    }
    byId("back").href = listDestination.href;

    const ledgerRevisionText = incoming.get("ledger_revision") || "";
    const ledgerRevision = Number(ledgerRevisionText);
    const fromLedger = initialId && incoming.get("ledger_account_code") &&
      /^\d+$/.test(ledgerRevisionText) && isCount(ledgerRevision);
    if (fromLedger) {
      const back = byId("back-ledger");
      const destination = new URL(back.href);
      for (const field of ["account_code", "start_date", "end_date", "page", "page_size", "general_return"]) {
        const value = incoming.get("ledger_" + field);
        if (value) destination.searchParams.set(field, value);
      }
      back.href = destination.href;
      back.hidden = false;
    }

    function updateSaveState() {
      const node = byId("save-state");
      const save = byId("save");
      const retry = byId("retry-save");
      const dirty = isDirty();
      let text;
      if (taskLocked) text = "本任务当前只读。";
      else if (saving) text = pending ? "正在确认上次保存结果…" : "正在保存…";
      else if (pending) text = pending.message;
      // A blocked save keeps the specific server explanation visible instead of
      // collapsing it into the generic stop notice.
      else if (blocked) text = notice ? notice.text : "已停止保存：服务器上的凭证已有更新。";
      else if (notice) text = notice.text;
      else if (readonly) text = "正式凭证只读，不可修改";
      else if (dirty) text = "本地存在修改，尚未保存。";
      else if (voucher) text = "无未保存修改。";
      else text = "尚未保存。";
      node.textContent = text;
      node.dataset.state = saving ? "saving" : pending ? "pending"
        : blocked ? "conflict" : notice ? notice.kind : readonly ? "readonly" : dirty ? "dirty" : "clean";
      save.hidden = taskLocked || readonly || editingReady;
      save.classList.toggle("wb-button--primary", !voucher);
      save.disabled = taskLocked || readonly || saving || blocked || Boolean(pending) || !dirty || !ready;
      save.textContent = saving ? "正在保存…" : "保存草稿";
      retry.hidden = taskLocked || !pending;
      retry.disabled = saving || blocked;
      retry.textContent = pending?.action ? "核对上次" + stateNames[pending.action] + "结果" :
        pending?.formal ? "确认上次正式写入结果" : "确认上次保存结果";
      const available = !taskLocked && ready && voucher && !saving && !pending && !blocked;
      byId("submit-ready").hidden = !available || readonly;
      byId("submit-ready").textContent = editingReady ? "保存正式修改" : "提交正式凭证";
      byId("edit-ready").hidden = !available || !readonly;
      byId("cancel-ready").hidden = !available || !editingReady;
      byId("reopen").hidden = !available || !readonly;
      byId("discard").hidden = !available || readonly || editingReady;
      byId("open-comparison").hidden = !conflict;
    }

    function setControls() {
      const locked = fieldsLocked();
      // The stylesheet keys the read-only presentation off this attribute, so the
      // remove/add affordances disappear for a ready voucher.
      form.dataset.readonly = String(taskLocked || readonly);
      numberInput.disabled = dateInput.disabled = businessSelect.disabled = memoInput.disabled = locked;
      documentPanel.sync();
      for (const row of readRows()) {
        row.select.disabled = locked;
        row.debitField.disabled = locked;
        row.creditField.disabled = locked;
        row.tr.querySelector(".au-remove").disabled = locked;
      }
      renumber();
      updateSaveState();
    }

    function flag(field, parsed) {
      if (parsed.kind === "error") {
        field.setAttribute("aria-invalid", "true");
        field.title = TEACHER_MESSAGES[parsed.reason] || "";
      } else {
        field.removeAttribute("aria-invalid");
        field.removeAttribute("title");
      }
    }

    // 凭证分录按单边登记：一行只填借方或只填贷方，学生端「成对分录」的逐行
    // 完整性判断不适用于凭证模型。因此逐行只校验金额本身，平衡结论只看两列合计。
    function lineBadge(parsed) {
      const broken = [parsed.debit, parsed.credit].find((amount) => amount.kind === "error");
      if (broken) return { state: broken.reason, text: TEACHER_MESSAGES[broken.reason] };
      if (parsed.debit.kind === "ok" && parsed.credit.kind === "ok") {
        return { state: "invalid", text: "一行只能填借方或贷方" };
      }
      if (parsed.debit.kind === "ok") {
        return { state: "debit", text: "借方 " + math.formatCents(parsed.debit.cents) };
      }
      if (parsed.credit.kind === "ok") {
        return { state: "credit", text: "贷方 " + math.formatCents(parsed.credit.cents) };
      }
      return { state: "empty", text: "未填写" };
    }

    function refresh() {
      const rows = readRows();
      const parsed = rows.map((row) => ({ debit: parseAmount(row.debit), credit: parseAmount(row.credit) }));
      const summary = math.summarize(parsed, { messages: TEACHER_MESSAGES });
      rows.forEach((row, index) => {
        const item = lineBadge(parsed[index]);
        row.tr.dataset.state = item.state;
        const badge = row.tr.querySelector(".au-line-badge");
        badge.dataset.state = item.state;
        badge.textContent = item.text;
        flag(row.debitField, parsed[index].debit);
        flag(row.creditField, parsed[index].credit);
      });
      const broken = parsed.some((row) => row.debit.kind === "error" || row.credit.kind === "error");
      const doubled = parsed.some((row) => row.debit.kind === "ok" && row.credit.kind === "ok");
      const entered = parsed.filter((row) => row.debit.kind === "ok" || row.credit.kind === "ok").length;
      const blanks = parsed.filter((row) => row.debit.kind === "empty" && row.credit.kind === "empty").length;
      let state;
      let hintText = "";
      if (broken) {
        state = "invalid";
        hintText = "存在无效金额，合计暂不可用。";
      } else if (doubled) {
        state = "invalid";
        hintText = "同一行只能填写借方或贷方。";
      } else if (!entered) {
        state = "empty";
        hintText = "尚未填写金额。";
      } else if (summary.difference !== 0) {
        state = "unbalanced";
        hintText = "借贷合计不相等。";
      } else {
        state = "balanced";
        if (blanks) hintText = "有 " + blanks + " 行未填写，保存时不会提交。";
      }
      byId("total-debit").textContent = summary.debitText;
      byId("total-credit").textContent = summary.creditText;
      const diff = byId("total-diff");
      diff.textContent = state === "invalid" || state === "empty"
        ? "—" : math.formatCents(Math.abs(summary.difference));
      diff.dataset.state = state;
      const balance = byId("balance");
      balance.dataset.state = state;
      balance.textContent = BALANCE_LABELS[state] || state;
      const hint = byId("balance-hint");
      hint.hidden = !hintText;
      hint.textContent = hintText;
      updateSaveState();
    }

    function showErrors(errors) {
      for (const node of form.querySelectorAll("[data-error]")) {
        node.hidden = true;
        node.textContent = "";
      }
      for (const row of readRows()) {
        row.select.removeAttribute("aria-invalid");
        row.debitField.removeAttribute("aria-invalid");
        row.creditField.removeAttribute("aria-invalid");
      }
      const lineNotes = [];
      for (const [name, message] of Object.entries(errors || {})) {
        const text = typeof message === "string" ? message : (message && message.message) || "输入有误";
        if (name.startsWith("lines.")) {
          const parts = name.split(".");
          const index = Number(parts[1]);
          const row = readRows()[index];
          if (row) {
            if (parts[2] === "account") row.select.setAttribute("aria-invalid", "true");
            else if (parts[2] === "debit") row.debitField.setAttribute("aria-invalid", "true");
            else if (parts[2] === "credit") row.creditField.setAttribute("aria-invalid", "true");
          }
          lineNotes.push("第 " + (index + 1) + " 行：" + text);
          continue;
        }
        const node = form.querySelector('[data-error="' + name + '"]');
        if (node) {
          node.textContent = text;
          node.hidden = false;
        } else if (name === "document_ids" || name.startsWith("document_ids.")) {
          lineNotes.push("单据关联：" + text);
        }
      }
      const linesNode = form.querySelector('[data-error="lines"]');
      if (lineNotes.length && linesNode) {
        linesNode.textContent = lineNotes.join("；");
        linesNode.hidden = false;
      }
    }

    function collectDraft() {
      const errors = {};
      const number = numberInput.value.trim();
      if (number && !NUMBER_PATTERN.test(number)) {
        errors.number = "凭证编号最多 30 位，使用字母、数字、短横线或下划线。";
      }
      const memo = memoInput.value.trim();
      if (Array.from(memo).length > 120) errors.memo = "摘要最多 120 个字符。";
      const date = dateInput.value;
      if (date && period && (date < period.start || date > period.end)) {
        errors.date = "凭证日期须在账套会计期间内。";
      }
      const business = businessSelect.value;
      if (business && !businesses.some((row) => row.id === business)) {
        errors.business_id = "请选择本账套内的经济业务。";
      }
      const rows = readRows();
      if (rows.length > MAX_ROWS) errors.lines = "凭证最多可录入 " + MAX_ROWS + " 行分录。";
      const lines = [];
      rows.forEach((row, index) => {
        const debit = parseAmount(row.debit);
        const credit = parseAmount(row.credit);
        if (debit.kind === "error") errors["lines." + index + ".debit"] = TEACHER_MESSAGES[debit.reason];
        if (credit.kind === "error") errors["lines." + index + ".credit"] = TEACHER_MESSAGES[credit.reason];
        if (debit.kind === "ok" && credit.kind === "ok") {
          errors["lines." + index + ".credit"] = "同一行只能填写借方或贷方。";
        }
        if (row.account && !postable.has(row.account)) {
          errors["lines." + index + ".account"] = "请选择末级科目录入分录。";
        }
        const empty = !row.account && debit.kind === "empty" && credit.kind === "empty";
        lines.push({
          account: row.account,
          debit: debit.kind === "ok" ? math.formatCents(debit.cents) : "",
          credit: credit.kind === "ok" ? math.formatCents(credit.cents) : "",
          empty,
        });
      });
      const body = {
        number: number.toUpperCase(),
        date: date || null,
        business_id: business || null,
        memo,
        document_ids: documentIds.slice(),
        lines: lines.filter((line) => !line.empty)
          .map(({ account, debit, credit }) => ({ account, debit, credit })),
      };
      return { body, errors };
    }

    function renderStatus() {
      const badge = byId("vstatus");
      if (!voucher) {
        badge.dataset.state = "new";
        badge.textContent = "新建草稿";
        return;
      }
      if (voucher.status === "ready") {
        badge.dataset.state = readonly ? "readonly" : "ready";
        badge.textContent = "正式凭证 · 修订 " + voucher.revision + (readonly ? "（只读）" : "（编辑中）");
      } else {
        badge.dataset.state = "draft";
        badge.textContent = "服务器草稿 · 修订 " + voucher.revision;
      }
    }

    function renderBusiness() {
      const selected = businesses.find((row) => row.id === businessSelect.value);
      documentPanel.render(selected, selected ? documents.filter((row) => row.business_id === selected.id) : []);
    }

    function changeReference(row, checked) {
      if (!fieldsLocked() && row.business_id === businessSelect.value) {
        if (checked && !documentIds.includes(row.id)) documentIds = [...documentIds, row.id];
        if (!checked) documentIds = documentIds.filter((id) => id !== row.id);
        notice = null;
        refresh();
        scheduleDraft();
      }
      documentPanel.sync();
    }

    function adopt(source) {
      voucher = source;
      if (fromLedger && source.id === initialId && isCount(source.revision)) {
        const notice = byId("ledger-revision");
        const changed = source.revision !== ledgerRevision;
        notice.classList.toggle("au-pending", changed);
        notice.classList.toggle("au-info", !changed);
        notice.textContent = "明细账记录的凭证修订为 " + ledgerRevision + "，当前显示修订 " +
          source.revision + (changed ? "。凭证修订已变化，可返回明细账重新查询。" : "。");
        notice.hidden = false;
      }
      editingReady = false;
      readonly = source.status === "ready";
      showWorkingCopy(source);
      savedSignature = signature();
      renderStatus();
      setControls();
      refresh();
    }

    // -------------------------------------------------- 待确认请求的本地记录

    function copiedFromOpener(id) {
      if (!window.opener) return false;
      // Older editors did not store an identity. A linked tab cannot prove
      // ownership of those copied records.
      if (!id) return true;
      try {
        return window.opener.sessionStorage.getItem(TAB_KEY) === id;
      } catch {
        // A cross-origin opener cannot be inspected. A live editor can still
        // be detected by the lock below.
        return false;
      }
    }

    function claimTab(id) {
      if (!navigator.locks) return Promise.resolve(true);
      return new Promise((resolve) => {
        const controller = new AbortController();
        // A preceding document may still be releasing the lock on navigation.
        const timer = setTimeout(() => controller.abort(), 250);
        navigator.locks.request(TAB_KEY + "." + id, { signal: controller.signal }, () => {
          clearTimeout(timer);
          resolve(true);
          return new Promise((release) => window.addEventListener("pagehide", release, { once: true }));
        }).catch(() => {
          clearTimeout(timer);
          resolve(!controller.signal.aborted);
        });
      });
    }

    async function identifyTab() {
      try {
        const stored = sessionStorage.getItem(TAB_KEY);
        const id = isUuid(stored) ? stored : null;
        if (!copiedFromOpener(id) && id && await claimTab(id)) return id;
        // Chrome may clone storage for window.open() and Duplicate. Remove
        // only voucher intents in this copy, before allowing any recovery.
        if (window.opener || id) {
          for (const key of Object.keys(sessionStorage)) {
            if (key.startsWith(CREATE_PREFIX) || key.startsWith(UPDATE_PREFIX)) {
              sessionStorage.removeItem(key);
            }
          }
        }
        const freshId = newKey();
        sessionStorage.setItem(TAB_KEY, freshId);
        await claimTab(freshId);
        return freshId;
      } catch {
        return null;
      }
    }

    function readStored(key) {
      // I2 used the unscoped key. Untagged entries remain readable in their
      // original tab after the copy check.
      return readEntry(scopedKey(key)) || readEntry(key);
    }

    function readEntry(key) {
      if (!tabId) return null;
      try {
        const entry = JSON.parse(sessionStorage.getItem(key));
        if (entry?.actor === actor && Array.isArray(entry.body?.document_ids) &&
            (entry.tabId === undefined || entry.tabId === tabId) &&
            Array.isArray(entry.body.lines)) return entry;
      } catch {
        // Browser storage may be disabled or contain an incomplete entry.
      }
      return null;
    }

    function store(key, value) {
      if (!tabId) return false;
      try {
        sessionStorage.setItem(scopedKey(key), JSON.stringify({ ...value, tabId }));
        return true;
      } catch {
        return false;
      }
    }

    function drop(key) {
      try {
        sessionStorage.removeItem(scopedKey(key));
        if (readEntry(key)) sessionStorage.removeItem(key);
      } catch {
        // Storage is optional; the in-memory copy still protects this visit.
      }
    }

    function holdForConfirmation(frozen, message) {
      pending = {
        ...frozen,
        message: message || "保存结果待确认。当前显示上次请求的内容，请核对后确认。",
      };
      showWorkingCopy(frozen.body);
    }

    function matchesPendingBody(source, body) {
      return source.number === body.number && source.date === body.date &&
        source.business_id === body.business_id && source.memo === body.memo &&
        JSON.stringify(source.document_ids) === JSON.stringify(body.document_ids) &&
        source.lines.length === body.lines.length &&
        source.lines.every((line, index) => {
          const sent = body.lines[index];
          return line.account === sent.account &&
            (line.debit || "") === (sent.debit || "") &&
            (line.credit || "") === (sent.credit || "");
        });
    }

    function restoreUpdate(entry) {
      let message;
      if (entry.conflict) {
        showWorkingCopy(entry.local || entry.body);
        beginConflict(entry, voucher);
        return;
      }
      if (entry.action) {
        holdState(entry);
        return;
      }
      if (voucher.revision === entry.expected) {
        message = "服务器仍为修订 " + entry.expected + "。当前显示上次请求的内容，确认后会尝试保存。";
      } else if (voucher.revision === entry.expected + 1 &&
          voucher.status === (entry.formal ? "ready" : "draft") && matchesPendingBody(voucher, entry.body)) {
        message = "服务器修订 " + voucher.revision + " 与上次请求一致。请核对当前内容后确认保存结果。";
      } else {
        message = "服务器修订 " + voucher.revision + " 与上次请求不匹配。当前显示上次请求的内容，确认时将检查修订冲突。";
      }
      holdForConfirmation({ kind: "update", body: entry.body, expected: entry.expected, formal: entry.formal === true }, (entry.formal ? "正式写入结果待确认。" : "保存结果待确认。") + message);
    }

    // -------------------------------------------------- 保存

    function handleWriteError(error, kind, frozen) {
      if (error instanceof RequestError && error.status === 409) {
        if (error.code === "voucher_conflict") {
          if (kind === "update" && error.field === "revision") {
            beginConflict(frozen, error.current, error.params?.current);
            return;
          }
          blocked = true;
          pending = null;
          drop(kind === "create" ? CREATE_KEY : updateKey(voucher.id));
          setNotice("error", "凭证已在服务器上更新（修订冲突）。当前录入内容已保留，请返回凭证列表重新打开后再编辑。");
          return;
        }
        if (["voucher_discarded", "voucher_locked", "task_locked"].includes(error.code)) {
          blocked = true;
          pending = null;
          drop(kind === "create" ? CREATE_KEY : updateKey(voucher.id));
          setNotice("error", "凭证状态已变化，无法继续保存。请返回凭证列表重新打开。");
          return;
        }
      }
      if (error instanceof RequestError && error.status === 400) {
        pending = null;
        drop(kind === "create" ? CREATE_KEY : updateKey(voucher.id));
        const fields = error.fields
          ? Object.fromEntries(Object.entries(error.fields).map(([name, detail]) => [name, detail && detail.message]))
          : (error.field ? { [error.field]: "输入有误" } : {});
        showErrors(fields);
        setNotice("error", "保存失败，服务器拒绝了部分内容。已保留你的录入，请修正后再保存。");
        return;
      }
      if (error instanceof RequestError && (error.status === 401 || error.status === 403)) {
        holdForConfirmation(frozen, "登录状态或权限已变化。当前显示上次请求的内容，请重新登录后确认。");
        return;
      }
      if (error instanceof RequestError && [404, 413].includes(error.status)) {
        pending = null;
        drop(kind === "create" ? CREATE_KEY : updateKey(voucher.id));
        setNotice("error", error.status === 413
          ? "保存失败，单次请求内容过大。请缩减本次录入内容后重试，现有录入已保留。"
          : "保存失败。请核对凭证访问权限，当前录入已保留。");
        return;
      }
      holdForConfirmation(frozen, frozen.formal ?
        "正式写入结果待确认。当前显示上次请求的内容，请核对后确认。" : undefined);
    }

    async function create(body, key) {
      const requestKey = key || newKey();
      if (!store(CREATE_KEY, { actor, key: requestKey, body })) {
        setNotice("error", "无法在本标签页保存本次保存请求。请检查浏览器会话存储后重试。");
        refresh();
        return;
      }
      saving = true;
      notice = null;
      setControls();
      try {
        const { data, status } = await request(collection, {
          method: "POST",
          headers: jsonHeaders(),
          body: JSON.stringify({ ...body, request_key: requestKey, ready: false }),
        });
        if ((status !== 201 && status !== 200) || !data || !data.voucher || !isUuid(data.voucher.id)) {
          throw new Error("Invalid create receipt");
        }
        drop(CREATE_KEY);
        if (autoSave) drop(bufferKey());
        pending = null;
        blocked = false;
        invalidateCapacity();
        adopt(data.voucher);
        history.replaceState(null, "", editorUrl(data.voucher.id));
        setNotice("success", status === 201 ? "草稿已保存。" : "草稿已保存（同一请求的重放回执）。");
      } catch (error) {
        handleWriteError(error, "create", { kind: "create", body, key: requestKey });
      } finally {
        saving = false;
        setControls();
        refresh();
      }
    }

    async function update(body, { replay = false, expected = null, formal = false } = {}) {
      if (!voucher) return;
      const revision = expected === null ? voucher.revision : expected;
      const frozen = { kind: "update", body, expected: revision, formal };
      if (!store(updateKey(voucher.id), { actor, ...frozen })) {
        setNotice("error", "无法在本标签页保存本次保存请求。请检查浏览器会话存储后重试。");
        refresh();
        return;
      }
      saving = true;
      notice = null;
      setControls();
      try {
        const { data } = await request(voucherUrl(voucher.id), {
          method: "PATCH",
          headers: jsonHeaders(),
          body: JSON.stringify({ ...body, expected_revision: revision, replay, ready: formal }),
        });
        if (!validVersion(data?.voucher) || data.voucher.status !== (formal ? "ready" : "draft")) {
          throw new Error("Invalid update receipt");
        }
        drop(updateKey(voucher.id));
        if (autoSave) drop(bufferKey());
        pending = null;
        invalidateCapacity();
        adopt(data.voucher);
        setNotice("success", replay ? "已确认上次保存结果。" : formal ? "正式凭证已保存。" : "草稿已保存。");
      } catch (error) {
        handleWriteError(error, "update", frozen);
      } finally {
        saving = false;
        setControls();
        refresh();
      }
    }

    // -------------------------------------------------- P03 正式凭证与 P09 恢复

    function validVersion(source) {
      return source?.id === voucher?.id && isUuid(source?.id) && isCount(source.revision) &&
        ["ready", "draft"].includes(source.status) && Array.isArray(source.document_ids) && Array.isArray(source.lines);
    }

    function confirmOperation(title, message, run) {
      clearTimeout(autoTimer);
      operation = run;
      byId("operation-title").textContent = title;
      byId("operation-text").textContent = message;
      const confirm = byId("operation-confirm");
      confirm.textContent = "确认" + title;
      confirm.dataset.intent = title === stateNames.discard ? "danger" : title === stateNames.reopen ? "warning" : "";
      byId("operation").showModal();
    }

    byId("operation-cancel").onclick = () => {
      byId("operation").close();
      scheduleDraft();
    };
    byId("operation-confirm").onclick = () => {
      const run = operation;
      operation = null;
      byId("operation").close();
      if (run) run();
    };

    function editableReady() {
      editingReady = voucher.status === "ready";
      readonly = false;
      renderStatus();
      setControls();
    }

    byId("edit-ready").onclick = () => {
      if (readonly && ready && voucher?.status === "ready" && !saving && !pending && !blocked) editableReady();
    };
    byId("cancel-ready").onclick = () => {
      if (!isDirty()) adopt(voucher);
      else confirmOperation("取消编辑", "本次未保存的正式凭证修改将丢弃。", () => adopt(voucher));
    };

    byId("submit-ready").onclick = () => {
      if (!voucher || saving || blocked || pending || readonly) return;
      const { body, errors } = collectDraft();
      for (const [field, label] of [["number", "凭证编号"], ["date", "日期"],
        ["memo", "摘要"], ["business_id", "经济业务"]]) {
        if (!body[field]) errors[field] ||= "请填写" + label + "。";
      }
      if (body.lines.length < 2 || body.lines.some((line) => !line.account || !(line.debit || line.credit))) {
        errors.lines ||= "正式凭证至少需要两条填写科目和金额的分录。";
      }
      if (byId("balance").dataset.state === "unbalanced") errors.lines ||= "借贷合计必须相等。";
      showErrors(errors);
      if (Object.keys(errors).length) {
        setNotice("error", "存在需要修正的录入内容，尚未提交正式凭证。");
        refresh();
        return;
      }
      setNotice("", "");
      updateSaveState();
      const title = editingReady ? "保存正式修改" : "提交正式凭证";
      confirmOperation(title, body.number + " · " + body.memo + "。借方 " +
        byId("total-debit").textContent + " 元，贷方 " + byId("total-credit").textContent +
        " 元。确认后将按正式凭证计入账簿。", () => update(body, { formal: true }));
    };

    function holdState(entry) {
      pending = { ...entry, message: stateNames[entry.action] +
        "结果待确认。当前显示上次操作时的本机内容，请先核对服务器结果。" };
      showWorkingCopy(entry.local || entry.body);
    }

    async function changeState(entry, verifyFirst = false) {
      if (saving || blocked) return;
      const { action, expected } = entry;
      const label = stateNames[action];
      if (!store(updateKey(voucher.id), { actor, ...entry })) {
        setNotice("error", "无法保留本标签页的操作请求，请检查浏览器存储。");
        refresh();
        return;
      }
      saving = true;
      setControls();
      try {
        if (verifyFirst) {
          let current;
          try {
            ({ data: current } = await request(voucherUrl(voucher.id)));
            if (!validVersion(current)) throw new Error("Invalid voucher readback");
          } catch (error) {
            if (action !== "discard" || error.status !== 404) throw error;
          }
          const { data: list } = await request(collection + "?page=1&page_size=1");
          if (!Array.isArray(list?.items)) throw new Error("Invalid collection readback");
          if (current && (current.revision !== expected || current.status !== entry.originalStatus)) {
            if (action === "reopen" && current.status === "draft" && current.revision === expected + 1 &&
                matchesPendingBody(current, entry.body)) {
              drop(updateKey(voucher.id));
              pending = null;
              invalidateCapacity();
              adopt(current);
              setNotice("success", "已核对服务器当前状态，凭证为草稿。");
            } else {
              beginConflict(entry, current);
            }
            return;
          }
        }
        const { data } = await request(voucherUrl(voucher.id) + action + "/", {
          method: "POST", headers: jsonHeaders(), body: JSON.stringify({ expected_revision: expected }),
        });
        if (action === "discard") {
          if (data?.id !== voucher.id || typeof data.deleted !== "boolean") throw new Error("Invalid discard receipt");
          invalidateCapacity();
          drop(updateKey(voucher.id));
          try {
            sessionStorage.setItem("accounting-ui.voucher-discard-result." + bookId + "." + actor,
              data.deleted ? "deleted" : "absent");
          } catch { /* Navigation still refreshes the authoritative list. */ }
          allowLeave = true;
          location.assign(listDestination);
          return;
        }
        if (!validVersion(data?.voucher) || data.voucher.status !== "draft") throw new Error("Invalid reopen receipt");
        drop(updateKey(voucher.id));
        if (autoSave) drop(bufferKey());
        pending = null;
        invalidateCapacity();
        adopt(data.voucher);
        setNotice("success", data.already_draft ? "服务器凭证当前为草稿。" : "凭证已退回草稿。");
      } catch (error) {
        if (error.status === 409 && ["voucher_conflict", "voucher_locked"].includes(error.code)) {
          beginConflict(entry, error.current, error.params?.current);
        } else if (!verifyFirst && [400, 401, 403, 404, 413].includes(error.status)) {
          drop(updateKey(voucher.id));
          pending = null;
          setNotice("error", label + "失败。请核对权限、凭证状态及修订后重试。");
        } else {
          holdState(entry);
        }
      } finally {
        saving = false;
        setControls();
        refresh();
      }
    }

    for (const [action, message] of [
      ["reopen", "退回后将移出账簿核算，现有分录保留为可编辑草稿。"],
      ["discard", "废弃后将移除该草稿及分录，旧请求不能恢复该草稿。"],
    ]) {
      byId(action).onclick = () => {
        if (!voucher || saving || blocked || pending || editingReady) return;
        if (action === "reopen" ? voucher.status !== "ready" : voucher.status !== "draft") return;
        const entry = {
          action, expected: voucher.revision, originalStatus: voucher.status, body: voucher, local: workingCopy(),
        };
        confirmOperation(stateNames[action], (voucher.number || "未编号凭证") + " · 修订 " +
          voucher.revision + "。" + message + (isDirty() ? "当前未保存的修改也将丢弃。" : ""),
        () => changeState(entry));
      };
    }

    function beginConflict(entry, current, reportedRevision) {
      pending = null;
      blocked = true;
      const local = entry.local || workingCopy();
      const minimumRevision = Math.max(voucher.revision, entry.minimumRevision || 0,
        validVersion(current) ? current.revision : 0, isCount(reportedRevision) ? reportedRevision : 0);
      const saved = { ...entry, local, minimumRevision, conflict: true };
      conflict = { entry: saved, current: null };
      store(updateKey(voucher.id), { actor, ...saved });
      setNotice("error", "凭证已在服务器上更新（修订冲突）。当前录入内容已保留，请比较版本后选择下一步。");
      setControls();
    }

    function renderComparison(message = "") {
      const { entry, current, reading } = conflict;
      byId("comparison-note").textContent = "本机基于修订 " + entry.expected + "。"
        + (current ? "服务器最新修订 " + current.revision + " · "
          + (current.status === "ready" ? "正式凭证" : "草稿") + " · " + shortStamp(current.updated_at)
          : "") + message;
      byId("reload-comparison").hidden = Boolean(current) || Boolean(reading);
      byId("use-server").disabled = !current;
      byId("keep-local").disabled = !current || Boolean(entry.action);
      const rows = current ? window.VoucherDifference.compare(entry.local, current, (id) => {
        if (!id) return "—";
        return businesses.find((row) => row.id === id)?.number || id;
      }, parseAmount) : [];
      byId("differences").replaceChildren(...rows.map(([label, local, server]) => {
        const tr = document.createElement("tr");
        tr.dataset.change = String(local !== server);
        for (const [tag, value] of [["th", label], ["td", local], ["td", server]]) {
          const cell = document.createElement(tag);
          if (tag === "th") cell.scope = "row";
          cell.textContent = value;
          tr.append(cell);
        }
        return tr;
      }));
    }

    const comparisonDialog = byId("comparison");

    async function loadComparison(choice) {
      const active = conflict;
      if (!active || (choice && (!active.current || (choice === "local" && active.entry.action)))) return;
      const compared = active.current;
      const reading = Symbol();
      active.reading = reading;
      active.current = null;
      renderComparison("正在读取服务器最新版本…");
      const stillOpen = () => conflict === active && active.reading === reading && comparisonDialog.open;
      let data;
      try {
        ({ data } = await request(voucherUrl(voucher.id)));
        if (!validVersion(data) || data.revision < active.entry.minimumRevision) {
          throw new Error("Invalid comparison readback");
        }
      } catch (error) {
        if (!stillOpen()) return;
        active.reading = null;
        renderComparison(describe(error, "服务器最新版本") + "本机内容已保留，写入仍锁定。");
        return;
      }
      if (!stillOpen()) return;
      active.reading = null;
      active.current = data;
      active.entry.minimumRevision = data.revision;
      store(updateKey(voucher.id), { actor, ...active.entry });
      if (choice && data.revision === compared.revision) resolveConflict(choice === "local");
      else renderComparison(choice ? "。服务器再次更新，请核对后重新选择。" : "");
    }

    byId("open-comparison").onclick = () => {
      if (!conflict) return;
      comparisonDialog.showModal();
      loadComparison();
    };
    byId("reload-comparison").onclick = () => loadComparison();
    byId("close-comparison").onclick = () => comparisonDialog.close();

    function resolveConflict(keep) {
      const { entry, current } = conflict;
      drop(updateKey(voucher.id));
      conflict = null;
      blocked = false;
      if (autoSave) drop(bufferKey());
      comparisonDialog.close();
      adopt(current);
      if (keep) {
        showWorkingCopy(entry.local);
        editableReady();
        setNotice("info", "本机内容已放回编辑器。请逐项核对，再明确选择保存或提交。");
      } else {
        setNotice("info", "已采用服务器版本。");
      }
      refresh();
    }
    byId("use-server").onclick = () => loadComparison("server");
    byId("keep-local").onclick = () => loadComparison("local");


    // The explicit button keeps its native keyboard activation. Form submission
    // (including implicit Enter from an input or IME) never writes a draft.
    form.addEventListener("submit", (event) => event.preventDefault());
    const bufferKey = () => "accounting-ui.student-buffer." + bookId + "." + (voucher?.id || "new");

    function saveDraft() {
      clearTimeout(autoTimer);
      if (taskLocked || saving || blocked || readonly || editingReady || pending || !ready || !isDirty()) return;
      const { body, errors } = collectDraft();
      if (Object.keys(errors).length) {
        showErrors(errors);
        setNotice("error", "存在需要修正的录入内容，尚未提交。");
        refresh();
        return;
      }
      showErrors({});
      if (voucher) update(body);
      else create(body);
    }

    function scheduleDraft() {
      if (!autoSave || taskLocked || !ready || saving || blocked || pending || readonly || editingReady) return;
      clearTimeout(autoTimer);
      if (!isDirty()) {
        drop(bufferKey());
        return;
      }
      store(bufferKey(), {actor, expected: voucher?.revision ?? null, local: workingCopy()});
      autoTimer = setTimeout(saveDraft, 700);
    }

    byId("save").addEventListener("click", saveDraft);
    form.addEventListener("input", scheduleDraft);
    form.addEventListener("change", scheduleDraft);
    form.addEventListener("click", event => {
      if (event.target.closest("#au-add, .au-remove")) scheduleDraft();
    });

    byId("retry-save").addEventListener("click", () => {
      if (!pending || saving || blocked) return;
      if (pending.kind === "create") create(pending.body, pending.key);
      else if (pending.action) changeState(pending, true);
      else update(pending.body, { replay: true, expected: pending.expected, formal: pending.formal });
    });

    byId("add").addEventListener("click", () => {
      if (fieldsLocked() || readRows().length >= MAX_ROWS) return;
      const row = createRow();
      row.querySelector("select").focus();
      refresh();
    });

    for (const input of [numberInput, dateInput, memoInput]) {
      input.addEventListener("input", () => {
        notice = null;
        refresh();
      });
      input.addEventListener("change", () => {
        notice = null;
        refresh();
      });
    }

    businessSelect.addEventListener("change", () => {
      notice = null;
      const eligible = new Set(documents.filter((row) => row.business_id === businessSelect.value).map((row) => row.id));
      const retained = documentIds.filter((id) => eligible.has(id));
      if (retained.length < documentIds.length) {
        documentIds = retained;
        setNotice("info", "已切换经济业务，已清除原业务的单据引用。");
      }
      renderBusiness();
      refresh();
    });

    // 离开未保存内容的页面时提示；页面内链接先确认再放行。
    const needsLeaveConfirmation = () => saving || Boolean(pending) || Boolean(conflict) || isDirty();
    window.addEventListener("beforeunload", (event) => {
      if (allowLeave || !needsLeaveConfirmation()) return;
      event.preventDefault();
      event.returnValue = "";
    });
    document.addEventListener("click", (event) => {
      const link = event.target.closest ? event.target.closest("a[href]") : null;
      if (!link || allowLeave || !needsLeaveConfirmation()) return;
      if (link.closest("#au-attachment-dialog")) return;
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) return;
      const message = pending || saving
        ? "保存结果仍待确认。可在本标签页重新打开此录入页确认。确定离开吗？"
        : conflict ? "修订冲突尚未解决，当前有未保存的内容。可在本标签页重新打开此凭证核对。确定离开吗？"
        : "当前凭证有未保存的修改，离开将丢失这些内容。确定离开吗？";
      if (!window.confirm(message)) {
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      allowLeave = true;
    });

    // -------------------------------------------------- 初始化

    // The authorized book detail carries the whole-book formal voucher count.
    // A failed read leaves the dimension unknown instead of showing a zero.
    function readCapacity() {
      fillBookBar().then(data => {
        if (!capacity || capacityStale) return;
        const value = data?.counts?.vouchers?.ready;
        if (data?.id === bookId && isCount(value)) {
          capacity.publish("observed", {value, source: "book", basis: "book", title: data.title,
            at: new Date().toISOString()});
        } else {
          capacity.publish("unknown", {reason: "unavailable"});
        }
      });
    }

    async function boot() {
      feedback("正在读取账套科目与业务…", "info");
      tabId = await identifyTab();
      readCapacity();
      try {
        const { data: context } = await request(contextUrl);
        accounts = Array.isArray(context.accounts) ? context.accounts : [];
        postable = new Set(accounts.filter((row) => row.postable).map((row) => row.code));
        businesses = Array.isArray(context.businesses) ? context.businesses : [];
        documents = Array.isArray(context.documents) ? context.documents : [];
        period = { start: context.period_start, end: context.period_end };
        dateInput.min = period.start || "";
        dateInput.max = period.end || "";
        businessSelect.replaceChildren(new Option("未选择", ""));
        for (const row of businesses) {
          businessSelect.append(new Option(row.number + " · " + row.description + "（" + row.amount + " 元）", row.id));
        }
      } catch (error) {
        feedback(describe(error, "账套科目与业务"), "error");
        byId("save").disabled = true;
        return;
      }
      ready = true;

      const storedUpdate = initialId ? readStored(updateKey(initialId)) : null;
      if (initialId) {
        try {
          const { data } = await request(voucherUrl(initialId));
          adopt(data);
        } catch (error) {
          if (storedUpdate?.action === "discard" && error.status === 404) {
            voucher = { ...storedUpdate.body, id: initialId, revision: storedUpdate.expected, status: "draft" };
            readonly = true;
            if (storedUpdate.conflict) restoreUpdate(storedUpdate);
            else holdState(storedUpdate);
            feedback("凭证详情不可用。可核对上次废弃结果。", "info");
            setControls();
            refresh();
            return;
          }
          feedback(describe(error, "凭证详情"), "error");
          ready = false;
          setControls();
          return;
        }
      } else {
        renderLines([]);
        savedSignature = signature();
        renderStatus();
        renderBusiness();
      }

      if (taskLocked) {
        feedback("");
        setControls();
        refresh();
        return;
      }
      if (!initialId) {
        const storedCreate = readStored(CREATE_KEY);
        if (isUuid(storedCreate?.key)) {
          holdForConfirmation({ kind: "create", body: storedCreate.body, key: storedCreate.key });
        }
      } else if (isCount(storedUpdate?.expected) &&
          (!readonly || storedUpdate.formal === true || storedUpdate.action || storedUpdate.conflict)) {
        restoreUpdate(storedUpdate);
      }
      if (autoSave && !pending && !conflict) {
        const buffered = readStored(bufferKey());
        if (buffered?.local) {
          showWorkingCopy(buffered.local);
          if (voucher && (voucher.revision !== buffered.expected || readonly)) {
            beginConflict(buffered, voucher);
          } else {
            scheduleDraft();
          }
        }
      }
      feedback("");
      setControls();
      refresh();
    }

    // A history-cached editor may show a previous session or a settled request.
    window.addEventListener("pageshow", (event) => {
      if (event.persisted) location.reload();
    });
    boot();
  }

  if (page === "voucher_list") setupList();
  else if (page === "voucher_editor") setupEditor();
})();
