// «Что нового» (владелец 19.12.2026): новые функции по выпускам. Тексты — services/whats_new.py
'use strict';

function newsItem(it, open) {
  const note = it.lock || it.off;
  return h('details', {class: 'nw-item', open: open || null},
    h('summary', {}, h('b', {}, it.title)),
    h('div', {class: 'nw-body'}, h('p', {}, it.why),
      it.steps.length > 1 ? h('ol', {}, it.steps.map((s) => h('li', {}, s))) : h('p', {style: 'margin-top:8px'}, it.steps[0]),
      it.open || note ? h('div', {class: 'nw-foot'},
        it.open ? h('a', {class: 'btn', href: navHref(it.open.path, null, it.open.extra)}, it.open.title) : null,
        note ? h('span', {class: 'muted'}, (it.lock ? '🔒 ' : '') + note) : null) : null));
}

(async function start() {
  setupModal();
  drawNav('Что нового', localGet('mode') || 'tire');
  const data = await act(() => api('GET', '/api/news'));
  if (!data) return;
  // Новое после обновления — раскрыто; всё прочитано — раскрыта первая функция
  const fresh = data.releases.some((r) => r.fresh);
  $('news').replaceChildren(...data.releases.map((r, i) => h('section', {class: 'nw-rel'},
    h('h2', {}, r.date, r.fresh ? h('span', {class: 'nw-new'}, 'Новое') : null),
    h('div', {class: 'card'}, r.items.map((it, n) => newsItem(it, r.fresh || (!fresh && !i && !n)))))));
  if (fresh) api('POST', '/api/news/seen', {}).catch(() => {});
})();
window.addEventListener('resize', () => { clearTimeout(navState.resize); navState.resize = setTimeout(drawNavRows, 150); });
