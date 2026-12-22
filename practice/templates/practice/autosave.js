(async () => {
  const form = document.getElementById("practice-draft");
  const controls = document.getElementById("draft-controls");
  const status = document.getElementById("draft-status");
  const retry = document.getElementById("draft-retry");
  const review = document.getElementById("draft-review");
  const restore = document.getElementById("draft-restore");
  const useServer = document.getElementById("draft-use-server");
  const compare = document.getElementById("draft-compare");
  const differences = document.getElementById("draft-differences");
  const result = document.getElementById("draft-result");
  const otherDrafts = document.getElementById("other-drafts");
  const otherDraft = document.getElementById("other-draft");
  const voucherFields = Array.from(form.querySelectorAll("input:not([type=hidden]), select"))
    .filter(field => field.name);
  const revision = form.elements.revision;
  const scope = form.dataset.storageKey;
  const messages = {
    dirty: "有未保存的修改",
    saving: "正在保存草稿…",
    queued: "草稿已进入队列，正在等待数据库确认…",
    saved: "已保存",
    failed: "尚未确认保存，请保留此页并重试。",
    invalid: "保存失败。请检查金额格式、科目和摘要长度。",
    conflict: "另一份草稿已保存到服务器。本标签页的修改仍保留，请加载服务器草稿后选择如何继续。",
    completed: "这份实训已完成。本标签页的待保存内容仍保留在本机。",
    recovery: "页面显示服务器草稿。你可以保留它，或用选中的本机草稿继续。",
  };
  const readFields = () => voucherFields.map(field => field.value);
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

  function makeId() {
    return Array.from(crypto.getRandomValues(new Uint32Array(4)),
      value => value.toString(16).padStart(8, "0")).join("");
  }

  function claim(key) {
    // A reload can reuse the ID after its old document closes. A cloned tab cannot
    // claim the same ID while the original editor still owns it.
    return new Promise(resolve => {
      navigator.locks.request(key, {ifAvailable: true}, lock => {
        resolve(Boolean(lock));
        if (lock) return new Promise(() => {}); // Released when the document closes.
      }).catch(() => resolve(false));
    });
  }

  async function openStorage() {
    const id = makeId();
    try {
      const previous = sessionStorage.getItem(scope);
      const inherited = /^[a-f0-9]{32}$/.test(previous || "") ? previous : id;
      const previousKey = scope + ":" + inherited;
      if (navigator.locks) {
        if (await claim(previousKey)) {
          sessionStorage.setItem(scope, inherited);
          return {storage: localStorage, key: previousKey};
        }
        const newKey = scope + ":" + id;
        if (inherited !== id && await claim(newKey)) {
          sessionStorage.setItem(scope, id);
          return {storage: localStorage, key: newKey};
        }
      }
    } catch {
      // Session storage below is isolated by the browser even without Web Locks.
    }
    try {
      const pointer = scope + ":tab";
      const oldKey = sessionStorage.getItem(pointer);
      const key = scope + ":" + id;
      const snapshot = oldKey?.startsWith(scope + ":") && sessionStorage.getItem(oldKey);
      if (snapshot) sessionStorage.setItem(key, snapshot);
      sessionStorage.setItem(pointer, key);
      if (snapshot) sessionStorage.removeItem(oldKey);
      return {storage: sessionStorage, key};
    } catch {
      localAvailable = false;
      return null;
    }
  }

  function readDraft(raw) {
    try {
      const draft = JSON.parse(raw);
      return Array.isArray(draft?.values) && draft.values.length === voucherFields.length &&
        draft.values.every(value => typeof value === "string") ? draft : null;
    } catch {
      return null;
    }
  }

  form.inert = true;
  const bucket = await openStorage();
  form.inert = false;

  function showOtherDrafts() {
    otherDrafts.hidden = true;
    if (dirty() || blocked) return;
    const selected = otherDraft.value;
    otherDraft.replaceChildren();
    try {
      for (const key of Object.keys(localStorage)) {
        if (key === bucket?.key || (key !== scope && !key.startsWith(scope + ":"))) continue;
        const draft = readDraft(localStorage.getItem(key));
        if (!draft || equal(draft.values, savedValues)) continue;
        const label = key === scope ? "旧版本草稿" : "本机草稿 " + key.slice(-6);
        const time = Number.isFinite(draft.savedAt) ? " · " + new Date(draft.savedAt).toLocaleString() : "";
        otherDraft.add(new Option(label + time, key));
      }
    } catch {
      return;
    }
    if (Array.from(otherDraft.options).some(option => option.value === selected)) otherDraft.value = selected;
    otherDrafts.hidden = otherDraft.options.length === 0;
  }

  function show(state) {
    status.dataset.state = state;
    status.textContent = messages[state];
    if (!localAvailable && state !== "saved") {
      status.textContent += " 本机草稿存储不可用，请保留此页。";
    }
    retry.hidden = !["failed", "invalid"].includes(state);
    review.hidden = state !== "conflict" || !localAvailable;
    restore.hidden = state !== "recovery";
    useServer.hidden = state !== "recovery";
    compare.hidden = state !== "recovery";
    result.hidden = state !== "completed";
    voucherFields.forEach(field => { field.disabled = state === "recovery"; });
    showOtherDrafts();
  }

  function remember() {
    if (!bucket) return;
    try {
      written = JSON.stringify({revision: revision.value, values: lastValues, savedAt: Date.now()});
      bucket.storage.setItem(bucket.key, written);
    } catch {
      localAvailable = false;
    }
  }

  function forget() {
    if (!bucket) return;
    try {
      if (written !== null && bucket.storage.getItem(bucket.key) === written) {
        bucket.storage.removeItem(bucket.key);
        written = null;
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
        let response = await fetch(form.dataset.autosave, {
          method: "POST",
          body: data,
          redirect: "error",
          signal: AbortSignal.timeout(12000),
        });
        let reply = await response.json();
        if (response.status === 202 && reply.status === "queued") {
          show("queued");
          const check = new URLSearchParams({
            ticket: reply.ticket,
            csrfmiddlewaretoken: data.get("csrfmiddlewaretoken"),
          });
          const timeout = AbortSignal.timeout(20000);
          for (let delay = 350; reply.status === "queued"; delay = Math.min(delay * 2, 2000)) {
            await new Promise(resolve => setTimeout(resolve, delay));
            response = await fetch(form.dataset.confirm, {
              method: "POST", body: check, redirect: "error", signal: timeout,
            });
            reply = await response.json();
          }
        }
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
    voucherFields.forEach((field, index) => { field.value = values[index]; });
    changed();
  }

  function offerRecovery(draft, own) {
    recovery = {draft, own};
    blocked = "recovery";
    differences.replaceChildren();
    voucherFields.forEach((field, index) => {
      const localValue = draft.values[index];
      if (localValue === field.value) return;
      const entry = document.createElement("li");
      const business = field.closest("section").getAttribute("aria-labelledby").replace("source-", "");
      const label = field.labels[0].textContent;
      const display = value => field instanceof HTMLSelectElement
        ? Array.from(field.options).find(option => option.value === value)?.text || "空"
        : value || "空";
      entry.textContent = `${business} ${label} 本机「${display(localValue)}」，服务器「${display(field.value)}」`;
      differences.append(entry);
    });
    show("recovery");
  }

  controls.hidden = false;
  show("saved");
  try {
    const raw = bucket?.storage.getItem(bucket.key);
    const draft = readDraft(raw);
    if (draft && savedValues !== null) {
      written = raw;
      if (equal(draft.values, savedValues)) {
        forget();
      } else if (draft.revision === revision.value) {
        restoreValues(draft.values);
      } else {
        offerRecovery(draft, true);
      }
    }
  } catch {
    localAvailable = false;
  }
  if (savedValues === null) {
    remember();
    if (revision.value && revision.value !== form.dataset.serverRevision) blocked = "conflict";
    show(blocked || "dirty");
  }

  form.addEventListener("input", changed);
  form.addEventListener("change", changed);
  retry.addEventListener("click", () => {
    blocked = null;
    if (dirty()) save();
    else show("saved");
  });
  review.addEventListener("click", () => {
    departing = true;
    window.location.reload();
  });
  restore.addEventListener("click", () => {
    if (window.confirm("恢复将用本机草稿替换页面中的内容，并按当前版本保存。确定恢复吗？")) {
      const {draft} = recovery;
      recovery = null;
      blocked = null;
      show("saved");
      restoreValues(draft.values);
    }
  });
  useServer.addEventListener("click", () => {
    if (recovery.own && !window.confirm("保留服务器草稿并清除本标签页的待保存内容？")) return;
    if (recovery.own) forget();
    recovery = null;
    blocked = null;
    show("saved");
  });
  document.getElementById("draft-import").addEventListener("click", () => {
    try {
      const draft = readDraft(localStorage.getItem(otherDraft.value));
      if (draft) offerRecovery(draft, false);
      else showOtherDrafts();
    } catch {
      showOtherDrafts();
    }
  });
  window.addEventListener("storage", event => {
    if (event.key === scope || event.key?.startsWith(scope + ":")) showOtherDrafts();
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
