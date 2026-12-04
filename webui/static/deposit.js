// Депозит заказчика (решения владельца 29.11.2026): пополнить, вернуть,
// история, акт сверки. Одни и те же окна — в «Кассе» («Депозиты») и в
// карточке контрагента в «Настройках».
'use strict';

const depEnc = encodeURIComponent;

function depWin(title, body, wide, back) {
  const box = $('modal').querySelector('.modal');
  box.classList.toggle('dep-wide', !!wide);
  openModal(title, body, back);
}

function depMethodSeg(state) {
  const seg = h('div', {class: 'seg dep-seg', role: 'group', 'aria-label': 'Как'});
  const items = [['cash', 'Наличными (через кассу)'], ['noncash', 'Безнал (по счёту)']].map(([k, t]) =>
    h('button', {type: 'button', 'aria-pressed': String(state.method === k), 'data-k': k, onclick: () => {
      state.method = k;
      for (const b of items) b.setAttribute('aria-pressed', String(b.dataset.k === k));
      if (state.onMethod) state.onMethod(k);
    }}, t));
  seg.append(...items);
  return seg;
}

// Пополнить: наличные — приходный ордер в кассу смены, безнал — ордер «безнал»
function depositTopup(party, done) {
  const state = {method: 'cash'};
  const amount = h('input', {class: 'field', inputmode: 'decimal', placeholder: '0', 'aria-label': 'Сумма, ₽'});
  const note = h('input', {class: 'field', maxlength: 200, placeholder: 'Например: по счёту №14', 'aria-label': 'Комментарий'});
  const hint = h('p', {class: 'muted small'}, 'Наличные лягут в кассу смены приходным ордером.');
  state.onMethod = (k) => { hint.textContent = k === 'cash' ? 'Наличные лягут в кассу смены приходным ордером.'
    : 'Деньги пришли на счёт: в кассе будет видно, наличные не изменятся.'; };
  depWin(`Пополнить депозит · ${party.name}`, h('form', {class: 'dep-form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => moneyApi('POST', '/api/deposit/topup', {uid: party.uid, amount: amount.value, method: state.method, note: note.value}));
    if (!res) return;
    backToParent();   // обратно — к карточке заказчика
    toast(res.message);
    if (done) done();
  }}, h('label', {}, 'Сумма, ₽'), amount, h('label', {}, 'Как внесли'), depMethodSeg(state), hint,
  h('label', {}, 'Комментарий'), note,
  h('button', {type: 'submit', class: 'btn accent lg'}, 'Пополнить')));
  amount.focus();
}

// Вернуть с депозита: заказчик ушёл и просит остаток
function depositWithdraw(party, done) {
  const state = {method: 'cash'};
  const amount = h('input', {class: 'field', inputmode: 'decimal', value: party.balance > 0 ? String(party.balance) : '', 'aria-label': 'Сумма, ₽'});
  const note = h('input', {class: 'field', maxlength: 200, placeholder: 'Почему возвращаем', 'aria-label': 'Комментарий'});
  depWin(`Вернуть с депозита · ${party.name}`, h('form', {class: 'dep-form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    if (!await confirmModal('Вернуть с депозита', `Вернуть ${qn(party.name)} ${amount.value} ₽ ${state.method === 'cash' ? 'наличными из кассы' : 'безналом'}?`, 'Вернуть', true)) return;
    const res = await act(() => moneyApi('POST', '/api/deposit/withdraw', {uid: party.uid, amount: amount.value, method: state.method, note: note.value}));
    if (!res) return;
    backToParent();   // обратно — к карточке заказчика
    toast(res.message);
    if (done) done();
  }}, h('p', {class: 'muted'}, `На депозите ${party.balance_text}`),
  h('label', {}, 'Сумма, ₽'), amount, h('label', {}, 'Как отдаём'), depMethodSeg(state),
  h('p', {class: 'muted small'}, 'Наличными — расходный ордер из кассы смены.'),
  h('label', {}, 'Комментарий'), note,
  h('button', {type: 'submit', class: 'btn danger lg'}, 'Вернуть')));
  amount.select();
}

