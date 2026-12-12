/* A01 凭证录入工作台的展示层辅助：借贷差额、页内合计与错误字段标记。
 *
 * 只读表单当前值并写回展示节点，不修改字段值、不拦截提交、不参与保存；
 * 自动保存（practice/autosave.js）保持原样，这里只在其状态节点变化时重算。
 *
 * 金额解析刻意与服务端 VoucherForm 的 DecimalField(max_digits=10, decimal_places=2)
 * 对齐：接受正负号、小数点、科学计数法、首尾空白与下划线分隔，拒绝千分位、
 * 超过两位小数、超过 99,999,999.99 以及小于等于 0 的金额。计算全部用整数分值，
 * 不经过二进制浮点，也不对用户输入做任何舍入。
 */
(() => {
  "use strict";

  const MAX_DIGITS = 10;
  const MAX_DECIMALS = 2;
  const MAX_WHOLE_DIGITS = MAX_DIGITS - MAX_DECIMALS;
  const MAX_CENTS = 9999999999;

  // A01 表单按 DecimalField(max_digits=10, decimal_places=2) 设限。教师动态凭证
  // 接口允许 12 位整数（DECIMAL_PATTERN），复用同一套整数分值算法时只替换上限，
  // 不改变默认行为。
  const LIMITS = {
    digits: MAX_DIGITS,
    decimals: MAX_DECIMALS,
    whole: MAX_WHOLE_DIGITS,
    cents: MAX_CENTS,
  };

  // 全角数字在 Python 的 Decimal 里同样合法，先折成半角再解析。
  const FULLWIDTH_DIGITS = /[\uFF10-\uFF19]/g;
  // 与 Python Decimal 接受的字符串文法一致：下划线只能出现在数字之间。
  const AMOUNT_PATTERN =
    /^([+-]?)(?:(\d(?:_?\d)*)(?:\.(\d(?:_?\d)*)?)?|\.(\d(?:_?\d)*))(?:[eE]([+-]?\d+))?$/;

  const MESSAGES = {
    format: "金额格式有误",
    scale: "小数位超出两位",
    range: "金额须在 0.01 至 99,999,999.99 之间",
  };

  const toAsciiDigits = (text) =>
    text.replace(FULLWIDTH_DIGITS, (digit) => String.fromCharCode(digit.charCodeAt(0) - 0xfee0));

  /**
   * 解析一条金额文本。
   * 返回 {kind:"empty"} / {kind:"error", reason} / {kind:"ok", cents}。
   */
  function parseAmount(raw, limits = LIMITS) {
    const maxDigits = limits.digits;
    const maxDecimals = limits.decimals;
    const maxWholeDigits = limits.whole;
    const maxCents = limits.cents;
    const rawText = toAsciiDigits(raw == null ? "" : String(raw));
    // 只有完全空字符串算「未填写」；纯空白在服务端会报「输入一个数字」，这里保持一致。
    if (rawText === "") return { kind: "empty" };
    const text = rawText.trim();
    if (text === "") return { kind: "error", reason: "format" };
    const match = AMOUNT_PATTERN.exec(text);
    if (!match) return { kind: "error", reason: "format" };

    const sign = match[1] === "-" ? -1 : 1;
    const wholeDigits = (match[2] || "").replace(/_/g, "");
    const fractionDigits = (match[3] !== undefined ? match[3] : match[4] || "").replace(/_/g, "");
    const exponentText = match[5];
    const exponent = exponentText === undefined ? 0 : Number(exponentText);
    if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 40) {
      return { kind: "error", reason: "range" };
    }

    const digits = wholeDigits + fractionDigits;
    if (digits === "") return { kind: "error", reason: "format" };

    // 复刻 DecimalValidator：按归一化后的有效数字位与指数判断位数。
    const significant = digits.replace(/^0+/, "");
    const digitCount = significant === "" ? 1 : significant.length;
    const scaleExponent = exponent - fractionDigits.length;
    const decimals = Math.max(0, -scaleExponent);
    const totalDigits = significant === "" ? digitCount : digitCount + Math.max(0, scaleExponent);
    const wholeDigitsUsed = totalDigits - decimals;

    if (totalDigits > maxDigits || wholeDigitsUsed > maxWholeDigits) {
      return { kind: "error", reason: "range" };
    }
    if (decimals > maxDecimals) return { kind: "error", reason: "scale" };

    // 分 = 有效数字 × 10^(2 + 指数 - 小数位)，全程整数运算，不做浮点换算。
    const shift = maxDecimals + scaleExponent;
    const magnitude = BigInt(digits);
    let cents;
    if (shift >= 0) {
      cents = magnitude * 10n ** BigInt(shift);
    } else {
      const divisor = 10n ** BigInt(-shift);
      if (magnitude % divisor !== 0n) return { kind: "error", reason: "scale" };
      cents = magnitude / divisor;
    }
    const signed = Number(cents) * sign;
    if (!Number.isSafeInteger(signed) || Math.abs(signed) > maxCents) {
      return { kind: "error", reason: "range" };
    }
    // 服务端要求金额大于 0；零和负数在展示层同样不能算作已平衡。
    if (signed <= 0) return { kind: "error", reason: "range" };
    return { kind: "ok", cents: signed };
  }

  /** 整数分值转两位小数文本，不做任何舍入。 */
  function formatCents(cents) {
    const negative = cents < 0;
    const magnitude = Math.abs(cents);
    const whole = Math.trunc(magnitude / 100);
    const fraction = String(magnitude % 100).padStart(2, "0");
    return `${negative ? "-" : ""}${whole}.${fraction}`;
  }

  /** 单条分录的展示结论。 */
  function entrySummary(debit, credit, messages = MESSAGES) {
    const broken = [debit, credit].find((amount) => amount.kind === "error");
    if (broken) return { state: broken.reason, text: messages[broken.reason], complete: false };
    if (debit.kind === "empty" && credit.kind === "empty") {
      return { state: "empty", text: "借贷未填写", complete: false };
    }
    if (debit.kind === "empty") {
      return { state: "partial", text: `仅填贷方 ${formatCents(credit.cents)}`, complete: false };
    }
    if (credit.kind === "empty") {
      return { state: "partial", text: `仅填借方 ${formatCents(debit.cents)}`, complete: false };
    }
    const difference = debit.cents - credit.cents;
    if (difference === 0) {
      return { state: "balanced", text: `借贷平衡 ${formatCents(debit.cents)}`, complete: true };
    }
    return { state: "unbalanced", text: `差额 ${formatCents(Math.abs(difference))}`, complete: true };
  }

  /**
   * 汇总一组分录（每项形如 {debit, credit}，值为 parseAmount 的结果）。
   * 合计只在所有分录都填完整时才可能判为平衡；存在无效金额或未填完时分录差额
   * 不会被当成「已校验通过」。
   */
  function summarize(rows, options = {}) {
    const messages = options.messages || MESSAGES;
    let debitTotal = 0;
    let creditTotal = 0;
    let incomplete = 0;
    let offsetting = 0;
    let broken = false;
    const entries = rows.map(({ debit, credit }) => {
      if (debit.kind === "ok") debitTotal += debit.cents;
      if (credit.kind === "ok") creditTotal += credit.cents;
      if (debit.kind === "error" || credit.kind === "error") broken = true;
      const summary = entrySummary(debit, credit, messages);
      if (!summary.complete) incomplete += 1;
      if (summary.state === "unbalanced") offsetting += 1;
      return summary;
    });

    const difference = debitTotal - creditTotal;
    const entered = rows.filter(({ debit, credit }) => debit.kind === "ok" || credit.kind === "ok").length;
    let debitText = formatCents(debitTotal);
    let creditText = formatCents(creditTotal);
    if (broken || (rows.length && entered === 0)) {
      // 存在非法金额时，未通过解析的输入不计入合计；此时合计必须显示为不可用，
      // 不能把非法输入静默当成 0.00 显示成「借方合计 0.00」。
      debitText = "—";
      creditText = "—";
    }

    let state;
    let diffText;
    let hint = "";
    if (broken) {
      state = "invalid";
      diffText = "—";
      hint = "存在无效金额，合计暂不可用。";
    } else if (rows.length && entered === 0) {
      state = "empty";
      diffText = "—";
      hint = "尚未填写金额。";
    } else if (incomplete > 0) {
      state = "incomplete";
      diffText = formatCents(Math.abs(difference));
      hint = `尚有 ${incomplete} 笔业务未填写完整。`;
    } else if (difference !== 0) {
      state = "unbalanced";
      diffText = formatCents(Math.abs(difference));
      hint = "借贷合计不相等。";
    } else if (offsetting > 0) {
      // 整体差额为 0 但单笔不平，不能当作已平衡。
      state = "offset";
      diffText = "0.00";
      hint = "整体差额为 0，但仍有未平衡的分录。";
    } else {
      state = "balanced";
      diffText = "0.00";
    }
    return { entries, debitText, creditText, diffText, state, hint, difference, incomplete, offsetting };
  }

  const api = { parseAmount, formatCents, entrySummary, summarize, LIMITS, MESSAGES };
  if (typeof module === "object" && module && typeof module.exports === "object") {
    module.exports = api;
    return;
  }
  // 教师动态凭证工作台复用同一套整数分值算法；学生页行为不变。
  window.VoucherMath = api;

  const form = document.querySelector("form.a01-form");
  if (!form) return;
  const entries = Array.from(form.querySelectorAll(".a01-entry"));

  const amountField = (entry, side) => entry.querySelector(`input[name$="-${side}_amount"]`);
  const readAmount = (field) => parseAmount(field ? field.value : "");

  function flagField(field, reason) {
    if (!field) return;
    if (reason) {
      field.dataset.a01Error = reason;
      if (!field.hasAttribute("aria-invalid")) {
        field.setAttribute("aria-invalid", "true");
        field.dataset.a01Aria = "1";
      }
    } else {
      delete field.dataset.a01Error;
      if (field.dataset.a01Aria) {
        field.removeAttribute("aria-invalid");
        delete field.dataset.a01Aria;
      }
    }
  }

  function writeText(node, text) {
    if (node.textContent !== text) node.textContent = text;
  }

  function render() {
    const rows = entries.map((entry) => {
      const debitField = amountField(entry, "debit");
      const creditField = amountField(entry, "credit");
      const debit = readAmount(debitField);
      const credit = readAmount(creditField);
      flagField(debitField, debit.kind === "error" ? debit.reason : "");
      flagField(creditField, credit.kind === "error" ? credit.reason : "");
      return { debit, credit };
    });
    const summary = summarize(rows);

    entries.forEach((entry, index) => {
      const badge = entry.querySelector("[data-a01-balance]");
      if (!badge) return;
      const item = summary.entries[index];
      if (badge.dataset.state !== item.state) badge.dataset.state = item.state;
      writeText(badge, item.text);
    });

    for (const [key, value] of Object.entries({ debit: summary.debitText, credit: summary.creditText })) {
      const node = document.querySelector(`[data-a01-total="${key}"]`);
      if (node) writeText(node, value);
    }
    const differenceNode = document.querySelector('[data-a01-total="diff"]');
    if (differenceNode) {
      if (differenceNode.dataset.state !== summary.state) differenceNode.dataset.state = summary.state;
      writeText(differenceNode, summary.diffText);
    }
    const hintNode = document.querySelector("[data-a01-hint]");
    if (hintNode) {
      hintNode.hidden = summary.hint === "";
      writeText(hintNode, summary.hint);
    }
  }

  // 服务端渲染的错误列表紧跟在控件之后，这里补上 aria-invalid 供读屏使用。
  function markInvalid() {
    for (const list of form.querySelectorAll(".errorlist")) {
      const field = list.parentElement?.querySelector("input, select, textarea");
      if (field && !field.hasAttribute("aria-invalid")) field.setAttribute("aria-invalid", "true");
    }
  }

  render();
  markInvalid();
  form.addEventListener("input", render);
  form.addEventListener("change", render);
  window.addEventListener("pageshow", () => {
    render();
    markInvalid();
  });

  // 草稿恢复会直接写字段值而不派发 input，这里跟随自动保存的状态节点重算。
  const status = document.getElementById("draft-status");
  if (status && "MutationObserver" in window) {
    new MutationObserver(render).observe(status, {
      attributes: true,
      attributeFilter: ["data-state"],
      childList: true,
      characterData: true,
      subtree: true,
    });
  }
})();
