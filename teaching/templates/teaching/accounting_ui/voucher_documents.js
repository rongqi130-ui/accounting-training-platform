/* P05: the panel presents context data and delegates reference changes to P03. */
(() => {
  "use strict";

  const businesses = {
    purchase: "购入", sale: "销售", receipt: "收款", payment: "付款",
    expense: "费用", transfer: "内部划转", other: "其他",
  };
  const dateAndNumber = [["date", "单据日期"], ["number", "单据编号"]];
  const parties = [["payer", "付款方"], ["payee", "收款方"], ["purpose", "用途"], ["amount", "金额（元）"]];
  const documents = {
    bank: ["银行回单", parties],
    receipt: ["收据", parties],
    expense: ["费用报销单", [["applicant", "报销人"], ["department", "所属部门"],
      ["item", "项目或品名"], ["amount", "金额（元）"]]],
    invoice: ["发票教学模板", [["seller", "销售方"], ["buyer", "购买方"],
      ["item", "项目或品名"], ["amount", "金额（元）"]]],
    stock: ["入库单", [["warehouse", "仓库"], ["item", "项目或品名"],
      ["quantity", "入库数量"], ["unit", "单位"]]],
  };
  const attachmentTypes = new Set(["application/pdf", "image/png", "image/jpeg"]);

  // I7-04: the three steps are reported separately, because only images give
  // the page a real "painted" signal. Chrome's native PDF viewer draws inside
  // an out-of-process plugin and exposes no first-paint event, so the copy
  // stops at "handed to the browser viewer" instead of claiming a render.
  const ATTACHMENT_STATE = {
    requesting: "正在读取附件…",
    received: "附件已取得，正在交给浏览器预览…",
    handed: "附件已交给浏览器内置 PDF 查看器。页面是否已显示取决于浏览器，若下方为空白，可重试或在新标签打开。",
    container: "PDF 预览容器已加载。页面是否已显示取决于浏览器，若下方为空白，可重试或在新标签打开。",
    painted: "附件已加载。",
    unsupported: "当前浏览器无法在页面内预览 PDF，可在新标签打开或下载附件。",
    failed: "附件预览失败。可重试或通过授权地址下载附件。",
  };

  function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text != null) element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function fields(entries) {
    const list = node("dl", null, "au-source-fields");
    for (const [label, value] of entries) {
      list.append(node("dt", label), node("dd", value == null || value === "" ? "—" : String(value)));
    }
    return list;
  }

  function attachmentPreview(byId, contextUrl) {
    const dialog = byId("attachment-dialog");
    const status = byId("attachment-status");
    const content = byId("attachment-content");
    const close = byId("attachment-close");
    const retry = byId("attachment-retry");
    const zoomOut = byId("attachment-zoom-out");
    const zoomIn = byId("attachment-zoom-in");
    const open = byId("attachment-open");
    const download = byId("attachment-download");
    let preview = null;
    let controller = null;
    let blobUrl = null;
    let image = null;
    let zoom = 1;

    function setStatus(state, level = "") {
      status.textContent = ATTACHMENT_STATE[state] || "";
      status.dataset.state = state;
      status.className = level ? "au-attachment-status au-" + level : "au-attachment-status";
    }

    function clear() {
      controller?.abort();
      controller = null;
      content.replaceChildren();
      if (blobUrl) URL.revokeObjectURL(blobUrl);
      blobUrl = image = null;
      zoom = 1;
      content.hidden = zoomOut.hidden = zoomIn.hidden = true;
    }

    function scale(factor) {
      zoom = Math.max(0.5, Math.min(3, factor));
      image.style.width = Math.min(image.naturalWidth, content.clientWidth - 2) * zoom + "px";
    }

    async function load() {
      clear();
      if (document.activeElement === retry) close.focus();
      retry.hidden = true;
      setStatus("requesting");
      const { url, name, type } = preview;
      const request = new AbortController();
      controller = request;
      const timeout = setTimeout(() => request.abort(), 15000);
      const current = () => dialog.open && controller === request;
      try {
        const response = await fetch(url, {
          credentials: "same-origin", cache: "no-store", redirect: "error", signal: request.signal,
        });
        const mime = response.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase();
        if (!response.ok || mime !== type) throw new Error("Unexpected attachment response");
        const blob = await response.blob();
        if (!blob.size) throw new Error("Empty attachment");
        if (!current()) return;
        setStatus("received");
        if (type === "application/pdf" && navigator.pdfViewerEnabled === false) {
          setStatus("unsupported");
          return;
        }
        blobUrl = URL.createObjectURL(blob);
        const media = node(type === "application/pdf" ? "iframe" : "img");
        if (type === "application/pdf") {
          media.title = name;
        } else {
          media.alt = name;
        }
        media.src = blobUrl;
        if (type === "application/pdf") {
          // The iframe's load event reports that the container took the
          // document, not that a page was painted. No further claim is made.
          media.addEventListener("load", () => {
            if (current()) setStatus("container");
          }, {once: true});
        } else {
          await media.decode();
        }
        if (!current()) return;
        content.hidden = false;
        content.replaceChildren(media);
        content.scrollTo(0, 0);
        if (type !== "application/pdf") {
          image = media;
          scale(1);
          zoomIn.hidden = zoomOut.hidden = false;
          setStatus("painted");
        } else {
          setStatus("handed");
          retry.hidden = false;
        }
      } catch {
        if (!current()) return;
        clear();
        setStatus("failed", "error");
        retry.hidden = false;
      } finally {
        clearTimeout(timeout);
      }
    }

    retry.onclick = load;
    close.onclick = () => dialog.close();
    zoomOut.onclick = () => scale(zoom - 0.25);
    zoomIn.onclick = () => scale(zoom + 0.25);
    dialog.addEventListener("close", () => {
      if (dialog.open) return;
      clear();
      const opener = preview?.opener;
      preview = null;
      if (opener?.getClientRects().length) opener.focus({ preventScroll: true });
      else byId("source-panel").querySelector("summary").focus();
    });

    return {
      supports(attachment) {
        return Number.isSafeInteger(attachment?.id) && attachment.id > 0
          && attachmentTypes.has(attachment.content_type);
      },
      show(attachment, opener) {
        // The authorized context supplies an integer id, never an attachment URL.
        const url = new URL("../attachments/" + attachment.id + "/", new URL(contextUrl, location.href));
        const name = attachment.name || "原始单据附件";
        preview = { url, name, type: attachment.content_type, opener };
        byId("attachment-title").textContent = name;
        open.href = download.href = url.href;
        download.download = name;
        dialog.showModal();
        load();
      },
    };
  }

  function create({ byId, contextUrl, fieldsLocked, getReferences, changeReference }) {
    const list = byId("docs-list");
    const summary = byId("docs-summary");
    const selection = byId("business-selection");
    const preview = attachmentPreview(byId, contextUrl);

    function sync() {
      const references = new Set(getReferences());
      summary.textContent = references.size ? "已关联 " + references.size + " 份" : "尚未关联";
      const locked = fieldsLocked();
      for (const checkbox of list.querySelectorAll('input[type="checkbox"]')) {
        checkbox.checked = references.has(checkbox.value);
        checkbox.disabled = locked;
        checkbox.nextElementSibling.textContent = checkbox.checked ? "已引用" : "引用此单据";
      }
    }

    function renderDocument(row) {
      const [kind, specificFields] = Object.hasOwn(documents, row.kind) ? documents[row.kind] : ["单据", []];
      const title = row.fields?.number ? kind + " · " + row.fields.number : kind;
      const item = node("li");
      const detail = node("details");
      detail.append(node("summary", title), fields([...dateAndNumber, ...specificFields]
        .map(([key, label]) => [label, row.fields?.[key]])));
      if (preview.supports(row.attachment)) {
        const button = node("button", "预览附件", "wb-button");
        button.type = "button";
        button.onclick = () => preview.show(row.attachment, button);
        detail.append(button);
      } else {
        detail.append(node("p", "无可预览的附件。", "au-note"));
      }
      const reference = node("label", null, "au-doc-reference");
      const checkbox = node("input");
      checkbox.type = "checkbox";
      checkbox.value = row.id;
      checkbox.setAttribute("aria-label", "引用 " + title);
      checkbox.onchange = () => changeReference(row, checkbox.checked);
      reference.append(checkbox, node("span"));
      item.append(detail, reference);
      return item;
    }

    function render(business, records) {
      const box = byId("biz");
      selection.hidden = !business;
      selection.textContent = business ? business.number + " · " + business.description : "";
      box.replaceChildren(business ? fields([
        ["业务编号", business.number], ["业务类型", businesses[business.kind]], ["业务日期", business.date],
        ["说明", business.description], ["金额（元）", business.amount],
      ]) : node("p", "未选择经济业务。", "au-note"));
      if (records.length) list.replaceChildren(...records.map(renderDocument));
      else list.replaceChildren(node("li", business ? "该业务没有原始单据。" : "选择业务后查看单据。", "au-note"));
      sync();
    }

    return { render, sync };
  }

  window.VoucherDocuments = { create };
})();
