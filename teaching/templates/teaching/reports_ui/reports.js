/* K0 报表展示层的纯函数（3B-3-UI-01）。
 * 只做格式化与分组，不做任何会计计算；金额一律以后端字符串为准。
 * 由 reports.test.mjs 直接加载，便于脱离浏览器验证。
 */
(() => {
  "use strict";

  const DASH = "—";
  const AMOUNT = /^-?\d+\.\d{2}$/;

  function isAmount(value) {
    return typeof value === "string" && AMOUNT.test(value);
  }

  function formatAmount(value) {
    if (!isAmount(value)) return DASH;
    const negative = value.charAt(0) === "-";
    const [whole, cents] = (negative ? value.slice(1) : value).split(".");
    return (negative ? "-" : "") + whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + "." + cents;
  }

  const COLUMN_LABELS = {
    closing: "期末余额",
    year_opening: "年初余额",
    period: "本期金额",
    ytd: "本年累计金额",
  };

  const REASONS = {
    cross_year_period_unsupported: "查询期间跨年度，年度列不参与计算",
    period_not_start_from_january: "账套起日非 1 月 1 日，年度列不可用",
    opening_incomplete: "期初缺失、不平或存在不可映射余额",
    annual_activity_incomplete: "本年业务未完整入账",
    item_amount_unavailable: "该项目本次无可靠金额，属不可评定",
    income_statement_blocked: "利润表存在阻断项，本列不出数",
  };

  function columnReason(reason) {
    return REASONS[reason] || "该列本次不可用";
  }

  const SEVERITY = {
    block_report: {level: "block", label: "整表阻断"},
    block_item: {level: "block", label: "项目阻断"},
    degrade_column: {level: "degrade", label: "列降级"},
    // 后端用 degrade_item 表示单个项目的取数降级（如利息明细证据不足）。
    degrade_item: {level: "degrade", label: "项目降级"},
    warn: {level: "warn", label: "提示"},
    info: {level: "info", label: "提示"},
  };

  function severityMeta(severity) {
    return SEVERITY[severity] || {level: "info", label: "提示"};
  }

  const OWNERS = {
    student: "由学生修正对应凭证后重试",
    teacher: "由教师或管理员核对映射与案例配置",
    system: "由系统重试或联系管理员",
  };

  function ownerText(owner) {
    return OWNERS[owner] || "稍后重试";
  }

  function groupChecks(checks) {
    const order = [
      ["block", "阻断项"],
      ["degrade", "列降级"],
      ["warn", "提示"],
      ["info", "说明"],
    ];
    const groups = new Map(order.map(([level, label]) => [level, {level, label, items: []}]));
    for (const check of Array.isArray(checks) ? checks : []) {
      const meta = severityMeta(check && check.severity);
      groups.get(meta.level).items.push({check, meta});
    }
    return order.map(([level]) => groups.get(level)).filter(group => group.items.length);
  }

  function hasBlockingCheck(checks) {
    return (Array.isArray(checks) ? checks : []).some(
      check => severityMeta(check && check.severity).level === "block" && check.severity === "block_report",
    );
  }

  function blockedItemIds(checks) {
    return (Array.isArray(checks) ? checks : [])
      .filter(check => check && check.severity === "block_item" && check.target && check.target.item)
      .map(check => check.target.item);
  }

  function targetText(target) {
    if (!target || typeof target !== "object") return "";
    const parts = [];
    if (Array.isArray(target.columns) && target.columns.length) {
      parts.push("列：" + target.columns.map(key => COLUMN_LABELS[key] || key).join("、"));
    }
    if (target.item) parts.push("项目：" + target.item);
    if (target.account) {
      parts.push("科目 " + target.account + (target.name ? " " + target.name : ""));
    }
    if (target.amount) parts.push("金额 " + formatAmount(target.amount));
    if (target.report === "balance_sheet") parts.push("影响资产负债表");
    if (target.report === "income_statement") parts.push("影响利润表");
    return parts.join(" · ");
  }

  function isEmptyReport(body) {
    if (!body || !Array.isArray(body.items) || !body.items.length) return true;
    return body.items.every(row => Object.values(row.amounts || {}).every(amount => amount === null));
  }

  function createGate() {
    let generation = 0;
    let controller = null;
    return {
      begin() {
        generation += 1;
        if (controller) controller.abort();
        controller = typeof AbortController === "function" ? new AbortController() : null;
        return {generation, signal: controller ? controller.signal : undefined};
      },
      isCurrent(ticket) {
        if (!ticket || ticket.generation !== generation) return false;
        return !(ticket.signal && ticket.signal.aborted);
      },
      close() {
        generation += 1;
        if (controller) controller.abort();
        controller = null;
      },
      get generation() {
        return generation;
      },
    };
  }

  window.ReportsUI = {
    DASH,
    isAmount,
    formatAmount,
    columnReason,
    severityMeta,
    ownerText,
    groupChecks,
    hasBlockingCheck,
    blockedItemIds,
    targetText,
    isEmptyReport,
    createGate,
  };
})();