function depIso(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

// Акт сверки за период — отдельная страница: печать или «Сохранить как PDF»
function depositAct(party) {
  const now = new Date();
  const from = h('input', {class: 'field', type: 'date', value: depIso(new Date(now.getFullYear(), now.getMonth(), 1)), 'aria-label': 'С'});
  const to = h('input', {class: 'field', type: 'date', value: depIso(now), 'aria-label': 'По'});
  depWin(`Акт сверки · ${party.name}`, h('form', {class: 'dep-form', onsubmit: (e) => {
    e.preventDefault();
    const url = `/deposit_act#token=${depEnc(TOKEN)}&uid=${depEnc(party.uid)}&from=${from.value}&to=${to.value}&theme=${document.documentElement.dataset.theme || ''}`;
    backToParent();
    window.open(url, '_blank');
  }}, h('label', {}, 'С'), from, h('label', {}, 'По'), to,
  h('p', {class: 'muted small'}, 'Откроется акт: пополнения, списания по нарядам, остаток. Там — «Печать / PDF».'),
  h('button', {type: 'submit', class: 'btn accent lg'}, 'Сформировать акт')));
}

// Блок депозита: остаток, кнопки, история — в карточке и в окне «Депозиты»
function depositBlock(uid, onChange) {
  const box = h('div', {class: 'dep-block'}, h('p', {class: 'muted'}, 'Загружаю депозит…'));
  const load = async () => {
    const d = await act(() => api('GET', `/api/deposit?uid=${depEnc(uid)}`));
    if (!d) return;
    const again = () => { load(); if (onChange) onChange(); };
    box.replaceChildren(
      h('div', {class: 'dep-top'}, h('span', {class: 'muted'}, 'Депозит'),
        h('b', {class: 'dep-big' + (d.balance > 0 ? '' : ' bad')}, d.balance_text),
        d.open_orders ? h('span', {class: 'muted small'}, `открытых нарядов: ${d.open_orders}`) : null,
        h('span', {class: 'dep-acts'},
          h('button', {type: 'button', class: 'btn accent', onclick: () => depositTopup(d, again)}, 'Пополнить'),
          h('button', {type: 'button', class: 'btn', disabled: d.balance > 0 ? null : true, onclick: () => depositWithdraw(d, again)}, 'Вернуть с депозита'),
          h('button', {type: 'button', class: 'btn', onclick: () => depositAct(d)}, 'Сформировать акт'))),
      d.history.length ? h('div', {class: 'dep-hist'}, h('table', {class: 'table'},
        h('thead', {}, h('tr', {}, h('th', {}, 'Когда'), h('th', {}, 'Что'), h('th', {class: 'num'}, 'Сумма'), h('th', {class: 'num'}, 'Остаток'))),
        h('tbody', {}, d.history.map((m) => h('tr', {},
          h('td', {class: 'nowrap'}, m.when), h('td', {}, m.text),
          h('td', {class: 'num ' + (m.amount > 0 ? 'tone-ok' : 'tone-bad')}, m.amount_text),
          h('td', {class: 'num'}, m.balance_text))))))
        : h('p', {class: 'muted small'}, 'Движений пока нет. Заказчик вносит деньги — «Пополнить», его машины платят «С депозита».'));
  };
  load();
  return box;
}

// «Касса» → «Депозиты»: все заказчики с остатками
async function depositsList() {
  const data = await act(() => api('GET', '/api/deposits'));
  if (!data) return;
  const open = (r) => depWin(`Депозит · ${r.name}`, [
    h('p', {class: 'muted small'}, [r.direction_title, r.discount ? `скидка ${r.discount}%` : null].filter(Boolean).join(' · ')),
    depositBlock(r.uid),
    h('div', {class: 'acts2'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, '← Все депозиты'))], true, depositsList);
  depWin('Депозиты заказчиков', [
    data.rows.length ? h('div', {class: 'dep-hist'}, h('table', {class: 'table'},
      h('thead', {}, h('tr', {}, h('th', {}, 'Заказчик'), h('th', {}, 'Направление'), h('th', {class: 'num'}, 'Скидка'), h('th', {class: 'num'}, 'Депозит'))),
      h('tbody', {}, data.rows.map((r) => h('tr', {class: 'dep-row', title: 'Открыть: пополнить, вернуть, акт', onclick: () => open(r)},
        h('td', {}, h('b', {}, r.name)), h('td', {}, r.direction_title), h('td', {class: 'num'}, r.discount ? `${r.discount}%` : '—'),
        h('td', {class: 'num' + (r.balance > 0 ? '' : ' tone-bad')}, r.balance_text))))))
      : h('p', {class: 'muted'}, 'Заказчиков нет. Отметьте «Заказчик» в карточке контрагента: «Настройки» → «Контрагенты».'),
    data.rows.length ? h('p', {class: 'muted small'}, `Всего на депозитах: ${data.total}. Щелчок по строке — пополнить, вернуть, акт.`) : null], true);
}
