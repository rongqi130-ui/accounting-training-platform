/* P06 presents the authorized ledger receipt. Only pagination is computed here. */
window.AccountingLedgerPage = (() => {
  "use strict";

  const queryFields = ["account_code", "start_date", "end_date"];
  const pageSizes = [20, 50, 100];
  const directions = { debit: "借", credit: "贷", balanced: "平" };
  const zeroUuid = "00000000-0000-0000-0000-000000000000";
  const date = value => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value);
  const money = value => typeof value === "string" && /^\d+\.\d{2}$/.test(value);
  const count = value => Number.isSafeInteger(value) && value >= 0;
  const balance = value => Boolean(value && Object.hasOwn(directions, value.side) && money(value.amount));
  const balanceText = value => directions[value.side] + " " + value.amount;

  function start({ byId, bookRequest, feedback, ledgerReadError, periodText, uuid, ledgerQueries }) {
    const root = document.querySelector("[data-accounting-page]");
    const form = byId("ledger-form");
    const filters = byId("ledger-filters");
    const account = byId("ledger-account");
    const startDate = byId("ledger-start");
    const endDate = byId("ledger-end");
    const inputs = [account, startDate, endDate];
    const retry = byId("retry");
    const result = byId("ledger-result");
    const rows = byId("ledger-rows");
    const scroll = byId("ledger-scroll");
    const pageSelect = byId("ledger-page");
    const sizeSelect = byId("ledger-size");
    const initial = new URLSearchParams(location.search);
    const returnQuery = new URLSearchParams(initial.get("general_return"));
    const returnScope = returnQuery.get("scope");
    let generalReturn;
    if (["direct", "aggregate"].includes(returnScope)) {
      const back = byId("back-general");
      const destination = new URL(back.href);
      for (const key of ["start_date", "end_date"]) {
        if (date(returnQuery.get(key))) destination.searchParams.set(key, returnQuery.get(key));
      }
      destination.searchParams.set("scope", returnScope);
      generalReturn = destination.searchParams.toString();
      destination.searchParams.set("restore", "1");
      back.href = destination.href;
      back.hidden = false;
    }
    let period, receipt, retryAction;
    const queries = ledgerQueries(clearResult);
    const {capacity} = queries;
    let page = 1;
    let size = pageSizes.includes(Number(initial.get("page_size"))) ? Number(initial.get("page_size")) : 20;

    const text = (id, value) => { byId("ledger-" + id).textContent = value; };
    const filtersFromForm = () => new URLSearchParams(inputs.filter(input => input.value).map(input => [input.name, input.value]));

    function persist(query) {
      const url = new URL(location.href);
      url.search = query.toString();
      if (generalReturn) url.searchParams.set("general_return", generalReturn);
      if (page !== 1) url.searchParams.set("page", page);
      if (size !== 20) url.searchParams.set("page_size", size);
      if (url.href !== location.href) history.replaceState(history.state, "", url);
    }

    function clearResult() {
      receipt = null;
      capacity?.publish("unknown", {reason: "pending"});
      result.hidden = retry.hidden = true;
      rows.replaceChildren();
      byId("ledger-warnings").replaceChildren();
      for (const id of ["heading", "range", "opening", "opening-sides", "range-opening", "total", "closing", "page-label"]) {
        text(id, "");
      }
      pageSelect.replaceChildren();
    }

    function fail(error, retryWith) {
      retryAction = retryWith;
      retry.hidden = false;
      // The retry entry sits in the result area; a capacity rejection also
      // says which limit applied and that the figures could not be read.
      ledgerReadError(error, "明细账");
    }

    function voucherHref(entry, query) {
      const url = new URL(root.dataset.editorPattern.replace(zeroUuid, entry.voucher_id), location.href);
      for (const [key, value] of query) url.searchParams.set("ledger_" + key, value);
      url.searchParams.set("ledger_page", page);
      url.searchParams.set("ledger_page_size", size);
      url.searchParams.set("ledger_revision", entry.revision);
      if (generalReturn) url.searchParams.set("ledger_general_return", generalReturn);
      return url.href;
    }

    function renderPage(requested, query) {
      const entries = receipt.entries;
      const pages = Math.max(1, Math.ceil(entries.length / size));
      page = Math.min(pages, Math.max(1, requested));
      const offset = (page - 1) * size;
      const fragment = document.createDocumentFragment();
      for (const entry of entries.slice(offset, offset + size)) {
        const row = document.createElement("tr");
        const link = document.createElement("a");
        link.href = voucherHref(entry, query);
        link.textContent = entry.voucher_number;
        link.title = "账簿记录修订 " + entry.revision + "，打开当前凭证";
        const values = [entry.voucher_date, link, entry.memo, entry.debit, entry.credit,
          directions[entry.balance.side], entry.balance.amount];
        values.forEach((value, column) => {
          const cell = row.insertCell();
          if ([3, 4, 6].includes(column)) cell.className = "au-ledger-amount";
          if (column === 1) cell.append(value);
          else cell.textContent = value ?? "—";
        });
        fragment.append(row);
      }
      rows.replaceChildren(fragment);
      scroll.scrollTop = 0;
      scroll.hidden = byId("ledger-pager").hidden = !entries.length;
      byId("ledger-empty").hidden = Boolean(entries.length);
      sizeSelect.value = String(size);
      if (pageSelect.options.length !== pages) {
        pageSelect.replaceChildren(...Array.from({length: pages}, (_, i) => new Option(String(i + 1), i + 1)));
      }
      pageSelect.value = String(page);
      byId("ledger-prev").disabled = page === 1;
      byId("ledger-next").disabled = page === pages;
      text("page-label", "共 " + receipt.totals.entry_count + " 条 · 第 " + page + " / " + pages + " 页");
      persist(query);
    }

    function render(data, requested, query) {
      receipt = data;
      const opening = data.opening_balance;
      text("heading", data.account.code + " · " + data.account.name);
      text("range", "实际查询范围 " + periodText(data.range));
      text("opening", balanceText(opening));
      text("opening-sides", "借方 " + opening.debit + " / 贷方 " + opening.credit);
      text("range-opening", balanceText(data.range_opening_balance));
      text("total", "借方 " + data.totals.debit + " / 贷方 " + data.totals.credit);
      text("closing", balanceText(data.closing_balance));
      const warnings = byId("ledger-warnings");
      for (const warning of data.warnings) {
        const item = document.createElement("li");
        item.textContent = warning.code === "parent_opening_balance_unallocated"
          ? "父级科目期初余额未分摊至末级明细账。" : warning.message;
        warnings.append(item);
      }
      if (data.totals.entry_count >= 5000) {
        // Mirrors the published entry limit; the result itself is complete.
        const item = document.createElement("li");
        item.textContent = "本查询明细行达到上限 5000 行。如需更早的记录，可缩小查询区间或选择其他末级科目。";
        warnings.append(item);
      }
      warnings.hidden = !warnings.children.length;
      renderPage(requested, query);
      result.hidden = false;
      feedback("查询完成。");
      capacity?.publish("unknown", {reason: "unsupported", bookId: root.dataset.bookId, entries: data.totals.entry_count, at: new Date().toISOString()});
    }

    function validReceipt(data, query) {
      return data?.book?.id === root.dataset.bookId && data.account?.code === query.get("account_code") &&
        typeof data.account.name === "string" &&
        data.range?.start === (query.get("start_date") || period.start) &&
        data.range?.end === (query.get("end_date") || period.end) &&
        balance(data.opening_balance) && money(data.opening_balance.debit) && money(data.opening_balance.credit) &&
        balance(data.range_opening_balance) && balance(data.closing_balance) &&
        money(data.totals?.debit) && money(data.totals?.credit) &&
        Array.isArray(data.entries) && data.totals.entry_count === data.entries.length &&
        data.entries.every(entry => entry && uuid(entry.voucher_id) && count(entry.revision) &&
          date(entry.voucher_date) && typeof entry.voucher_number === "string" && typeof entry.memo === "string" &&
          (entry.debit === null || money(entry.debit)) && (entry.credit === null || money(entry.credit)) &&
          balance(entry.balance)) &&
        Array.isArray(data.warnings) && data.warnings.every(warning => typeof warning?.message === "string");
    }

    async function queryLedger(query, requested) {
      const ticket = queries.begin();
      feedback("正在查询动态明细账…", "info");
      page = requested;
      persist(query);
      try {
        const { data } = await bookRequest(root.dataset.ledgerQuery + "?" + query);
        if (!queries.isCurrent(ticket)) return;
        if (!validReceipt(data, query)) throw new Error("Unexpected ledger receipt");
        render(data, requested, query);
      } catch (error) {
        if (queries.isCurrent(ticket)) {
          queries.invalidate();
          fail(error, () => queryLedger(query, requested));
        }
      }
    }

    function submit(requested) {
      if (!account.value) {
        feedback("请选择账套内的末级科目。", "error");
        account.focus();
        return;
      }
      const first = startDate.value || period.start;
      const last = endDate.value || period.end;
      if (!startDate.validity.valid || !endDate.validity.valid || first > last) {
        feedback(first > last ? "开始日期不能晚于结束日期。" : "日期须在账套会计期间内。", "error");
        (endDate.validity.valid ? startDate : endDate).focus();
        return;
      }
      queryLedger(filtersFromForm(), requested);
    }

    function invalidate() {
      page = 1;
      queries.invalidate();
      feedback(account.value ? "查询条件已更新，请查询。" : "请选择末级科目后查询。");
    }

    form.addEventListener("submit", event => {
      event.preventDefault();
      if (!filters.disabled) submit(1);
    });
    account.addEventListener("change", invalidate);
    startDate.addEventListener("input", invalidate);
    endDate.addEventListener("input", invalidate);
    byId("ledger-reset").onclick = () => {
      form.reset();
      invalidate();
      size = 20;
      persist(filtersFromForm());
      account.focus();
    };
    retry.onclick = () => retryAction?.();
    byId("ledger-prev").onclick = () => renderPage(page - 1, filtersFromForm());
    byId("ledger-next").onclick = () => renderPage(page + 1, filtersFromForm());
    pageSelect.onchange = () => renderPage(Number(pageSelect.value), filtersFromForm());
    sizeSelect.onchange = () => {
      size = Number(sizeSelect.value);
      renderPage(1, filtersFromForm());
    };

    async function loadContext() {
      retry.hidden = true;
      feedback("正在读取账套和末级科目…", "info");
      try {
        const { data } = await bookRequest(root.dataset.voucherContext);
        if (data?.book_id !== root.dataset.bookId || !date(data.period_start) || !date(data.period_end) ||
            !Array.isArray(data.accounts)) throw new Error("Unexpected ledger context");
        period = {start: data.period_start, end: data.period_end};
        for (const input of [startDate, endDate]) {
          input.min = period.start;
          input.max = period.end;
        }
        for (const item of data.accounts) {
          if (item.postable === true) account.add(new Option(item.code + " · " + item.name, item.code));
        }
        text("period", "会计期间 " + periodText(period) + "。日期留空时使用账套起止日期。");
        byId("ledger-period").hidden = false;
        filters.disabled = false;
        if (account.options.length === 1) {
          filters.disabled = true;
          feedback("此账套暂无可查询的末级科目。");
          return;
        }
        feedback("请选择末级科目后查询。");
        const saved = queryFields.map(key => initial.get(key) || "");
        inputs.forEach((input, i) => { input.value = saved[i]; });
        if (inputs.some((input, i) => saved[i] && input.value !== saved[i])) {
          feedback("链接中的查询条件不可用，请核对后重新查询。", "error");
        } else if (account.value) {
          const previousPage = Number(initial.get("page"));
          submit(count(previousPage) && previousPage > 0 ? previousPage : 1);
        }
      } catch (error) {
        fail(error, loadContext);
      }
    }

    loadContext();
  }

  return { start };
})();
