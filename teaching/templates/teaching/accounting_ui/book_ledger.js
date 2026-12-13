/* The two whole-book pages render the service's amounts and balance results verbatim. */
window.AccountingBookLedgerPage = (() => {
  "use strict";

  const date = value => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value);
  const money = value => typeof value === "string" && /^\d+\.\d{2}$/.test(value);
  const signed = value => typeof value === "string" && /^-?\d+\.\d{2}$/.test(value);
  const count = value => Number.isSafeInteger(value) && value >= 0;
  const sides = {debit: "借", credit: "贷", balanced: "平"};
  const groups = {opening: "查询期初余额", period: "本期发生额", closing: "查询期末余额"};
  const columns = Object.keys(groups).flatMap(key => [key + "_debit", key + "_credit"]);
  const sixAmounts = item => item && columns.every(key => money(item[key]));
  const accountLabel = item => item && typeof item.code === "string" && typeof item.name === "string";
  const amountPair = item => item && money(item.debit) && money(item.credit);
  const hasSide = item => item && Object.hasOwn(sides, item.side);
  const generalAmounts = block => block &&
    amountPair(block.opening) && hasSide(block.opening) &&
    hasSide(block.range_opening) && money(block.range_opening.amount) &&
    amountPair(block.period) && amountPair(block.closing) && hasSide(block.closing);
  const closureFields = {opening_balanced: "期初", period_balanced: "本期", closing_balanced: "期末"};

  function validGeneral(data) {
    if (!Array.isArray(data.accounts) || data.counts?.accounts !== data.accounts.length ||
        !count(data.counts.rows) || !data.accounts.every(item =>
          accountLabel(item) && count(item.depth) && typeof item.postable === "boolean" &&
          generalAmounts(item.direct) && generalAmounts(item.aggregate))) return false;
    const index = new Map(data.accounts.map(item => [item.code, item]));
    return index.size === data.accounts.length && data.accounts.every(item => {
      if (item.parent_code === null) return item.depth === 0;
      const parent = index.get(item.parent_code);
      return parent && !parent.postable && item.depth === parent.depth + 1;
    }) && Object.keys(closureFields).every(key => typeof data.closure?.[key] === "boolean") &&
      signed(data.closure.leaf_plus_parent_openings_net) && signed(data.closure.root_aggregate_net_sum);
  }

  function validTrial(data) {
    return Array.isArray(data.rows) && data.rows.every(row => accountLabel(row) && sixAmounts(row)) &&
      sixAmounts(data.totals) && Object.keys(groups).every(key =>
        typeof data.balance?.[key]?.balanced === "boolean" && signed(data.balance[key].difference)) &&
      data.counts?.listed_accounts === data.rows.length && count(data.counts.omitted_empty_accounts) &&
      data.counts.total_accounts === data.counts.listed_accounts + data.counts.omitted_empty_accounts;
  }

  function element(tag, value) {
    const node = document.createElement(tag);
    if (value !== undefined) node.textContent = value;
    return node;
  }

  function addRow(target, label, values) {
    const row = target.appendChild(element("tr"));
    const heading = row.appendChild(element("th", label));
    heading.scope = "row";
    for (const value of values) row.insertCell().textContent = value;
    return row;
  }

  function start({ byId, bookRequest, feedback, ledgerReadError, periodText, ledgerQueries }) {
    const root = document.querySelector("[data-accounting-page]");
    const general = root.dataset.ledgerKind === "general";
    const id = key => byId("book-ledger-" + key);
    const form = id("form");
    const inputs = [form.elements.start_date, form.elements.end_date];
    const result = id("result");
    const rows = id("rows");
    const scroll = id("scroll");
    const scope = id("scope");
    const retry = byId("retry");
    const initial = new URLSearchParams(location.search);
    const storageKey = "accounting-ui.general-return." + root.dataset.actorScope + "." + root.dataset.bookId;
    let period, receipt, retryAction;
    const queries = ledgerQueries(clearResult);
    const {capacity} = queries;
    const expanded = new Set();
    const treeRows = new Map();
    const queryFromForm = () => new URLSearchParams(
      inputs.filter(input => input.value).map(input => [input.name, input.value]));

    function currentSearch(query) {
      const search = new URLSearchParams(query);
      if (general) search.set("scope", scope.value);
      return search.toString();
    }

    function saveView() {
      if (!general || !receipt) return;
      const view = {
        search: location.search.slice(1), expanded: [...expanded], x: scroll.scrollLeft,
        y: scroll.scrollTop, pageY: window.scrollY, closure: id("closure").open,
      };
      history.replaceState({ ...history.state, generalView: view }, "");
      try {
        sessionStorage.setItem(storageKey, JSON.stringify(view));
      } catch {
        // The URL and browser history still carry the query and scope.
      }
    }

    function restoreView() {
      if (!general) return;
      let view = history.state?.generalView;
      if (initial.get("restore") === "1") {
        try {
          view = JSON.parse(sessionStorage.getItem(storageKey));
        } catch {
          // Storage can be unavailable.
        }
      }
      return view?.search === currentSearch(queryFromForm()) && Array.isArray(view.expanded) ? view : undefined;
    }

    function clearResult() {
      receipt = null;
      capacity?.publish("unknown", {reason: "pending"});
      result.hidden = retry.hidden = true;
      treeRows.clear();
      for (const key of ["rows", "range", "counts", "warnings", "checks", "balance", "totals"]) {
        id(key)?.replaceChildren();
      }
    }

    function updateTree() {
      const aggregate = scope.value === "aggregate";
      id("scope-note").textContent = aggregate
        ? "含下级汇总包含父级自有金额及各级下属金额，父行与子行不可相加。"
        : "直算仅显示该科目自身金额。父级自有期初保留在父级科目。";
      id("collapse").disabled = !expanded.size;
      for (const {item, row, toggle, link} of treeRows.values()) {
        const parent = treeRows.get(item.parent_code);
        row.hidden = Boolean(parent && (parent.row.hidden || !expanded.has(parent.item.code)));
        const block = item[scope.value];
        const sidesText = value => sides[value.side] + " · 借 " + value.debit + " / 贷 " + value.credit;
        const values = [sidesText(block.opening), sides[block.range_opening.side] + " " + block.range_opening.amount,
          block.period.debit, block.period.credit, sidesText(block.closing)];
        values.forEach((value, index) => { row.cells[index + 1].textContent = value; });
        if (toggle) {
          const open = expanded.has(item.code);
          toggle.textContent = open ? "−" : "+";
          toggle.setAttribute("aria-expanded", String(open));
          toggle.setAttribute("aria-label", (open ? "收起 " : "展开 ") + item.code + " " + item.name);
        }
        if (link) {
          const url = new URL(root.dataset.accountLedger, location.href);
          url.search = new URLSearchParams({
            account_code: item.code, start_date: receipt.range.start, end_date: receipt.range.end,
            general_return: location.search.slice(1),
          });
          link.href = url.href;
        }
      }
    }

    function renderGeneral(data) {
      const children = new Map();
      for (const item of data.accounts) {
        if (!children.has(item.parent_code)) children.set(item.parent_code, []);
        children.get(item.parent_code).push(item);
      }
      const fragment = document.createDocumentFragment();
      function appendBranch(parentCode) {
        for (const item of children.get(parentCode) || []) {
          const row = addRow(fragment, undefined, ["", "", "", "", "", ""]);
          row.dataset.code = item.code;
          const heading = row.cells[0].appendChild(element("span"));
          heading.className = "au-tree-account";
          heading.style.setProperty("--au-indent", Math.min(item.depth, 8) * 12 + "px");
          let toggle, link;
          if (children.has(item.code)) {
            toggle = heading.appendChild(element("button"));
            toggle.type = "button";
            toggle.className = "au-tree-toggle";
            toggle.onclick = () => {
              if (!expanded.delete(item.code)) expanded.add(item.code);
              updateTree();
            };
          }
          heading.appendChild(element("span", item.code + " " + item.name));
          if (item.postable) {
            link = row.cells[6].appendChild(element("a", "查看明细"));
            link.setAttribute("aria-label", "查看 " + item.code + " " + item.name + " 的明细账");
            link.addEventListener("click", saveView);
          }
          treeRows.set(item.code, {item, row, toggle, link});
          appendBranch(item.code);
        }
      }
      appendBranch(null);
      rows.replaceChildren(fragment);
      for (const code of expanded) {
        if (!treeRows.get(code)?.toggle) expanded.delete(code);
      }
      updateTree();
      const {counts, closure} = data;
      id("counts").textContent = "科目 " + counts.accounts + " 个 · 截至查询截止日正式凭证 " +
        (count(counts.vouchers) ? counts.vouchers + " 张" : "未知") + "、分录 " + counts.lines + " 条、有效分录行 " + counts.rows + " 条";
      id("checks").textContent = Object.entries(closureFields).map(([key, title]) =>
        title + "：" + (closure[key] ? "平衡" : "不平衡")).join(" · ") +
        " · 末级期末与父级自有期初净额 " + closure.leaf_plus_parent_openings_net +
        " 元 · 一级科目汇总期末净额 " + closure.root_aggregate_net_sum + " 元";
      scroll.hidden = id("closure").hidden = !data.accounts.length;
      id("empty").hidden = Boolean(data.accounts.length);
    }

    function renderTrial(data) {
      const fragment = document.createDocumentFragment();
      for (const row of data.rows) addRow(fragment, row.code + " " + row.name, columns.map(key => row[key]));
      rows.replaceChildren(fragment);
      addRow(id("totals"), "合计", columns.map(key => data.totals[key]));
      const balance = id("balance");
      balance.hidden = !data.rows.length;
      if (data.rows.length) {
        for (const [key, title] of Object.entries(groups)) {
          const item = data.balance[key];
          const card = balance.appendChild(element("div"));
          card.toggleAttribute("data-unbalanced", !item.balanced);
          card.append(element("dt", title), element("dd", item.balanced ? "平衡" : "不平衡"),
            element("dd", "差额 " + item.difference + " 元"));
        }
      }
      const {counts} = data;
      id("counts").textContent = "显示 " + counts.listed_accounts + " / " + counts.total_accounts +
        " 个科目 · 已省略全零科目 " + counts.omitted_empty_accounts + " 个 · 截至查询截止日正式凭证 " +
        (count(counts.vouchers) ? counts.vouchers + " 张" : "未知") + "、分录 " + counts.lines + " 条";
      id("empty").hidden = Boolean(data.rows.length);
    }

    function render(data, view) {
      receipt = data;
      period = data.book.period;
      for (const input of inputs) {
        input.min = period.start;
        input.max = period.end;
      }
      id("period").textContent = "账套会计期间 " + periodText(period) + "，留空时使用账套起止日期。";
      id("range").textContent = "实际查询范围 " + periodText(data.range);
      id("warnings").replaceChildren(...data.warnings.map(warning => element("li", warning.message)));
      id("warnings").hidden = !data.warnings.length;
      if (general) renderGeneral(data);
      else renderTrial(data);
      result.hidden = false;
      feedback("查询完成。");
      // `counts.vouchers` covers formal vouchers up to the actual end date of
      // this read, which is the G-10 query basis, not the whole-book total.
      capacity?.publish("observed", {
        value: data.counts.vouchers, source: "ledger-query", basis: "query",
        end: data.range.end, lines: data.counts.lines, at: new Date().toISOString(),
      });
      scroll.scrollTo(view?.x || 0, view?.y || 0);
      if (view) {
        id("closure").open = view.closure === true;
        window.scrollTo(0, view.pageY || 0);
      }
    }

    async function queryLedger(query, view) {
      const ticket = queries.begin();
      feedback("正在查询账簿…", "info");
      const url = new URL(location.href);
      url.search = currentSearch(query);
      if (url.href !== location.href) history.replaceState(history.state, "", url);
      try {
        const {data} = await bookRequest(root.dataset.ledgerQuery + "?" + query);
        if (!queries.isCurrent(ticket)) return;
        const effective = data?.book?.period;
        if (data?.book?.id !== root.dataset.bookId || !date(effective?.start) || !date(effective?.end) ||
            data.range?.start !== (query.get("start_date") || effective.start) ||
            data.range?.end !== (query.get("end_date") || effective.end) ||
            !count(data.counts?.lines) ||
            !Array.isArray(data.warnings) || !data.warnings.every(w => typeof w?.message === "string") ||
            !(general ? validGeneral(data) : validTrial(data))) {
          throw new Error("Unexpected whole-book ledger receipt");
        }
        render(data, view);
      } catch (error) {
        if (!queries.isCurrent(ticket)) return;
        queries.invalidate();
        retryAction = () => queryLedger(query, view);
        retry.hidden = false;
        ledgerReadError(error, general ? "动态总账" : "试算平衡表");
      }
    }

    function submit(view) {
      const [first, last] = inputs;
      const start = first.value || period?.start;
      const end = last.value || period?.end;
      const reversed = start && end && start > end;
      const invalid = inputs.find(input => !input.validity.valid);
      if (invalid || reversed) {
        queries.invalidate();
        feedback(reversed ? "开始日期不能晚于结束日期。" : "请输入账套会计期间内的有效日期。", "error");
        (invalid || first).focus();
        return;
      }
      queryLedger(queryFromForm(), view);
    }

    form.addEventListener("submit", event => {
      event.preventDefault();
      submit();
    });
    form.addEventListener("input", () => {
      queries.invalidate();
      feedback("查询条件已更新，请查询。");
    });
    form.addEventListener("reset", event => {
      event.preventDefault();
      for (const input of inputs) input.value = "";
      submit();
    });
    retry.onclick = () => retryAction?.();
    if (general) {
      scope.value = initial.get("scope") === "direct" ? "direct" : "aggregate";
      scope.onchange = () => {
        const url = new URL(location.href);
        url.searchParams.set("scope", scope.value);
        history.replaceState(history.state, "", url);
        updateTree();
      };
      id("collapse").onclick = () => {
        expanded.clear();
        updateTree();
        scroll.scrollTop = 0;
        treeRows.values().next().value?.toggle?.focus();
      };
      window.addEventListener("pagehide", saveView);
    }
    for (const input of inputs) input.value = initial.get(input.name) || "";
    if (inputs.some(input => initial.get(input.name) && !input.value)) {
      feedback("链接中的日期无效，请更正后查询。", "error");
      return;
    }
    const view = restoreView();
    for (const code of view?.expanded || []) expanded.add(code);
    submit(view);
  }

  return { start };
})();
