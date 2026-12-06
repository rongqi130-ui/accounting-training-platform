(() => {
  const form = document.querySelector("[data-draft-form]");
  const scoringTest = form?.hasAttribute("data-score-test");
  let dirty = false;
  let submitting = false;
  if (form) {
    const status = document.createElement("p");
    status.className = "meta";
    status.setAttribute("role", "status");
    form.prepend(status);
    const fingerprint = () => JSON.stringify(Array.from(new FormData(form), ([key, value]) => [
      key, typeof value === "string" ? value : [value.name, value.size, value.lastModified],
    ]));
    const initial = fingerprint();
    const refresh = () => {
      dirty = form.hasAttribute("data-unsaved") || fingerprint() !== initial;
      status.textContent = scoringTest ? (dirty ? "测试答案等待计算。" : "结果仅供本次教师测试。")
        : (dirty ? "当前有未保存的修改。" : "当前没有未保存的修改。");
    };
    refresh();
    form.addEventListener("change", refresh);
    form.addEventListener("input", refresh);
    const add = form.querySelector("[data-add-line]");
    if (add) {
      const total = form.elements["lines-TOTAL_FORMS"];
      const limit = Number(scoringTest ? form.dataset.lineLimit : form.elements["lines-MAX_NUM_FORMS"].value);
      const count = form.querySelector("[data-line-count]");
      const updateButton = () => {
        add.disabled = Number(total.value) >= limit;
        if (count) count.textContent = `已添加 ${total.value} / ${limit} 行`;
      };
      updateButton();
      form.addEventListener("score-line-removed", () => {
        updateButton();
        refresh();
      });
      add.addEventListener("click", () => {
        const row = form.querySelector("[data-empty-line]").content.cloneNode(true);
        row.querySelectorAll("[id], [name], [for]").forEach(element => {
          for (const attr of ["id", "name", "for"]) {
            if (element.hasAttribute(attr)) {
              element.setAttribute(attr, element.getAttribute(attr).replaceAll("__prefix__", total.value));
            }
          }
        });
        const first = row.querySelector("select");
        form.querySelector("[data-line-rows]").append(row);
        total.value = Number(total.value) + 1;
        const number = first?.closest("[data-entry-line]").querySelector("[data-line-number]");
        if (number) number.textContent = total.value;
        updateButton();
        refresh();
        first?.focus();
      });
    }
    window.addEventListener("beforeunload", event => {
      if (dirty && !submitting) {
        event.preventDefault();
        event.returnValue = "";
      }
    });
    window.addEventListener("pageshow", () => { submitting = false; });
  }
  document.addEventListener("submit", event => {
    const confirmation = event.submitter?.dataset.confirm || event.target.dataset.confirm;
    if (dirty && event.target !== form && !window.confirm("当前修改尚未保存，仍要执行此操作吗？")) {
      event.preventDefault();
      return;
    }
    if (confirmation && !window.confirm(confirmation)) {
      event.preventDefault();
      return;
    }
    submitting = true;
    if (event.target === form) form.querySelector("[role=status]").textContent = scoringTest
      ? "正在计算得分…" : "正在保存草稿…";
  });
})();
