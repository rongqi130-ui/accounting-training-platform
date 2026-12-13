/* G-10 shared capacity observations and notes (UI-06-I7).
 *
 * Every value rendered here comes from an authorized success receipt that the
 * caller already validated. Nothing is estimated, polled or extrapolated:
 *  - only the voucher dimension has a published limit (2,000 formal vouchers,
 *    read up to the actual query end date);
 *  - the whole-book count (`counts.vouchers.ready`, `items[].voucher_counts.ready`)
 *    is a whole-book figure, while the ledger `counts.vouchers` is cut off at the
 *    query end date, so the scope and the observed time are always printed;
 *  - other dimensions (entries, lines, accounts, depth, response, snapshot,
 *    write body) have limits but no published count, so they stay "unknown"
 *    and are never drawn as zero;
 *  - reaching the boundary is reported only by an actual successful read
 *    receipt or by a capacity rejection, never by a write receipt.
 */
window.AccountingCapacity = (() => {
  "use strict";

  const count = value => Number.isSafeInteger(value) && value >= 0;
  const date = value => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value);
  const timeFormat = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hour12: false,
  });

  // Published limits mirrored for display only. They match the service
  // constants and are never used to accept or reject an operation.
  const LIMITS = Object.freeze({
    vouchers: 2000, lines: 20000, entries: 5000,
    accounts: 2000, depth: 64, response: 8388608,
    snapshot_accounts: 4194304, snapshot_total: 8388608,
  });
  const NEAR = 1900;

  const scopeLabels = {
    vouchers: "正式凭证", lines: "凭证分录", entries: "明细行", response: "响应体",
    accounts: "科目数量", depth: "科目层级", snapshot_accounts: "科目快照", snapshot_total: "账套快照",
  };
  const units = { bytes: new Set(["response", "snapshot_accounts", "snapshot_total"]) };
  const queryAdvice = "请提前结束日期后重试。";
  const sourceAdvice = "请核对账套来源或联系管理员。";
  const basisLabels = { book: "全账套", query: "截至查询截止日" };

  const stamp = value => {
    if (typeof value !== "string" || !value) return "本次会话";
    const parsed = new Date(value);
    return Number.isFinite(parsed.getTime()) ? timeFormat.format(parsed) : "本次会话";
  };
  const isKnown = observation => Boolean(observation) && Number.isSafeInteger(observation.value) &&
    observation.value >= 0 && (observation.basis === "book" || observation.value <= LIMITS.vouchers);
  const isNear = observation => isKnown(observation) && observation.value >= NEAR;
  const isAtLimit = observation => isKnown(observation) && observation.value >= LIMITS.vouchers;

  /** Summarise one voucher observation; `state: "unknown"` carries no numbers. */
  function summarize(observation) {
    const near = isNear(observation);
    return {
      dimension: "vouchers",
      state: !isKnown(observation) ? "unknown" : near ? "near" : "ok",
      value: isKnown(observation) ? observation.value : null,
      limit: LIMITS.vouchers,
      source: observation?.source || "",
      basis: observation?.basis || "",
      end: date(observation?.end) ? observation.end : null,
      at: observation?.at || null,
    };
  }

  /** One line describing used / limit / remaining and how the figure was read. */
  function summaryLine(observation) {
    if (!isKnown(observation)) return "正式凭证容量：未取得可靠统计，暂不显示已用量。";
    const used = observation.value;
    const remaining = Math.max(0, LIMITS.vouchers - used);
    return (observation.title ? observation.title + " · " : "") + "正式凭证已使用 " + used + " 张（查询上限 " + LIMITS.vouchers + " 张，剩余 " + remaining +
      " 张）· " + (basisLabels[observation.basis] || "口径未标注") + (observation.basis === "query" ? " " + observation.end : "") + "统计 · 观察于 " + stamp(observation.at) + "。";
  }

  /** Near/at-limit note. Whole-book figures are attributed to the list statistic. */
  function statusNote(observation) {
    if (!isAtLimit(observation)) {
      return {
        level: "near",
        text: "正式凭证已使用 " + observation.value + " 张，接近上限 " + LIMITS.vouchers +
          " 张（剩余 " + (LIMITS.vouchers - observation.value) + " 张）。" +
          (observation.basis === "query" ? "本结果按截至 " + observation.end + " 的实际读取统计。"
            : "该数字来自全账套凭证统计，并非本次查询结果。"),
      };
    }
    if (observation.rejected) {
      return {
        level: "limit",
        text: "本次查询截至 " + observation.end + " 读取的正式凭证已达到上限 " + LIMITS.vouchers +
          " 张，服务端拒绝了本次读取。请提前结束日期后重试。",
      };
    }
    return {
      level: "limit",
      text: "正式凭证已" + (observation.value > LIMITS.vouchers ? "超过" : "达到") + "查询上限 " + LIMITS.vouchers + " 张。" +
        (observation.basis === "query" ? "本次查询结果按截至 " + observation.end + " 的实际读取返回，已完整显示。"
          : "该数字来自全账套凭证统计。"),
    };
  }

  const limitText = params => count(params.limit) ? params.limit + (units.bytes.has(params.scope) ? " 字节" : "") : "";

  /** Capacity rejection text with the restricted dimension and a next step. */
  function rejection(params) {
    const fallback = "本次操作超出系统处理能力，请调整查询条件或联系管理员。";
    if (!params || !Object.hasOwn(scopeLabels, params.scope)) {
      return {label: "系统容量", text: fallback};
    }
    const scope = params.scope;
    const label = scopeLabels[scope];
    const limit = limitText(params);
    const actual = count(params.actual)
      ? "，本次" + (params.truncated === true ? "至少 " : "") + params.actual + (units.bytes.has(scope) ? " 字节" : "") : "";
    const cutoff = ["vouchers", "lines"].includes(scope) && date(params.end) ? "截至 " + params.end + "，" : "";
    const advice = Object.hasOwn(LIMITS, scope)
      ? (["vouchers", "lines", "response"].includes(scope) ? queryAdvice :
        scope === "entries" ? "请缩小查询区间或选择其他末级科目后重试。" : sourceAdvice)
      : "请调整查询条件或联系管理员。";
    return {
      label,
      text: cutoff + label + "超出查询容量" + (limit ? "（上限 " + limit + actual + "）" : "") + "。" + advice,
    };
  }

  /** Read the published limit out of a capacity payload without inventing one. */
  function rejectionObservation(params) {
    const mismatch = params && params.basis && params.basis !== "query";
    return {
      source: "ledger-rejection", basis: "query", end: date(params?.end) ? params.end : null,
      value: count(params?.actual) ? params.actual : undefined, rejected: true, mismatch,
    };
  }

  function notifyWrite(bookId) {
    const actor = document.querySelector("[data-accounting-page]")?.dataset.actorScope;
    if (actor && typeof BroadcastChannel === "function") {
      const channel = new BroadcastChannel("accounting-capacity:" + actor);
      channel.postMessage(bookId);
      channel.close();
    }
  }

  function create(options) {
    const selectors = {
      summary: "[data-capacity-summary]",
      note: "[data-capacity-note]",
      grid: "[data-capacity-grid]",
      unknown: "[data-capacity-unknown]",
    };
    // `scope` is either the page root or the banner itself. Resolve it to the
    // element that owns the banner so a scope page cannot bind to a stray
    // template block outside the rendered banner.
    const given = typeof options.scope === "string"
      ? document.querySelector(options.scope) : options.scope;
    const scope = given && !given.matches?.("[data-capacity-banner]")
      ? (given.querySelector("[data-capacity-banner]") || given) : given;
    const find = key => scope ? scope.querySelector(selectors[key]) : null;
    const nodes = {
      summary: find("summary"), note: find("note"), grid: find("grid"), unknown: find("unknown"),
    };
    const node = key => nodes[key];
    const page = document.querySelector("[data-accounting-page]");
    let observedBook;
    if (page?.dataset.actorScope && typeof BroadcastChannel === "function") {
      const channel = new BroadcastChannel("accounting-capacity:" + page.dataset.actorScope);
      channel.onmessage = event => {
        // Ledger queries remain bound to their book while the summary is hidden.
        if (options.onLedgerWrite) {
          if (page.dataset.bookId && event.data === page.dataset.bookId && options.onLedgerWrite()) {
            publish("unknown", {reason: "stale"});
          }
        } else if (event.data === observedBook) {
          publish("unknown", {reason: "stale"});
        }
      };
      window.addEventListener("pagehide", () => channel.close(), {once: true});
    }

    function hide() {
      for (const key of Object.keys(selectors)) {
        const item = node(key);
        if (item) item.hidden = true;
      }
    }

    /** Show used/limit/remaining for the voucher dimension only. */
    function renderSummary(observation) {
      // Boundary: renderSummary receives a raw observation, so judge it here.
      const line = node("summary");
      const grid = node("grid");
      const summary = summarize(observation);
      if (line) {
        line.textContent = summaryLine(observation);
        line.dataset.state = summary.state;
        line.hidden = false;
        line.removeAttribute("hidden");
      }
      if (grid) {
        if (summary.state === "unknown") {
          grid.querySelectorAll("dd").forEach(field => { field.textContent = ""; });
          grid.hidden = true;
        } else {
          const remaining = Math.max(0, summary.limit - summary.value);
          const values = {used: String(summary.value), limit: String(summary.limit), remaining: String(remaining)};
          for (const [key, value] of Object.entries(values)) {
            const field = grid.querySelector('[data-capacity-field="' + key + '"]');
            if (field) field.textContent = value;
          }
          grid.hidden = false;
        }
      }
    }

    /** Show the near/at-limit note; `extra` repeats the rejection detail. */
    function renderNote(observation, extra) {
      const note = node("note");
      if (!note) return;
      if (!isNear(observation)) {
        note.hidden = true;
        note.replaceChildren();
        return;
      }
      const {level, text} = statusNote(observation);
      note.className = "au-feedback au-capacity-note au-capacity-note--" + level;
      const body = document.createElement("span");
      body.textContent = extra ? text + extra : text;
      note.replaceChildren(body);
      note.hidden = false;
    }

    // Only dimensions actually in use on this page are listed, so a page never
    // claims a limit it does not apply. A write page with no published count
    // stays listed as "未取得可靠统计" instead of borrowing the book figure.
    const DIMENSIONS = {
      vouchers: ["正式凭证", 2000, "张"],
      entries: ["明细行", 5000, "行"],
      lines: ["凭证分录", 20000, "行"],
      response: ["账簿响应体", 8388608, "字节"],
      accounts: ["科目数量", 2000, "个"],
      depth: ["科目层级", 64, "级"],
      snapshot: ["账套快照", 8388608, "字节"],
      request: ["单次写入请求", 65536, "字节"],
    };
    const STATE_TEXT = {
      observed: "已读取", unknown: "未取得可靠统计", boundary: "已到达上限", exceeded: "本次被拒绝",
    };

    function renderUnknown(observation, payload) {
      const note = node("unknown");
      if (!note) return;
      const used = new Set(options.service?.dimensions || []);
      const rows = [];
      for (const [key, [label, limit, unit]] of Object.entries(DIMENSIONS)) {
        if (!used.has(key)) continue;
        let state = "unknown";
        let text = "未超过时不提供精确用量，不显示使用量或百分比";
        if (["entries", "lines"].includes(key) && count(payload[key]) && payload[key] <= limit) {
          const value = payload[key];
          state = value === limit ? "boundary" : "observed";
          text = "本次查询已使用 " + value + " 行 · 剩余 " + (limit - value) + " 行" +
            (key === "lines" && date(payload.end) ? " · 截至 " + payload.end : "") + " · 观察于 " + stamp(payload.at);
        }
        if (key === "vouchers") {
          if (isKnown(observation)) {
            state = observation.rejected ? "exceeded" : isAtLimit(observation) ? "boundary" : "observed";
            text = "上述已使用为 " + (observation.basis === "query" ? "截至查询截止日" : "全账套") + "统计";
          } else {
            state = "unknown";
            text = payload.reason === "pending" ? "正在读取" : "本次未返回可核对的凭证数";
          }
        }
        rows.push([label, limit + " " + unit, STATE_TEXT[state] + (text ? " · " + text : "")]);
      }
      const comment = options.service?.note || "";
      if (!rows.length && !comment) {
        note.hidden = true;
        note.replaceChildren();
        return;
      }
      note.replaceChildren();
      if (rows.length) {
        const list = document.createElement("ul");
        list.className = "au-capacity-dimensions";
        for (const [label, limit, status] of rows) {
          const item = document.createElement("li");
          item.textContent = label + "：上限 " + limit + " · " + status;
          list.append(item);
        }
        note.append(list);
      }
      if (comment) {
        const line = document.createElement("p");
        line.textContent = comment;
        note.append(line);
      }
      note.hidden = false;
    }

    /**
     * Publish a voucher dimension for one page.
     * `state` is `observed` when a usable receipt exists, otherwise `unknown`
     * with a `reason` of `unsupported`, `unavailable` or `pending`.
     */
    function publish(state, payload = {}) {
      const observation = state === "observed" && isKnown(payload) ? {...payload} : null;
      observedBook = payload.bookId || (state === "observed" ? page?.dataset.bookId : null);
      renderSummary(observation);
      renderNote(observation, payload.extra);
      renderUnknown(observation, payload);
      if (payload.reason === "stale" && nodes.summary) nodes.summary.textContent += " 凭证已更新，可刷新或重新查询。";
    }

    return {hide, publish, renderNote, renderSummary};
  }

  function snapshotMessage(params) {
    if (params && Object.hasOwn(scopeLabels, params.scope)) return rejection(params).text;
    return "账套快照超出可读取容量。请核对账套来源或联系管理员。";
  }

  return {notifyWrite, snapshotMessage, LIMITS, summarize, summaryLine, statusNote, rejection, rejectionObservation, create};
})();
