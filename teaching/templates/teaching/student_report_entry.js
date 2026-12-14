(() => {
  const form = document.getElementById("report-draft");
  const feedback = document.getElementById("report-save-status");
  const refresh = document.getElementById("report-refresh");
  const back = document.getElementById("report-back");
  const fields = Array.from(form.querySelectorAll("input[inputmode=decimal]"));
  const original = JSON.parse(document.getElementById("report-saved-amounts").textContent);
  const storageKey = form.dataset.storage;
  let revision = Number(form.dataset.revision);
  let timer;
  let changed = false;
  let conflict = false;
  let pending;

  const values = () => Object.assign({}, original, Object.fromEntries(fields.map(input => [input.name, input.value.trim()])));

  function remember() {
    try {
      sessionStorage.setItem(storageKey, JSON.stringify({revision, amounts: values()}));
    } catch {
      // The saved server draft remains available if the browser disallows storage.
    }
  }

  function save() {
    clearTimeout(timer);
    if (pending) return pending;
    if (conflict || !changed) return Promise.resolve(!conflict);
    const amounts = values();
    changed = false;
    feedback.textContent = "正在保存编表草稿…";
    let saved = false;
    pending = (async () => {
      try {
        const response = await fetch(location.pathname, {
          method: "POST",
          credentials: "same-origin",
          headers: {"Content-Type": "application/json", "X-CSRFToken": form.elements.csrfmiddlewaretoken.value},
          body: JSON.stringify({revision, amounts})
        });
        if (response.redirected) throw new Error("登录已失效，请重新登录后继续。");
        const data = await response.json();
        if (!response.ok) {
          if (response.status === 409) {
            conflict = true;
            refresh.hidden = false;
          }
          throw new Error(data.errors?.[0] || "当前无法保存编表草稿。");
        }
        if (!Number.isSafeInteger(data.revision)) throw new Error("未能确认保存结果。");
        revision = data.revision;
        if (changed) remember();
        else {
          try { sessionStorage.removeItem(storageKey); } catch {}
        }
        saved = true;
        feedback.textContent = changed ? "仍有改动待保存" : "编表草稿已保存";
        return true;
      } catch (error) {
        changed = true;
        feedback.textContent = error.message;
        return false;
      }
    })().finally(() => {
      pending = null;
      if (saved && changed && !conflict) {
        clearTimeout(timer);
        timer = setTimeout(save, 100);
      }
    });
    return pending;
  }

  function schedule() {
    changed = true;
    remember();
    if (conflict) return;
    feedback.textContent = "等待自动保存…";
    clearTimeout(timer);
    timer = setTimeout(save, 650);
  }

  try {
    const local = JSON.parse(sessionStorage.getItem(storageKey));
    if (local?.amounts) {
      for (const field of fields) {
        if (typeof local.amounts[field.name] === "string") field.value = local.amounts[field.name];
      }
      if (local.revision === revision) schedule();
      else {
        conflict = changed = true;
        refresh.hidden = false;
        feedback.textContent = "服务器版本已更新。当前保留本页输入，可复制后重新载入服务器草稿。";
      }
    }
  } catch {}

  form.addEventListener("input", schedule);
  form.addEventListener("submit", event => {
    event.preventDefault();
    save();
  });
  back.addEventListener("click", async event => {
    if (!changed && !pending) return;
    event.preventDefault();
    while (changed || pending) {
      if (!await save()) return;
    }
    location.assign(back.href);
  });
  refresh.addEventListener("click", () => {
    if (!window.confirm("重新载入服务器草稿会丢弃本页尚未保存的金额。")) return;
    try { sessionStorage.removeItem(storageKey); } catch {}
    changed = false;
    location.reload();
  });
  window.addEventListener("beforeunload", event => {
    if (!changed && !pending) return;
    event.preventDefault();
    event.returnValue = "";
  });
  window.addEventListener("pageshow", event => {
    if (event.persisted && !changed && !pending) location.reload();
  });
})();
