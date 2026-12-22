document.addEventListener('DOMContentLoaded', () => {
  const main = document.getElementById('main');
  if (!main) return;
  const trigger = '[data-next], [data-more] a';
  for (const list of main.querySelectorAll('[data-section], [data-practice-list], [data-batch-list]')) {
    const seen = new Set(Array.from(list.querySelectorAll('[data-record]'), el => el.dataset.record));
    let active = null;
    window.addEventListener('pagehide', () => active?.abort());
    function observe() {
      const next = list.querySelector(trigger);
      if (!next || next.hasAttribute('data-failed') || !next.getClientRects().length) return;
      const bounds = main.getBoundingClientRect();
      const rect = next.getBoundingClientRect();
      if (rect.top <= bounds.bottom + 100 && rect.bottom >= bounds.top) append(next);
    }
    async function append(button) {
      if (!button.isConnected || active || button.hasAttribute('aria-busy')) return;
      if (button.hasAttribute('data-refresh')) {
        const fresh = new URL(list.dataset.url || location.href, location.href);
        for (const key of ['page', 'section', 'after']) fresh.searchParams.delete(key);
        location.assign(fresh);
        return;
      }
      button.setAttribute('aria-busy', 'true');
      const marker = button.closest('.more, [data-more]');
      const locationKey = () => { const url = new URL(location.href); return url.origin + url.pathname + url.search; };
      const locationAtStart = locationKey();
      const current = () => list.isConnected && marker.parentElement === list &&
        marker.contains(button) && locationKey() === locationAtStart;
      const status = marker.querySelector('[role=status]') || button;
      status.textContent = '正在加载…';
      const url = new URL(button.href || list.dataset.url || location.href, location.href);
      url.searchParams.set('section', list.dataset.section || 'rows');
      if (button.dataset.next) url.searchParams.set('page', button.dataset.next);
      url.searchParams.delete('after');
      if (button.dataset.after) url.searchParams.set('after', button.dataset.after);
      const controller = new AbortController();
      active = controller;
      const timer = setTimeout(() => controller.abort(), 15000);
      let refresh = false;
      try {
        const response = await fetch(url, {signal: controller.signal});
        if (!current()) return;
        if (controller.signal.aborted) throw new Error('request aborted');
        if (response.redirected) {
          location.reload();
          return;
        }
        if (response.status === 404 || response.status === 409) {
          refresh = true;
          throw new Error('page changed');
        }
        if (!response.ok) throw new Error();
        const fragment = document.createElement(list.localName);
        fragment.innerHTML = await response.text();
        if (!current()) return;
        if (controller.signal.aborted) throw new Error('request aborted');
        const records = fragment.querySelectorAll(':scope > [data-record]');
        const next = fragment.querySelector(trigger);
        if (!records.length || records.length > 20 || fragment.querySelector('main,script') ||
            (next && Number(next.dataset.next || new URL(next.href).searchParams.get('page')) !==
              Number(url.searchParams.get('page')) + 1)) throw new Error();
        const incoming = new Set();
        for (const record of records) {
          if (!record.dataset.record || seen.has(record.dataset.record) || incoming.has(record.dataset.record)) {
            refresh = true;
            throw new Error('page changed');
          }
          incoming.add(record.dataset.record);
        }
        for (const key of incoming) seen.add(key);
        marker.replaceWith(...fragment.children);
      } catch {
        if (!current()) return;
        button.removeAttribute('aria-busy');
        button.setAttribute('data-failed', '');
        if (refresh) button.setAttribute('data-refresh', '');
        status.textContent = refresh ? '列表已变化，点击刷新' : '加载失败，点击重试';
        if (status !== button) button.textContent = refresh ? '刷新' : '重试';
      } finally {
        clearTimeout(timer);
        if (active === controller) active = null;
        if (!marker.isConnected) observe();
      }
    }
    list.addEventListener('click', event => {
      const button = event.target.closest(trigger);
      if (!button || event.ctrlKey || event.metaKey || event.shiftKey) return;
      event.preventDefault();
      append(button);
    });
    main.addEventListener('scroll', observe, {passive: true});
    window.addEventListener('resize', observe);
    observe();
  }
});
