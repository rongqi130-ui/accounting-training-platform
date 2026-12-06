(() => {
  const form = document.querySelector(".score-editor");
  const total = form.elements.total;
  const keys = ["account", "direction", "amount"];
  const rowElements = Array.from(form.querySelectorAll("[data-scoring-row]"));
  const rows = rowElements.map(row => ({
    maximum: row.querySelector('input[name$="-maximum"]'),
    override: row.querySelector('input[name$="-override"]'),
    weights: Array.from(row.querySelectorAll("[data-row-weight]"), cell => ({
      input: cell.querySelector("input"), inherited: cell.querySelector("[data-inherited]"),
    })),
    sum: row.querySelector("[data-weight-sum]"),
  }));
  const defaultSum = form.querySelector("[data-default-sum]");
  const maximumSum = form.querySelector("[data-max-sum]");
  const allocation = form.querySelector("[data-equal-points]");
  const note = form.querySelector("[data-allocation-note]");

  function cents(value) {
    if (!/^(?:\d{1,12}(?:\.\d{0,2})?|\.\d{1,2})$/.test(value)) return null;
    const [whole, fraction = ""] = value.split(".");
    return BigInt(whole || "0") * 100n + BigInt(fraction.padEnd(2, "0"));
  }

  const display = value => (value / 100n) + "." + String(value % 100n).padStart(2, "0");
  const sum = values => values.reduce((total, value) => total + (value ?? 0n), 0n);

  function show(node, text, valid) {
    node.textContent = text;
    node.classList.toggle("score-invalid", !valid);
  }

  function renderWeights(node, values) {
    const complete = values.every(value => value !== null && value <= 10000n);
    const weight = sum(values);
    show(node, display(weight) + "%" + (complete ? "" : " · 待核对"), complete && weight === 10000n);
  }

  function refresh() {
    const global = keys.map(key => cents(form.elements[key].value));
    renderWeights(defaultSum, global);
    for (const row of rows) {
      row.weights.forEach(({input, inherited}, index) => {
        input.disabled = !row.override.checked;
        input.hidden = !row.override.checked;
        inherited.hidden = row.override.checked;
        inherited.textContent = global[index] === null ? "—" : display(global[index]);
      });
      renderWeights(row.sum, row.override.checked ? row.weights.map(field => cents(field.input.value)) : global);
    }
    if (maximumSum) {
      const parts = rows.map(row => cents(row.maximum.value));
      const complete = parts.every(part => part !== null && part > 0n);
      const totalPoints = cents(total.value);
      const allocated = sum(parts);
      show(maximumSum, display(allocated) + " / " + (totalPoints === null ? "—" : display(totalPoints))
        + (complete ? "" : " · 待核对"), complete && allocated === totalPoints);
    }
  }

  for (const row of rows) {
    row.override.addEventListener("change", () => {
      if (row.override.checked && row.weights.every(field => field.input.value === "")) {
        row.weights.forEach((field, index) => { field.input.value = form.elements[keys[index]].value; });
      }
      refresh();
    });
  }
  if (allocation) {
    allocation.hidden = false;
    allocation.addEventListener("click", () => {
      const totalPoints = cents(total.value);
      const count = BigInt(rows.length);
      const valid = totalPoints !== null && totalPoints >= count;
      note.hidden = valid;
      if (!valid) {
        note.textContent = "请填写足以给每笔业务分配至少 0.01 分的案例总分。";
        return;
      }
      rows.forEach((row, index) => {
        row.maximum.value = display(totalPoints / count + (BigInt(index) < totalPoints % count ? 1n : 0n));
      });
      form.dispatchEvent(new Event("input", {bubbles: true}));
    });
  }
  form.addEventListener("input", refresh);
  form.addEventListener("change", refresh);
  refresh();
})();
