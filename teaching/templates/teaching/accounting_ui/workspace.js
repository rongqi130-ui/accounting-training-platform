(() => {
  "use strict";

  const root = document.querySelector("[data-accounting-page]");
  const byId = id => document.getElementById("au-" + id);
  const collection = root.dataset.collection;
  const zeroUuid = "00000000-0000-0000-0000-000000000000";
  const uuid = value => typeof value === "string" && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(value);
  const count = value => Number.isSafeInteger(value) && value >= 0;
  const positive = value => count(value) && value > 0;
  const overviewUrl = id => root.dataset.overviewPattern.replace(zeroUuid, id);
  const resourceUrl = (pattern, id) => pattern.replace(/0\/$/, id + "/");
  const journalKey = "accounting-ui.initialize";
  const actor = root.dataset.actorScope;
  const dateTime = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai", dateStyle: "medium", timeStyle: "short",
  });

  function timestamp(value) {
    const date = typeof value === "string" ? new Date(value) : null;
    return date && Number.isFinite(date.getTime()) ? dateTime.format(date) : "—";
  }

  function periodText(period) {
    return period ? period.start + " 至 " + period.end : "期间不可用";
  }

  function feedback(text, level = "") {
    const box = byId("feedback");
    box.className = "au-feedback" + (level ? " au-" + level : "");
    box.textContent = text;
    box.hidden = !text;
  }

  class BookRequestError extends Error {
    constructor(status, detail) {
      super(detail?.code || "Unexpected book response");
      this.status = status;
      this.code = detail?.code;
      this.publicMessage = detail?.message;
      this.params = detail?.params;
    }
  }

  async function bookRequest(url, options) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(url, {
        ...options, signal: controller.signal, credentials: "same-origin", redirect: "error", cache: "no-store",
      });
      const type = response.headers.get("Content-Type") || "";
      if (!type.toLowerCase().startsWith("application/json")) throw new BookRequestError(response.status);
      const data = await response.json();
      if (!response.ok) throw new BookRequestError(response.status, data?.error);
      return {data, status: response.status};
    } finally {
      clearTimeout(timeout);
    }
  }

  const nullablePeriod = data => data === null || Boolean(data &&
    /^\d{4}-\d{2}-\d{2}$/.test(data.start) && /^\d{4}-\d{2}-\d{2}$/.test(data.end));
  const voucherCounts = data => Boolean(data && count(data.draft) && count(data.ready));
  const bookHeader = data => Boolean(data && uuid(data.id) && data.status === "ready" &&
    nullablePeriod(data.period) && typeof data.created_at === "string");

  function acceptList(data, page) {
    return Boolean(data?.pagination && data.pagination.page === page &&
      count(data.pagination.total) && count(data.pagination.pages) && Array.isArray(data.items) &&
      data.items.every(item => bookHeader(item) && positive(item.resource_id) && typeof item.title === "string" &&
        (count(item.source_revision) && item.source_version_id === null ||
          item.source_revision === null && positive(item.source_version_id)) && voucherCounts(item.voucher_counts)));
  }

  function readJournal() {
    const raw = sessionStorage.getItem(journalKey);
    if (!raw) return null;
    const entry = JSON.parse(raw);
    if (entry.actor !== actor) {
      sessionStorage.removeItem(journalKey);
      return null;
    }
    const body = entry.body;
    if (!body || !positive(body.resource_id) || !uuid(body.request_key) ||
        !(count(body.draft_revision) && body.version_id === undefined ||
          body.draft_revision === undefined && positive(body.version_id)) ||
        (entry.bookId !== undefined && !uuid(entry.bookId))) throw new Error("Invalid initialization journal");
    return entry;
  }

  function showReadError(error, label) {
    if (error.status === 401 || error.status === 403) {
      feedback("会话已失效或当前身份无权访问。请重新登录后再试。", "error");
    } else if (error.status === 422 && error.code === "snapshot_capacity_exceeded") {
      feedback(window.AccountingCapacity.snapshotMessage(error.params), "error");
    } else if (error.status === 404) {
      feedback("账套不存在或无权访问。可返回账套管理。", "error");
    } else {
      feedback(label + "读取失败，请重试。", "error");
    }
  }

  // Capacity wording lives in capacity.js so every page reports the same
  // dimensions, limits and next steps for a 422.
  function capacityMessage(params) {
    return window.AccountingCapacity.rejection(params).text;
  }

  function createCapacity(onLedgerWrite) {
    return window.AccountingCapacity.create({scope: root, service: capacitySupport(), onLedgerWrite});
  }

  function ledgerQueries(clearResult) {
    let generation = 0;
    let active = false;
    function invalidate() {
      ++generation;
      active = false;
      clearResult();
    }
    const capacity = createCapacity(() => {
      if (!active) return false;
      invalidate();
      feedback("账套凭证已更新，请重新查询。", "info");
      return true;
    });
    return {
      capacity,
      begin() {
        invalidate();
        active = true;
        return generation;
      },
      invalidate,
      isCurrent: ticket => ticket === generation,
    };
  }

  // Pages whose only figure is "unknown" (editor, initialization) still state
  // the published limits so the reader is not left guessing.
  function announceUnknown(capacity) {
    if (!capacity || !capacitySupport().vouchers) return;
    capacity.publish("unknown", {reason: "unsupported"});
  }

  // The service advertises which receipt carries the voucher dimension.
  // `none` means no reliable source exists on this page, so nothing is drawn.
  function capacitySupport() {
    try {
      return JSON.parse(root.dataset.capacityService || "{}");
    } catch {
      return {};
    }
  }

  function ledgerReadError(error, label) {
    if (error.status === 422 && error.code === "ledger_capacity_exceeded") {
      feedback(capacityMessage(error.params), "error");
      return;
    }
    if (([400, 422].includes(error.status) || error.status === 500) && error.publicMessage) {
      feedback(error.publicMessage, "error");
    } else {
      showReadError(error, label);
    }
  }

  function setupList() {
    let data;
    let generation = 0;
    const current = Number(new URL(location.href).searchParams.get("page") || 1);
    let page = positive(current) && current <= 2147483647 ? current : 1;
    const filter = byId("filter");
    const rows = byId("rows");
    const capacity = createCapacity();
    let loadedAt = null;

    function render() {
      if (!data) return;
      const query = filter.value.trim().toLocaleLowerCase();
      const visible = data.items.filter(item => item.title.toLocaleLowerCase().includes(query));
      rows.replaceChildren();
      for (const item of visible) {
        const row = byId("book-row").content.cloneNode(true);
        const fields = {
          title: item.title, source: item.source_version_id === null ? "草稿 · 修订 " + item.source_revision : "正式版本",
          period: periodText(item.period), vouchers: item.voucher_counts.draft + " / " + item.voucher_counts.ready,
          created: timestamp(item.created_at), status: "已初始化",
        };
        for (const [key, value] of Object.entries(fields)) row.querySelector('[data-field="' + key + '"]').textContent = value;
        if (item.source_version_id !== null) {
          const version = row.querySelector("[data-version]");
          version.href = resourceUrl(root.dataset.resourcePattern, item.resource_id) + "#case-version-" + item.source_version_id;
          version.hidden = false;
        }
        const enter = row.querySelector("[data-enter]");
        enter.href = overviewUrl(item.id);
        enter.setAttribute("aria-label", "进入账套 " + item.title);
        rows.append(row);
      }
      const total = data.pagination.total;
      byId("count").textContent = "共 " + total + " 个账套，本页显示 " + visible.length + " 个";
      byId("table").hidden = !visible.length;
      if (!total) feedback("暂无账套。请从教学资源中心打开本人案例，选择来源进行初始化。");
      else if (!data.items.length) feedback("该页暂无账套，请返回有效页。");
      else feedback(visible.length ? "" : "本页没有匹配的案例标题。可以清空筛选或查看其他页。");
      byId("pagination").hidden = !total;
      byId("page-label").textContent = "第 " + data.pagination.page + " 页 / 共 " + data.pagination.pages + " 页";
      byId("previous").disabled = data.pagination.page <= 1;
      byId("next").disabled = data.pagination.page >= data.pagination.pages;
      byId("clear").disabled = !filter.value;
      const observation = visible.length ? bookObservation(visible[0], loadedAt) : null;
      if (observation && capacity) capacity.publish("observed", observation);
      else if (capacity) capacity.publish("unknown", {reason: "unavailable"});
    }

    async function load(requested) {
      const ticket = ++generation;
      page = requested;
      data = null;
      loadedAt = null;
      rows.replaceChildren();
      byId("count").textContent = "";
      byId("table").hidden = byId("pagination").hidden = byId("retry").hidden = true;
      filter.disabled = byId("clear").disabled = true;
      capacity?.publish("unknown", {reason: "pending"});
      feedback("正在读取账套…", "info");
      const url = new URL(location.href);
      if (page === 1) url.searchParams.delete("page");
      else url.searchParams.set("page", page);
      history.replaceState(null, "", url);
      try {
        const {data: result, status} = await bookRequest(collection + "?page=" + requested + "&page_size=20");
        if (ticket !== generation) return;
        if (status !== 200 || !acceptList(result, requested)) throw new Error("Invalid book list");
        if (result.pagination.pages && requested > result.pagination.pages) {
          return load(result.pagination.pages);
        }
        data = result;
        loadedAt = new Date().toISOString();
        filter.disabled = false;
        render();
      } catch (error) {
        if (ticket !== generation) return;
        showReadError(error, "账套列表");
        byId("retry").hidden = false;
      }
    }

    filter.addEventListener("input", render);
    byId("clear").addEventListener("click", () => {
      filter.value = "";
      render();
      filter.focus();
    });
    byId("previous").addEventListener("click", () => load(page - 1));
    byId("next").addEventListener("click", () => load(page + 1));
    byId("retry").addEventListener("click", () => load(page));
    load(page);
  }

  // Whole-book formal voucher count from an authorized list or detail receipt.
  // It describes the book, not the current query, and the note says so.
  function bookObservation(data, at) {
    // Detail payloads nest the counts under `counts`; list rows carry
    // `voucher_counts` at the top level, so accept both shapes.
    const counts = data?.counts?.vouchers || data?.voucher_counts;
    if (!voucherCounts(counts)) return null;
    return {value: counts.ready, source: "book", basis: "book", title: data.title, bookId: data.id, at};
  }

  function setupOverview() {
    const capacity = createCapacity();
    async function load() {
      byId("overview").hidden = byId("retry").hidden = true;
      feedback("正在读取账套概览…", "info");
      // A failed read must not leave the previous capacity figures on screen.
      capacity?.publish("unknown", {reason: "unavailable"});
      try {
        const {data, status} = await bookRequest(root.dataset.detail);
        if (status !== 200 || !bookHeader(data) || data.id !== root.dataset.bookId ||
            !positive(data.resource_id) || typeof data.title !== "string" || !data.company ||
            !["accounts", "businesses", "documents"].every(key => count(data.counts?.[key])) ||
            !voucherCounts(data.counts.vouchers)) throw new Error("Invalid book detail");
        byId("company").textContent = data.company.name || "企业名称未提供";
        byId("period").textContent = periodText(data.period);
        byId("book-status").textContent = "已初始化";
        byId("created").textContent = timestamp(data.created_at);
        byId("source").textContent = data.title;
        byId("source").href = resourceUrl(root.dataset.resourcePattern, data.resource_id);
        for (const key of ["accounts", "businesses", "documents"]) byId(key).textContent = data.counts[key];
        for (const key of ["draft", "ready"]) byId(key).textContent = data.counts.vouchers[key];
        const observation = bookObservation(data, new Date().toISOString());
        if (observation) capacity?.publish("observed", observation);
        else capacity?.publish("unknown", {reason: "unavailable"});
        feedback("");
        byId("overview").hidden = false;
      } catch (error) {
        showReadError(error, "账套概览");
        byId("retry").hidden = false;
      }
    }

    byId("retry").addEventListener("click", load);
    load();
  }

  function setupInitialization() {
    const resourceId = Number(root.dataset.resourceId);
    const sources = JSON.parse(byId("source-options").textContent);
    const form = byId("initialize");
    const choices = byId("source-fields");
    const confirmation = byId("confirm");
    const start = byId("start");
    const retry = byId("retry-init");
    const existing = byId("existing");
    const completion = byId("completion");
    let entry;
    let known = null;
    let busy = false;
    let blocked = false;

    const picked = () => sources[form.querySelector('input[name="source"]:checked')?.value];
    const activeSource = () => {
      if (!entry) return picked();
      return sources.find(source => Number(source.value) === entry.body[source.field]);
    };

    function render() {
      const source = activeSource();
      const foreignIntent = entry && entry.body.resource_id !== resourceId;
      const pending = entry && !entry.bookId;
      const locked = blocked || busy || Boolean(entry) || !source;
      choices.disabled = confirmation.disabled = locked;
      start.disabled = locked || known === null || !confirmation.checked;
      start.textContent = busy ? "正在初始化…" : "初始化账套";
      retry.hidden = !pending || foreignIntent;
      retry.disabled = busy;
      byId("pending-note").hidden = !pending;
      byId("resume").hidden = !(foreignIntent && pending);
      if (!byId("resume").hidden) {
        byId("resume-link").href = resourceUrl(root.dataset.initializePattern, entry.body.resource_id);
      }
      completion.hidden = !entry?.bookId || foreignIntent;
      if (!completion.hidden) {
        byId("enter-created").href = overviewUrl(entry.bookId);
        byId("another").hidden = !sources.length;
      }
      byId("selected").textContent = foreignIntent ? "—" : source?.label || (entry ? "原提交选择" : "—");
      byId("company").textContent = !foreignIntent && source?.company || "企业名称未提供";
      byId("period").textContent = !foreignIntent && source?.period || "期间不可用";
      existing.replaceChildren();
      existing.hidden = Boolean(entry);
      if (entry || !source) {
        existing.hidden = true;
        return;
      }
      if (known === null) {
        existing.textContent = "正在检查账套列表首页…";
        return;
      }
      if (known === false) {
        existing.textContent = "暂时无法读取已有账套。可返回账套管理查看，或确认创建独立账套。";
        return;
      }
      const matches = known.filter(item => item.resource_id === resourceId &&
        item[source.field === "version_id" ? "source_version_id" : "source_revision"] === Number(source.value));
      existing.textContent = matches.length ?
        "账套列表首页有与所选快照匹配的账套，可继续使用：" : "在账套列表首页未找到与所选快照匹配的账套。";
      for (const item of matches) {
        const link = document.createElement("a");
        link.className = "wb-button";
        link.href = overviewUrl(item.id);
        link.textContent = "进入已有账套 · " + timestamp(item.created_at);
        existing.append(link);
      }
    }

    function persist(next) {
      // Store before sending. A failed browser storage operation must never
      // allow a write whose key cannot be recovered across a refresh.
      if (next) sessionStorage.setItem(journalKey, JSON.stringify(next));
      else sessionStorage.removeItem(journalKey);
      entry = next;
    }

    function pendingFeedback() {
      feedback("初始化结果待确认。请在本标签页确认原请求结果，避免另建账套。", "pending");
    }

    async function send() {
      if (busy || !entry || entry.bookId || entry.body.resource_id !== resourceId) return;
      busy = true;
      feedback("正在确认初始化结果，请稍候…", "info");
      render();
      try {
        const {data, status} = await bookRequest(collection, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": form.elements.csrfmiddlewaretoken.value },
          body: JSON.stringify(entry.body),
        });
        if (![200, 201].includes(status) || !bookHeader(data?.book) || data.replayed !== (status === 200)) {
          throw new Error("Invalid initialization receipt");
        }
        const receipt = {...entry, bookId: data.book.id};
        try {
          persist(receipt);
        } catch {
          // The original key is still present if the receipt cannot be stored.
          // The authorized returned ID remains available for this visit.
          entry = receipt;
        }
        feedback("账套已初始化。可以进入账套概览或返回账套管理。", "success");
      } catch (error) {
        if (error.code === "book_source_changed" || error.code === "book_request_conflict" ||
            [400, 413, 415, 422].includes(error.status) && error.code) {
          try {
            persist(null);
          } catch {
            pendingFeedback();
            return;
          }
          confirmation.checked = false;
          if (error.code === "book_source_changed") {
            blocked = true;
            feedback("来源已更新或归档。请返回案例详情，重新选择可用快照。", "error");
          } else if (error.code === "book_request_conflict") {
            blocked = true;
            feedback("原请求与所选来源不一致。请在账套管理核对已建账套，再重新选择来源。", "error");
          } else if (error.status === 422) {
            feedback(window.AccountingCapacity
              ? window.AccountingCapacity.rejection(error.params).text + "来源快照需在案例详情中核对后重新选择。"
              : "初始化失败。案例快照超出可读取容量，请回案例详情检查来源后再试。", "error");
          } else {
            feedback("初始化失败。请确认快照包含完整、有效的会计内容，再选择来源重试。", "error");
          }
        } else if (error.status === 401 || error.status === 403) {
          feedback("初始化结果待确认。请检查登录状态，刷新本页后继续确认原请求。", "pending");
        } else {
          pendingFeedback();
        }
      } finally {
        busy = false;
        render();
      }
    }

    form.addEventListener("submit", event => {
      event.preventDefault();
      const source = picked();
      if (busy || blocked || entry || !source || !confirmation.checked) return;
      try {
        const sourceValue = Number(source.value);
        if (!positive(resourceId) || !count(sourceValue)) throw new Error("Invalid source option");
        const body = {resource_id: resourceId, request_key: newRequestKey(), [source.field]: sourceValue};
        persist({actor, body});
      } catch {
        feedback("无法保存本次初始化确认信息。请检查浏览器的会话存储后重试。", "error");
        return;
      }
      send();
    });

    function newRequestKey() {
      if (crypto.randomUUID) return crypto.randomUUID();
      const bytes = crypto.getRandomValues(new Uint8Array(16));
      bytes[6] = bytes[6] & 15 | 64;
      bytes[8] = bytes[8] & 63 | 128;
      const hex = Array.from(bytes, value => value.toString(16).padStart(2, "0")).join("");
      return hex.replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, "$1-$2-$3-$4-$5");
    }

    function lookupExisting() {
      bookRequest(collection + "?page=1&page_size=20").then(({data, status}) => {
        known = status === 200 && acceptList(data, 1) ? data.items : false;
        render();
      }).catch(() => {
        known = false;
        render();
      });
    }

    choices.addEventListener("change", () => {
      confirmation.checked = false;
      render();
    });
    confirmation.addEventListener("change", render);
    retry.addEventListener("click", send);
    byId("another").addEventListener("click", () => {
      try {
        persist(null);
        confirmation.checked = false;
        render();
        feedback("请选择快照并确认创建新的独立账套。");
        lookupExisting();
        choices.querySelector("input:checked")?.focus();
      } catch {
        feedback("无法保存新的初始化确认信息。请检查浏览器的会话存储。", "error");
      }
    });

    try {
      entry = readJournal();
      if (entry?.bookId && entry.body.resource_id !== resourceId) persist(null);
    } catch {
      blocked = true;
      feedback("无法读取本标签页的初始化记录。请检查会话存储或先到账套管理核对已有账套。", "error");
    }
    if (entry?.bookId) feedback("账套已初始化，可以进入账套概览。", "success");
    else if (entry) pendingFeedback();
    render();
    lookupExisting();
  }

  window.addEventListener("pageshow", event => {
    if (event.persisted) location.reload();
  });
  if (root.dataset.accountingPage === "account_ledger") {
    window.AccountingLedgerPage.start({
      byId, bookRequest, feedback, ledgerReadError, periodText, uuid,
      ledgerQueries,
    });
  } else if (root.dataset.accountingPage === "book_ledger") {
    window.AccountingBookLedgerPage.start({
      byId, bookRequest, feedback, ledgerReadError, periodText,
      ledgerQueries,
    });
  } else if (root.dataset.accountingPage === "initialize") {
    announceUnknown(createCapacity());
    setupInitialization();
  } else {
    try {
      readJournal();
    } catch {
      // Storage is optional for read-only pages.
    }
    if (root.dataset.accountingPage === "index") setupList();
    else setupOverview();
  }
})();
