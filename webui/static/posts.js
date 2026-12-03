// «Посты — сегодня» (решение владельца 03.12.2026): закрыть пост — заболел,
// ремонт — на день или пока не откроют; шиномонтаж и мойка. Кнопка —
// в «Графике постов». after — что обновить, когда закрыли окно.
'use strict';

async function postsWindow(after) {
  const d = await act(() => api('GET', '/api/people/posts'));
  if (!d) return;
  const send = async (group, p, what, body) => {
    const res = await act(() => api('POST', `/api/people/posts/${p.post}/${what}`, Object.assign({direction: group.key}, body)));
    if (res) toast(res.message);
    if (after) after();
    postsWindow(after);
  };
  const row = (group, p) => h('div', {class: 'pw-post'}, h('b', {}, `Пост ${p.post}`),
    h('span', {class: 'pw-text tone-' + p.tone}, p.text),
    h('button', {type: 'button', class: 'btn', onclick: () => (p.blocked ? send(group, p, 'unblock', {}) : closing(group, p))},
      p.blocked ? 'Открыть пост' : 'Закрыть'));
  const closing = (group, p) => {
    const reason = h('select', {class: 'field', 'aria-label': 'Причина'}, d.reasons.map((r) => h('option', {value: r}, r)));
    const go = (always) => send(group, p, 'block', {reason: reason.value, always});
    openModal(`${group.title}: закрыть пост ${p.post}`, [
      h('div', {class: 'form'}, h('label', {}, 'Причина'), reason),
      h('p', {class: 'muted'}, (p.busy ? 'Машину на нём доделают, новых не поставим. ' : 'Машины на него не поставим. ') + 'Окон для записи у клиентов станет меньше.'),
      h('div', {class: 'acts2'}, h('button', {type: 'button', class: 'btn lg', onclick: () => go(true)}, 'Пока не открою'),
        h('button', {type: 'button', class: 'btn lg accent', onclick: () => go(false)}, 'До конца дня'))]);
  };
  openModal(d.title, [d.groups.map((g) => [d.groups.length > 1 ? h('h3', {class: 'pw-title'}, g.title) : null,
    h('div', {class: 'pw-posts'}, g.posts.map((p) => row(g, p)))]),
  h('div', {class: 'acts2'}, h('span'), h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Готово'))]);
  if (document.activeElement) document.activeElement.blur();
}
