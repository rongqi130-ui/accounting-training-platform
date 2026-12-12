/* Compare ordered values. The API provides positions, with no stable row IDs. */
(() => {
  "use strict";
  const math = window.VoucherMath;
  const amount = (value, parseAmount) => {
    const parsed = parseAmount(value ?? "");
    return parsed.kind === "ok" ? math.formatCents(parsed.cents) : (value || "—");
  };

  function lineValues(row, parseAmount) {
    return [row.account || "—", amount(row.debit, parseAmount), amount(row.credit, parseAmount)];
  }

  function orderedLines(local, server, parseAmount) {
    const a = local.map((row) => lineValues(row, parseAmount));
    const b = server.map((row) => lineValues(row, parseAmount));
    const distance = (left, right) => {
      const sameAccount = left[0] === right[0];
      const sameAmounts = left[1] === right[1] && left[2] === right[2];
      return sameAccount && sameAmounts ? 0 : sameAccount || sameAmounts ? 1 : 2;
    };
    // Prefer matching identical rows, then rows with the same account or amounts.
    // In a tie, pair by position. These labels describe the compared snapshots.
    const costs = Array.from({ length: a.length + 1 }, () => Array(b.length + 1).fill(0));
    for (let i = a.length; i >= 0; i--) {
      for (let j = b.length; j >= 0; j--) {
        costs[i][j] = i === a.length ? b.length - j : j === b.length ? a.length - i :
          Math.min(distance(a[i], b[j]) + costs[i + 1][j + 1], 1 + costs[i + 1][j], 1 + costs[i][j + 1]);
      }
    }

    const pairs = [];
    let i = 0;
    let j = 0;
    while (i < a.length || j < b.length) {
      if (i < a.length && j < b.length && costs[i][j] === distance(a[i], b[j]) + costs[i + 1][j + 1]) {
        pairs.push([i++, j++]);
      } else if (i < a.length && costs[i][j] === 1 + costs[i + 1][j]) {
        pairs.push([i++, null]);
      } else {
        pairs.push([null, j++]);
      }
    }
    return pairs.map(([left, right]) => {
      const row = (lines, index) => {
        if (index === null) return "—";
        const [account, debit, credit] = lineValues(lines[index], parseAmount);
        return "第 " + (index + 1) + " 行 · 科目 " + account + "\n借 " + debit + "　贷 " + credit;
      };
      return [
        left === null ? "服务器新增" : right === null ? "服务器移除" :
          distance(a[left], b[right]) > 0 ? "分录修改" : left !== right ? "行序变化" : "分录",
        row(local, left), row(server, right),
      ];
    });
  }

  function compare(local, server, businessName, parseAmount) {
    const keys = [["凭证编号", "number"], ["日期", "date"], ["摘要", "memo"]];
    const totals = (source, side) => math.formatCents(source.lines.reduce((sum, line) => {
      const parsed = parseAmount(line[side] ?? "");
      return sum + (parsed.kind === "ok" ? parsed.cents : 0);
    }, 0));
    const docs = (source) => [...new Set(source.document_ids)].sort().join("、") || "—";
    return [
      ...keys.map(([label, key]) => [label, local[key] || "—", server[key] || "—"]),
      ["经济业务", businessName(local.business_id), businessName(server.business_id)],
      ["关联单据 ID", docs(local), docs(server)],
      ...orderedLines(local.lines, server.lines, parseAmount),
      ["借方合计", totals(local, "debit"), totals(server, "debit")],
      ["贷方合计", totals(local, "credit"), totals(server, "credit")],
    ];
  }

  window.VoucherDifference = { compare };
})();
