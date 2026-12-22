(() => {
  const dialog = document.getElementById('resource-preview');
  document.querySelector('[data-section="resources"]').addEventListener('click', event => {
    const trigger = event.target.closest('[data-preview]');
    if (!trigger) return;
    const template = document.getElementById(trigger.dataset.preview);
    dialog.querySelector('#preview-body').replaceChildren(template.content.cloneNode(true));
    dialog.showModal();
  });
})();
