(() => {
  const search = document.querySelector(".resource-search input");
  if (search) search.placeholder = "搜索案例名称、编号或课程";

  const inspector = document.querySelector(".resource-inspector");
  if (!inspector) return;

  const close = inspector.querySelector(".resource-preview-close");
  const content = inspector.querySelector(".resource-preview-content");
  const buttons = document.querySelectorAll("[data-resource-preview]");
  let current = buttons[0];

  function select(button) {
    current?.setAttribute("aria-pressed", "false");
    current?.closest("tr").classList.remove("is-selected");
    current = button;
    button.setAttribute("aria-pressed", "true");
    button.closest("tr").classList.add("is-selected");
  }

  for (const button of buttons) {
    button.hidden = false;
    button.addEventListener("click", () => {
      const template = document.getElementById(button.dataset.resourcePreview);
      select(button);
      content.replaceChildren(template.content.cloneNode(true));
      inspector.hidden = false;
      if (matchMedia("(max-width: 1080px)").matches) {
        inspector.scrollIntoView({block: "nearest"});
      }
    });
  }

  close.hidden = false;
  close.addEventListener("click", () => {
    const previous = current;
    if (previous) {
      previous.setAttribute("aria-pressed", "false");
      previous.closest("tr").classList.remove("is-selected");
      current = null;
    }
    inspector.hidden = true;
    previous?.focus();
  });
})();
