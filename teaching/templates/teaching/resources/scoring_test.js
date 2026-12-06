(() => {
  const form = document.querySelector("[data-score-test]");
  const threshold = Number(form.dataset.compactThreshold);
  const fields = form.dataset.compactFields.split(" ");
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
