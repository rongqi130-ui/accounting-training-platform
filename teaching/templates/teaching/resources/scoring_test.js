(() => {
  const form = document.querySelector("[data-score-test]");
  const threshold = Number(form.dataset.compactThreshold);
  const fields = form.dataset.compactFields.split(" ");
  const lineRows = form.querySelector("[data-line-rows]");

  form.addEventListener("change", ({target}) => {
    if (!target.matches('input[name$="-DELETE"]:checked')) return;
    const line = target.closest("[data-entry-line]");
    const next = line.nextElementSibling || line.previousElementSibling;
    line.remove();
    // The formset receives consecutive indices, including after removal from a full form.
    const rows = Array.from(lineRows.children);
    rows.forEach((row, index) => {
      row.querySelector("[data-line-number]").textContent = index + 1;
      row.querySelectorAll("[id], [name], [for], [aria-describedby], [aria-labelledby]").forEach(element => {
        for (const name of ["id", "name", "for", "aria-describedby", "aria-labelledby"]) {
          const value = element.getAttribute(name);
          if (value !== null) element.setAttribute(name, value.replace(/lines-\d+-/g, `lines-${index}-`));
        }
      });
    });
    form.elements["lines-TOTAL_FORMS"].value = rows.length;
    const initial = form.elements["lines-INITIAL_FORMS"];
    initial.value = Math.min(Number(initial.value), rows.length);
    form.dispatchEvent(new Event("score-line-removed"));
    (next?.querySelector("select") || form.querySelector("[data-add-line]")).focus();
  });

  form.addEventListener("formdata", ({formData}) => {
    const count = Number(formData.get("lines-TOTAL_FORMS"));
    if (count <= threshold) return;
    // Keep large formsets within Django's request field budget.
    const rows = Array.from({length: count}, (_, index) => fields.map(field => {
      const name = `lines-${index}-${field}`;
      const value = formData.get(name) ?? "";
      formData.delete(name);
      return value;
    }));
    formData.set("lines-payload", JSON.stringify(rows));
  });
})();
