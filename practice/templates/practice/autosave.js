(() => {
  const form = document.getElementById("practice-draft");
  const controls = document.getElementById("draft-controls");
  const status = document.getElementById("draft-status");
  const retry = document.getElementById("draft-retry");
  const restore = document.getElementById("draft-restore");
  const revision = form.elements.revision;
  const fields = Array.from(form.querySelectorAll("input:not([type=hidden]), select"));
  const storageKey = form.dataset.storageKey;
  const messages = {
    dirty: "有未保存的修改",
    saving: "正在保存草稿…",
    saved: "已保存",
    failed: "保存失败。请检查网络或登录状态后重试。",
    invalid: "保存失败。请检查金额格式、科目和摘要长度。",
    conflict: "保存冲突。服务器已有更新，请在新标签页核对，或刷新后恢复本机草稿。",
    completed: "这份实训已完成。刷新可查看正式结果。",
    recovery: "本机有一份尚未确认保存的草稿，请核对当前版本后选择是否恢复。",
  };
  const readFields = () => fields.map(field => field.value);
  const equal = (left, right) => right !== null && left.every((value, index) => value === right[index]);
  let lastValues = readFields();
  let savedValues = form.hasAttribute("data-bound") ? null : lastValues;
  let inFlight = null;
  let unconfirmed = null;
  let timer;
  let blocked = null;
  let busy = false;
  let departing = false;
  let localAvailable = true;
  let written = null;
  let recovery = null;

  function show(state) {
    status.dataset.state = state;
    status.textContent = messages[state];
    if (!localAvailable && state !== "saved") {
      status.textContent += " 本机草稿存储不可用，请保留此页。";
    }
    retry.hidden = !["failed", "invalid"].includes(state);
    restore.hidden = state !== "recovery";
  }

  function remember() {
    try {
      written = JSON.stringify({revision: revision.value, values: lastValues});
      localStorage.setItem(storageKey, written);
    } catch {
      localAvailable = false;
    }
  }

  function forget() {
    try {
      if (written !== null && localStorage.getItem(storageKey) === written) {
        localStorage.removeItem(storageKey);
      }
    } catch {
      localAvailable = false;
    }
  }

  function dirty() {
    return unconfirmed !== null || !equal(lastValues, savedValues);
  }

  function schedule() {
    clearTimeout(timer);
    if (!blocked && !busy && dirty()) {
      timer = setTimeout(() => save(), 1500);
    }
  }

  function save() {
    if (inFlight) return inFlight;
    if (blocked || !dirty()) return Promise.resolve(!blocked);
    const snapshot = unconfirmed?.values ?? lastValues;
    const data = unconfirmed?.data ?? new FormData(form);
    if (unconfirmed) data.set("replay", "1");
    show("saving");
    inFlight = Promise.resolve().then(async () => {
      try {
        const response = await fetch(form.dataset.autosave, {
          method: "POST",
          body: data,
          redirect: "error",
          signal: AbortSignal.timeout(12000),
        });
        const reply = await response.json();
        if (!response.ok || reply.status !== "saved" || reply.revision !== Number(revision.value) + 1) {
          blocked = ["conflict", "completed", "invalid"].includes(reply.status) ? reply.status : "failed";
          unconfirmed = blocked === "failed" ? {values: snapshot, data} : null;
          show(blocked);
          return false;
        }
        revision.value = String(reply.revision);
        unconfirmed = null;
        savedValues = snapshot;
        if (dirty()) remember();
        else forget();
        show(dirty() ? "dirty" : "saved");
        return true;
      } catch {
        unconfirmed = {values: snapshot, data};
        blocked = "failed";
        show(blocked);
        return false;
      } finally {
        inFlight = null;
        schedule();
      }
    });
    return inFlight;
  }

  async function flush() {
    clearTimeout(timer);
    while (inFlight || (dirty() && !blocked)) {
      if (!await save()) break;
    }
    return !blocked && !dirty();
  }

  function changed() {
    const current = readFields();
    if (equal(current, lastValues)) return;
    lastValues = current;
    if (blocked === "invalid") blocked = null;
    if (dirty() || inFlight || blocked) remember();
    else forget();
    show(blocked || (inFlight ? "saving" : dirty() ? "dirty" : "saved"));
    schedule();
  }

  async function navigate(proceed, action) {
    if (busy) return;
    busy = true;
    changed();
    try {
      if (blocked === "failed" || blocked === "invalid") blocked = null;
      const saved = await flush();
      if (saved || (blocked === "invalid" && action === "submit") ||
          (action === "leave" && window.confirm(
            "草稿尚未保存到服务器。确定离开此页吗？"
          ))) {
        departing = true;
        proceed();
      }
    } finally {
      busy = false;
      schedule();
    }
  }

  function restoreValues(values) {
    fields.forEach((field, index) => { field.value = values[index]; });
    changed();
  }

  controls.hidden = false;
  try {
    const raw = localStorage.getItem(storageKey);
    recovery = JSON.parse(raw);
    if (recovery?.values?.length === fields.length &&
        Array.isArray(recovery.values) && recovery.values.every(value => typeof value === "string")) {
      if (equal(recovery.values, savedValues)) {
        written = raw;
        forget();
      } else if (!form.hasAttribute("data-bound") && recovery.revision === revision.value) {
        restoreValues(recovery.values);
      } else if (!form.hasAttribute("data-bound")) {
        show("recovery");
      }
    }
  } catch {
    localAvailable = false;
  }
  if (savedValues === null) {
    remember();
    show("dirty");
  }

  form.addEventListener("input", changed);
  form.addEventListener("change", changed);
  retry.addEventListener("click", () => {
    blocked = null;
    if (dirty()) save();
    else show("saved");
  });
  restore.addEventListener("click", () => {
    if (window.confirm("恢复将用本机草稿替换页面中的内容，并按当前版本保存。确定恢复吗？")) {
      restoreValues(recovery.values);
    }
  });
  window.addEventListener("online", () => {
    if (blocked === "failed") retry.click();
  });
  window.addEventListener("beforeunload", event => {
    if (!departing && (dirty() || inFlight)) {
      event.preventDefault();
      event.returnValue = "";
    }
  });
  window.addEventListener("pageshow", () => { departing = false; });

  document.addEventListener("click", event => {
    const link = event.target.closest("a[href]");
    if (!link || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey ||
        event.shiftKey || event.altKey || (link.target && link.target !== "_self") ||
        link.hasAttribute("download") || link.getAttribute("href").startsWith("#")) return;
    if (!inFlight && !dirty()) return;
    event.preventDefault();
    navigate(() => { window.location.assign(link.href); }, "leave");
  });

  document.addEventListener("submit", event => {
    if (event.target === form) {
      event.preventDefault();
      const action = event.submitter?.value || "submit";
      navigate(() => {
        if (action === "save") {
          window.location.assign(form.dataset.home);
        } else {
          const input = document.createElement("input");
          input.type = "hidden";
          input.name = "action";
          input.value = "submit";
          form.append(input);
          form.submit();
        }
      }, action);
    } else if (event.target.getAttribute("action") === form.dataset.logout && (dirty() || inFlight)) {
      event.preventDefault();
      navigate(() => event.target.submit(), "leave");
    }
  });
})();
