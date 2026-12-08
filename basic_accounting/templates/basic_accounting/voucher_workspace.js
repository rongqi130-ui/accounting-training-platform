/* A01 凭证录入工作台的展示层辅助：借贷差额、页内合计与错误字段标记。
 *
 * 只读表单当前值并写回展示节点，不修改字段值、不拦截提交、不参与保存；
 * 自动保存（practice/autosave.js）保持原样，这里只在其状态节点变化时重算。
 */
(() => {
  const form = document.querySelector("form.a01-form");
  if (!form) return;
  const entries = Array.from(form.querySelectorAll(".a01-entry"));

  const readAmount = (entry, side) => {
    const field = entry.querySelector(`input[name$="-${side}_amount"]`);
    const text = (field?.value || "").replace(/[\s,]/g, "");
    if (!text) return null;
    const value = Number(text);
    return Number.isFinite(value) ? value : null;
  };
  const money = (value) => value.toFixed(2);

  function render() {
    let debitTotal = 0;
    let creditTotal = 0;
    for (const entry of entries) {
      const debit = readAmount(entry, "debit");
      const credit = readAmount(entry, "credit");
      debitTotal += debit ?? 0;
      creditTotal += credit ?? 0;
      const badge = entry.querySelector("[data-a01-balance]");
      if (!badge) continue;
      let state;
      let text;
      if (debit === null && credit === null) {
        state = "empty";
        text = "借贷未填写";
      } else if (debit !== null && credit !== null && Math.abs(debit - credit) < 0.005) {
        state = "balanced";
        text = `借贷平衡 ${money(debit)}`;
      } else {
        state = "unbalanced";
        text = `差额 ${money(Math.abs((debit ?? 0) - (credit ?? 0)))}`;
      }
      if (badge.dataset.state !== state) badge.dataset.state = state;
      if (badge.textContent !== text) badge.textContent = text;
    }
    const difference = Math.abs(debitTotal - creditTotal);
    const totals = {
      debit: money(debitTotal),
      credit: money(creditTotal),
      diff: money(difference),
    };
    for (const [key, value] of Object.entries(totals)) {
      const node = document.querySelector(`[data-a01-total="${key}"]`);
      if (!node) continue;
      if (node.textContent !== value) node.textContent = value;
      if (key === "diff") node.dataset.state = difference < 0.005 ? "balanced" : "unbalanced";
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
  window.addEventListener("pageshow", () => { render(); markInvalid(); });

  // 草稿恢复会直接写字段值而不派发 input，这里跟随自动保存的状态节点重算。
  const status = document.getElementById("draft-status");
  if (status && "MutationObserver" in window) {
    new MutationObserver(render).observe(status, {
      attributes: true, attributeFilter: ["data-state"], childList: true, characterData: true, subtree: true,
    });
  }
})();
