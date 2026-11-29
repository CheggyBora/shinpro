// Акт сверки по депозиту заказчика: открывается из «Сформировать акт»,
// печатается или сохраняется в PDF окном печати браузера.
'use strict';

document.documentElement.dataset.theme = 'light';

async function loadAct() {
  const uid = PARAMS.get('uid') || '';
  const q = `uid=${encodeURIComponent(uid)}&from=${encodeURIComponent(PARAMS.get('from') || '')}&to=${encodeURIComponent(PARAMS.get('to') || '')}`;
  const d = await act(() => api('GET', '/api/deposit/act?' + q));
  if (!d) { $('paper').replaceChildren(h('p', {class: 'act-empty'}, 'Акт не сформировался')); return; }
  document.title = `${d.title} · ${d.period}`;
  const side = (title, lines) => h('div', {}, h('h2', {}, title), lines.map((l, i) => h('p', {}, i === 0 ? h('b', {}, l) : l)));
  $('paper').replaceChildren(
    h('h1', {}, 'Акт сверки по депозиту'),
    h('p', {class: 'period'}, `за период ${d.period}`),
    h('div', {class: 'act-sides'}, side('Исполнитель', d.ours.length ? d.ours : [d.company]), side('Заказчик', d.theirs)),
    h('table', {class: 'act-table'},
      h('thead', {}, h('tr', {}, h('th', {}, 'Дата'), h('th', {}, 'Документ'), h('th', {class: 'num'}, 'Пополнено'),
        h('th', {class: 'num'}, 'Списано'), h('th', {class: 'num'}, 'Остаток'))),
      h('tbody', {},
        h('tr', {}, h('td', {colspan: 4}, 'Остаток депозита на начало периода'), h('td', {class: 'num'}, d.opening)),
        d.rows.length ? d.rows.map((r) => h('tr', {}, h('td', {}, r.date), h('td', {}, r.text),
          h('td', {class: 'num'}, r.came), h('td', {class: 'num'}, r.went), h('td', {class: 'num'}, r.balance)))
          : h('tr', {}, h('td', {colspan: 5, class: 'act-empty'}, 'За период движений не было')),
        h('tr', {class: 'sum'}, h('td', {colspan: 2}, 'Итого за период'), h('td', {class: 'num'}, d.came),
          h('td', {class: 'num'}, d.went), h('td', {class: 'num'}, '')),
        h('tr', {class: 'sum'}, h('td', {colspan: 4}, `Остаток депозита на ${d.closing_day}`), h('td', {class: 'num'}, d.closing)))),
    h('p', {class: 'act-total'}, `Остаток депозита ${d.party} на ${d.closing_day}: `, h('b', {}, d.closing)),
    h('div', {class: 'act-sign'}, h('div', {}, 'От исполнителя: подпись, расшифровка'), h('div', {}, 'От заказчика: подпись, расшифровка')));
}

$('printBtn').addEventListener('click', () => window.print());
loadAct();
