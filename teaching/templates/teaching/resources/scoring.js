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

  function cents(field) {
    const value = field.value.replace(/^[ \t]+|[ \t]+$/g, "");
    if (!value || field.validity.patternMismatch) return null;
    const [whole, fraction = ""] = value.split(".");
    return BigInt(whole || "0") * 100n + BigInt(fraction.padEnd(2, "0"));
  }

  function weightCents(field) {
    const value = cents(field);
    field.setCustomValidity(value !== null && value > 10000n ? "权重须在 0 至 100 之间。" : "");
    return value !== null && value <= 10000n ? value : null;
  }

  const display = value => (value / 100n) + "." + String(value % 100n).padStart(2, "0");
  const sum = values => values.reduce((total, value) => total + (value ?? 0n), 0n);

  function show(node, text, valid) {
    node.textContent = text;
    node.classList.toggle("score-invalid", !valid);
  }

  function renderWeights(node, values) {
    const complete = values.every(value => value !== null);
    const weight = sum(values);
    show(node, display(weight) + "%" + (complete ? "" : " · 待核对"), complete && weight === 10000n);
  }

  function refresh() {
    const global = keys.map(key => weightCents(form.elements[key]));
    renderWeights(defaultSum, global);
    for (const row of rows) {
      row.weights.forEach(({input, inherited}, index) => {
        input.disabled = !row.override.checked;
        input.hidden = !row.override.checked;
        inherited.hidden = row.override.checked;
        inherited.textContent = global[index] === null ? "—" : display(global[index]);
      });
      renderWeights(row.sum, row.override.checked ? row.weights.map(field => weightCents(field.input)) : global);
    }
    if (maximumSum) {
      const parts = rows.map(row => cents(row.maximum));
      const complete = parts.every(part => part !== null && part > 0n);
      const totalPoints = cents(total);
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
      const totalPoints = cents(total);
      const count = BigInt(rows.length);
      const valid = totalPoints !== null && totalPoints >= count;
      note.hidden = valid;
      if (!valid) {
        note.textContent = total.validity.patternMismatch
          ? total.title
          : "请填写足以给每笔业务分配至少 0.01 分的案例总分。";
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
