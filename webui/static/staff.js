// Раздел «Сотрудники» в новом виде. Раскладка — как в старом экране: слева
// смена (открыть / закрыть с пересчётом кассы), кто на смене, список; справа
// зарплата за период, выдача, ведомость. Имя, категория, ставка, ПИН и права —
// в «Настройки» → «Сотрудники» (03.12.2026). Считает программа, здесь показ.
'use strict';

const st = {enabled: ['tire'], mode: PARAMS.get('mode') || localGet('mode') || 'tire', data: null,
  selected: Number(PARAMS.get('sel')) || null, payoutPick: null, historyPick: null};

// Деньги: копейки — только когда они есть
function rub(v) {
  let n = Number(v) || 0;
  if (Math.abs(n) < 0.005) n = 0;
  const whole = Math.abs(n - Math.round(n)) < 0.005;
  const text = Math.abs(n).toLocaleString('ru-RU', {minimumFractionDigits: whole ? 0 : 2, maximumFractionDigits: whole ? 0 : 2});
  return (n < 0 ? '−' : '') + text + ' ₽';
}
const amountOf = (text) => Number(String(text || '').replace(/\s/g, '').replace(',', '.'));

// --- Окна: обычное, пошире и широкое; «назад» для вложенных окон ----------------
function win(title, body, size, back) {
  const box = $('modal').querySelector('.modal');
  box.classList.toggle('st-mid', size === 'mid');
  box.classList.toggle('st-wide', size === 'wide');
  openModal(title, body, back);
}
function ask(title, text, okText, danger) {
  const box = $('modal').querySelector('.modal');
  box.classList.remove('st-mid', 'st-wide');
  return confirmModal(title, text, okText, danger);
}
// Закрыли последнее окно — показать свежее
wins.closed = () => load();
// Сделали дело: закрыть — и к окну back, а без него к самой странице
function closeTo(back) { closeModal(); if (back) back(); else load(); }
const acts = (cancelText, okButton) => h('div', {class: 'acts2 st-acts'},
  h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, cancelText), okButton);
const pinField = (label) => h('input', {class: 'field st-pin', type: 'password', inputmode: 'numeric', maxlength: 12,
  autocomplete: 'off', 'aria-label': label || 'Админский PIN-код'});
// Отправка формы окна: кнопка гаснет, пока ждём ответа
function submitter(button, fn) {
  return async (e) => {
    e.preventDefault();
    button.disabled = true;
    try { await fn(); } finally { button.disabled = false; }
  };
}

// --- Экран --------------------------------------------------------------------------
async function load() {
  const data = await act(() => api('GET', '/api/people'));
  if (!data) return;
  st.data = data;
  draw();
}

function draw() {
  const d = st.data;
  // Смена
  const s = d.shift;
  $('shiftStatus').textContent = s.text;
  $('shiftStatus').className = 'st-status ' + (s.open ? 'on' : 'off');
  $('shiftBtn').textContent = s.open ? 'Закрыть смену' : 'Открыть смену';
  $('shiftBtn').classList.toggle('accent', !s.open);
  for (const id of ['workId', 'startBtn', 'endBtn']) $(id).disabled = !s.open;
  // Кто на смене
  $('onShift').replaceChildren(...(d.on_shift.length
    ? [h('span', {class: 'st-label'}, 'На смене:'), ...d.on_shift.map((p) => h('button', {type: 'button', class: 'chip',
      title: 'Подставить номер', onclick: () => { $('workId').value = p.id; $('workId').focus(); }}, `${p.title} · с ${p.since}`))]
    : [h('span', {class: 'muted'}, s.open ? 'Пока никто не начал смену' : 'Смена не открыта — сначала «Открыть смену»')]));
  $('peopleList').replaceChildren(...d.employees.map((p) => h('option', {value: p.id}, p.title)));
  // Список
  if (st.selected && !d.employees.some((p) => p.id === st.selected)) st.selected = null;
  const places = new Set(d.employees.map((p) => p.place));
  const heads = {admin: 'Администраторы'};
  d.places.forEach((p) => { heads[p.key] = heads[p.key] || p.title; });
  let place = null;
  const head = (p) => {
    if (places.size < 2 || p.place === place) return [];
    place = p.place;
    return [h('tr', {class: 'st-group'}, h('td', {colspan: 3}, heads[place]))];
  };
  $('people').replaceChildren(...d.employees.flatMap((p) => [...head(p), h('tr', {'aria-selected': String(p.id === st.selected), tabindex: '0',
    onclick: () => pick(p.id), onkeydown: (e) => { if (e.key === 'Enter') pick(p.id); }},
  h('td', {class: 'st-c-id'}, String(p.id)), h('td', {class: 'st-wrap'}, p.name), h('td', {class: 'st-wrap'}, p.role))]));
  $('peopleNone').hidden = d.employees.length > 0;
  // Зарплата не в тарифе — блок зарплаты не показываем.
  // Выдача и ведомость — с «Бизнеса» (01.12.2026)
  const salaryCard = document.querySelector('.st-right');
  if (salaryCard) salaryCard.hidden = d.salary_on === false;
  $('payoutBtn').hidden = d.payouts_on === false;
  $('statementBtn').hidden = d.payouts_on === false;
  // Зарплата: сотрудники и период
  const who = $('salaryWho');
  const was = who.value;
  who.replaceChildren(h('option', {value: ''}, '— выберите —'), ...d.employees.map((p) => h('option', {value: p.id}, p.title)));
  if ([...who.options].some((o) => o.value === was)) who.value = was;
  if (!$('dateFrom').value) $('dateFrom').value = d.period.from;
  if (!$('dateTo').value) $('dateTo').value = d.period.to;
}

function pick(id) {
  st.selected = id;
  for (const tr of $('people').children) tr.setAttribute('aria-selected', String(tr.firstChild.textContent === String(id)));
  $('salaryWho').value = String(id);
}
// --- Смена: открыть и закрыть ----------------------------------------------------
$('shiftBtn').addEventListener('click', () => (st.data && st.data.shift.open ? closeShift() : openShift()));

async function openShift() {
  const f = await act(() => api('GET', '/api/people/shift/open'));
  if (!f) return;
  // Какие посты работают и до скольки — у каждого направления; «не спрашивать» — пусто
  const groups = f.posts.map((g) => ({key: g.key, title: f.posts.length > 1 ? `${g.title} — какие посты работают` : 'Какие посты работают',
    rows: g.posts.map((p) => shiftPost(g.title, p))}));
  const cash = h('input', {class: 'field st-amount', inputmode: 'decimal', value: f.cash, 'aria-label': 'Наличных в кассе, ₽'});
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Открыть смену');
  win('Открытие смены', h('form', {class: 'form', autocomplete: 'off', onsubmit: submitter(save, async () => {
    const res = await act(() => api('POST', '/api/people/shift/open', {posts: Object.fromEntries(groups.map((g) => [g.key, g.rows.map((r) => r.value())])), cash: cash.value}));
    if (!res) return;
    done(res.message, res.lines);
  })},
  groups.map((g) => h('div', {class: 'full sh-posts'}, h('b', {}, g.title), g.rows.map((r) => r.el))),
  groups.length ? h('p', {class: 'full muted st-small', style: 'margin:0'}, 'Часы — только на эту смену. Не спрашивать каждый день — «Настройки» → «Время работы, посты и запись».') : null,
  h('label', {}, 'Наличных в кассе, ₽'), cash,
  h('span', {class: 'hint'}, 'Пересчитайте, сколько наличных сейчас в кассе. ' + (f.hint || '')),
  h('div', {class: 'full'}, acts('Отмена', save))), 'mid');
  cash.select();
}
// Строка поста: работает ли и с какого по какой час
function shiftPost(group, p) {
  const mk = (v, label) => h('input', {class: 'field st-pct', value: v, autocomplete: 'off', placeholder: 'ЧЧ:ММ', 'aria-label': `${group}, пост ${p.post}: ${label}`});
  const opens = mk(p.opens, 'работает с'), closes = mk(p.closes, 'до');
  const box = h('input', {type: 'checkbox', checked: p.on || null, onchange: () => fit()});
  const el = h('div', {class: 'sh-post'}, h('label', {}, box, h('span', {}, `Пост ${p.post}`)),
    h('span', {class: 'sh-h'}, 'с', opens, 'до', closes), p.note ? h('span', {class: 'hint'}, `закрыт: ${p.note}`) : null);
  const fit = () => { el.classList.toggle('off', !box.checked); for (const x of [opens, closes]) x.disabled = !box.checked; };
  fit();
  return {el, value: () => ({post: p.post, on: box.checked, opens: opens.value.trim(), closes: closes.value.trim()})};
}

// Итог действия — окно с одной кнопкой «Хорошо»
function done(title, lines) {
  win(title, [h('div', {class: 'st-lines'}, lines.map((l) => h('p', {}, l))),
    h('div', {class: 'acts2 st-acts'}, h('span'), h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Хорошо'))]);
  if (document.activeElement) document.activeElement.blur();
}

async function closeShift() {
  const f = await act(() => api('GET', '/api/people/shift/close'));
  if (!f) return;
  if (!await ask('Закрыть смену', f.question, 'Закрыть смену')) return;
  countCash(f);
}

// Пересчёт кассы обязателен: без него смену не закрыть
function countCash(f) {
  const counted = h('input', {class: 'field st-amount', inputmode: 'decimal', 'aria-label': 'Пересчитали, ₽'});
  const diff = h('b', {class: 'st-diff', role: 'status', hidden: true});
  const diffGap = h('span', {hidden: true});
  const reason = h('input', {class: 'field', maxlength: 300, 'aria-label': 'Причина расхождения'});
  const reasonLabel = h('label', {hidden: true}, 'Причина расхождения');
  reason.hidden = true;
  const redraw = () => {
    const text = counted.value.trim();
    const value = amountOf(text);
    let show = false;
    if (!text || !Number.isFinite(value) || value < 0) { diff.textContent = ''; diff.className = 'st-diff'; }
    else {
      const delta = Math.round((value - f.expected) * 100) / 100;
      if (!delta) { diff.textContent = 'Сошлось'; diff.className = 'st-diff tone-free'; }
      else {
        diff.textContent = `${delta < 0 ? 'Недостача' : 'Излишек'}: ${rub(Math.abs(delta))}`;
        diff.className = 'st-diff ' + (delta < 0 ? 'tone-late' : 'tone-wait');
        show = true;
      }
    }
    reason.hidden = reasonLabel.hidden = !show;
    diff.hidden = diffGap.hidden = !diff.textContent;
  };
  counted.addEventListener('input', redraw);
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Закрыть смену');
  win('Закрытие смены · касса', h('form', {class: 'form', autocomplete: 'off', onsubmit: submitter(save, async () => {
    if (!counted.value.trim()) { toast('Введите, сколько наличных пересчитали', true); counted.focus(); return; }
    const res = await act(() => api('POST', '/api/people/shift/close', {counted: counted.value, reason: reason.value}));
    if (!res) return;
    closed(res);
  })},
  h('p', {class: 'full st-lead'}, 'Пересчитайте наличные в кассе'),
  h('label', {}, 'Должно быть'), h('b', {class: 'st-big'}, f.expected_text),
  h('label', {}, 'Пересчитали, ₽'), counted,
  diffGap, diff,
  reasonLabel, reason,
  h('div', {class: 'full'}, acts('Отмена', save))), 'mid');
  counted.focus();
}

function salaryList(people, empty) {
  if (!people.length) return h('p', {class: 'st-none'}, empty);
  return h('div', {class: 'st-earn'}, people.map((p) => h('div', {class: 'st-earn-one'},
    h('div', {class: 'st-earn-head'}, h('b', {}, p.title + (p.count ? ` — нарядов: ${p.count}` : '')), h('b', {class: 'st-r'}, p.salary)),
    p.orders.map((o) => h('div', {class: 'st-earn-line'},
      h('span', {class: 'st-earn-no'}, `№${o.id}`), h('span', {class: 'st-earn-plate'}, o.plate),
      h('span', {class: 'st-earn-sum'}, o.amount),
      o.skipped ? h('span', {class: 'st-earn-skip'}, `не начисляется: ${o.skipped}`) : null)),
    p.minimum ? h('div', {class: 'st-earn-min'}, p.minimum) : null)));
}

function closed(r) {
  win('Смена закрыта', [
    h('dl', {class: 'kv'}, h('dt', {}, 'Период'), h('dd', {}, r.period),
      h('dt', {}, 'Касса'), h('dd', {class: 'tone-' + ({ok: 'free', bad: 'late', warn: 'wait'})[r.cash_tone]}, r.cash)),
    h('div', {class: 'st-sep'}, 'Начислено зарплаты'),
    salaryList(r.people, 'Нет начислений'),
    h('p', {class: 'st-sum'}, r.total),
    h('div', {class: 'acts2 st-acts'}, h('span'), h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Хорошо'))], 'mid');
  if (document.activeElement) document.activeElement.blur();
}

$('shiftSalaryBtn').addEventListener('click', shiftSalary);
async function shiftSalary() {
  const r = await act(() => api('GET', '/api/people/shift/salary'));
  if (!r) return;
  // Свой звук владельца (03.12.2026); выключается в «Настройки» → «Мастера и зарплата»
  if (r.sound) playSound('salary.mp3', 'Зарплата!');
  win('Зарплата за смену', [h('p', {class: 'muted st-info'}, r.info),
    salaryList(r.people, 'Пока нет начислений за эту смену'),
    h('p', {class: 'st-sum'}, r.total),
    h('div', {class: 'acts2 st-acts'}, h('span'), h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Закрыть'))], 'mid');
  if (document.activeElement) document.activeElement.blur();
}

// --- Кто на смене: начать и закончить по номеру -------------------------------------
async function work(path) {
  const id = $('workId').value.trim();
  if (!id) { toast('Введите номер сотрудника', true); $('workId').focus(); return; }
  const res = await act(() => api('POST', `/api/people/work/${path}`, {id}));
  if (!res) return;
  toast(res.message);
  $('workId').value = '';
  load();
}
$('workForm').addEventListener('submit', (e) => { e.preventDefault(); work('start'); });
$('endBtn').addEventListener('click', () => work('end'));

$('peopleSetup').addEventListener('click', () => { location.href = navHref('/settings', null, 'page=people'); });

// --- Зарплата за период -------------------------------------------------------------
$('salaryForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const who = $('salaryWho').value;
  if (!who) { toast('Выберите сотрудника', true); $('salaryWho').focus(); return; }
  const r = await act(() => api('GET', `/api/people/${who}/salary?from=${encodeURIComponent($('dateFrom').value)}&to=${encodeURIComponent($('dateTo').value)}`));
  if (!r) return;
  $('salaryRows').replaceChildren(...r.rows.map((row) => h('tr', {}, h('td', {}, row.day), h('td', {class: 'num'}, rub(row.amount)))));
  $('salaryNone').hidden = r.rows.length > 0;
  $('salaryNone').textContent = 'За эти дни начислений нет';
  $('salaryTitle').textContent = r.title;
  $('salaryTotal').textContent = `Итого: ${rub(r.total)}`;
});

$('statementBtn').addEventListener('click', async () => {
  const r = await act(() => api('POST', '/api/people/statement', {from: $('dateFrom').value, to: $('dateTo').value}));
  if (!r) return;
  const open = h('button', {type: 'button', class: 'btn accent lg', onclick: async () => {
    const res = await act(() => api('POST', `/api/people/statement/${r.id}/open`, {}));
    if (res) closeTo(null);
  }}, 'Открыть');
  win('Ведомость сохранена', [h('p', {class: 'st-info'}, 'Начислено, выдано и остаток по всем сотрудникам за период.'),
    h('p', {class: 'st-path'}, r.path), acts('Закрыть', open)], 'mid');
  if (document.activeElement) document.activeElement.blur();
});

// --- Выдача зарплаты ----------------------------------------------------------------
$('payoutBtn').addEventListener('click', () => { st.payoutPick = st.selected; payout(); });
async function payout() {
  const d = await act(() => api('GET', '/api/people/payout'));
  if (!d) return;
  if (!d.rows.some((r) => r.id === st.payoutPick)) st.payoutPick = null;
  const amount = h('input', {class: 'field st-amount', inputmode: 'decimal', 'aria-label': 'Сумма, ₽'});
  let method = 'cash';
  const way = h('div', {class: 'seg', role: 'group', 'aria-label': 'Чем'});
  const drawWay = () => way.replaceChildren(...[['cash', 'Наличные'], ['card', 'На карту']].map(([k, t]) => h('button', {type: 'button',
    'aria-pressed': String(k === method), onclick: () => { method = k; drawWay(); }}, t)));
  drawWay();
  const admin = pinField();
  const comment = h('input', {class: 'field', maxlength: 200, 'aria-label': 'Комментарий'});
  const hint = h('p', {class: 'muted st-small'}, 'Выберите сотрудника в списке');
  const choose = (r, fill) => {
    st.payoutPick = r.id;
    for (const tr of body.children) tr.setAttribute('aria-selected', String(Number(tr.dataset.id) === r.id));
    if (fill) amount.value = r.left;
    hint.textContent = `${r.title}: к выдаче ${r.balance}` + (r.shift ? ` · за открытую смену ${r.shift} — выдаётся после её закрытия` : '');
  };
  const body = h('tbody', {}, d.rows.map((r) => h('tr', {'data-id': r.id, 'aria-selected': String(r.id === st.payoutPick),
    onclick: () => { choose(r, true); amount.focus(); }},
  h('td', {class: 'st-wrap'}, r.title), h('td', {class: 'num'}, r.accrued), h('td', {class: 'num'}, r.correction || '—'),
  h('td', {class: 'num'}, r.paid),
  h('td', {class: 'num st-strong' + (r.negative ? ' tone-late' : '')}, r.balance),
  h('td', {class: 'num muted'}, r.shift || '—'))));
  const give = h('button', {type: 'submit', class: 'btn accent lg'}, 'Выдать');
  const send = async (advance) => api('POST', '/api/people/payout', {employee_id: st.payoutPick, amount: amount.value, method,
    pin: admin.value, comment: comment.value, advance});
  const form = h('form', {class: 'st-col', autocomplete: 'off', onsubmit: submitter(give, async () => {
    if (!st.payoutPick) { toast('Выберите сотрудника', true); return; }
    let res = await act(() => send(false));
    if (!res) return;
    if (res.advance) {
      const values = {amount: amount.value, method, pin: admin.value, comment: comment.value};
      if (!await ask('Это аванс', res.question, 'Выдать аванс')) return;
      res = await act(() => api('POST', '/api/people/payout', Object.assign({employee_id: st.payoutPick, advance: true}, values)));
      if (!res) return;
    }
    toast(res.message);
    payout();
  })},
  h('div', {class: 'st-scroll st-pay-list'}, h('table', {class: 'table st-table'},
    h('thead', {}, h('tr', {}, h('th', {}, 'Сотрудник'), h('th', {class: 'num'}, 'Начислено'),
      h('th', {class: 'num', title: 'Добавили сотруднику (+) или удержали (−) кнопкой «Корректировка»'}, 'Корректировка'),
      h('th', {class: 'num'}, 'Выдано'),
      h('th', {class: 'num'}, 'К выдаче'), h('th', {class: 'num', title: 'Начислено в смене, которая ещё не закрыта: выдаётся после закрытия'}, 'Открытая смена'))), body)),
  h('p', {class: 'muted st-small'}, 'К выдаче — закрытые смены. Что начислено в открытой смене, выдаётся после её закрытия.'),
  hint,
  h('div', {class: 'st-pay-form'},
    h('label', {}, 'Сумма, ₽'), amount, h('label', {}, 'Чем'), way,
    h('label', {}, 'Админский PIN'), admin, h('label', {}, 'Комментарий'), comment),
  h('div', {class: 'st-pay-acts'}, give,
    h('button', {type: 'button', class: 'btn lg', onclick: () => history()}, 'История выплат'),
    h('button', {type: 'button', class: 'btn lg', onclick: () => correction(d)}, 'Корректировка'),
    h('button', {type: 'button', class: 'btn lg st-push', onclick: closeModal}, 'Закрыть')));
  win('Выдача зарплаты', form, 'wide');
  const current = d.rows.find((r) => r.id === st.payoutPick);
  if (current) choose(current, true);
  if (document.activeElement) document.activeElement.blur();
}

// «Корректировка»: добавить сотруднику или удержать — без денег из кассы, с причиной, под ПИНом
function correction(d) {
  const row = d.rows.find((r) => r.id === st.payoutPick);
  if (!row) { toast('Выберите сотрудника в списке', true); return; }
  let sign = 'plus';
  const way = h('div', {class: 'seg', role: 'group', 'aria-label': 'Что сделать'});
  const drawWay = () => way.replaceChildren(...[['plus', 'Добавить'], ['minus', 'Удержать']].map(([k, t]) => h('button', {type: 'button',
    'aria-pressed': String(k === sign), onclick: () => { sign = k; drawWay(); }}, t)));
  drawWay();
  const amount = h('input', {class: 'field st-amount', inputmode: 'decimal', 'aria-label': 'Сумма, ₽'});
  const reason = h('input', {class: 'field', maxlength: 200, 'aria-label': 'Причина', placeholder: 'например: двойной расчёт смены 20.12'});
  const admin = pinField();
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Провести');
  win('Корректировка зарплаты', h('form', {class: 'form', autocomplete: 'off', onsubmit: submitter(save, async () => {
    const res = await act(() => api('POST', '/api/people/correction', {employee_id: row.id, sign, amount: amount.value,
      reason: reason.value, pin: admin.value}));
    if (!res) return;
    toast(res.message);
    payout();
  })},
  h('p', {class: 'full st-info'}, `${row.title}: к выдаче ${row.balance}. Деньги из кассы не выдаются — меняется только остаток. `
    + 'Корректировка видна в истории выплат, ведомости, «Контроле» и сводке смены.'),
  h('label', {}, 'Что сделать'), way,
  h('label', {}, 'Сумма, ₽'), amount,
  h('label', {}, 'Причина'), reason,
  h('label', {}, 'Админский PIN'), admin,
  h('div', {class: 'full'}, acts('Назад', save))), 'mid', payout);
  amount.focus();
}

async function history() {
  const d = await act(() => api('GET', '/api/people/payouts'));
  if (!d) return;
  if (!d.rows.some((r) => r.id === st.historyPick)) st.historyPick = null;
  const body = h('tbody', {}, d.rows.map((r) => h('tr', {'data-id': r.id, 'aria-selected': String(r.id === st.historyPick),
    onclick: () => { st.historyPick = r.id; for (const tr of body.children) tr.setAttribute('aria-selected', String(Number(tr.dataset.id) === r.id)); },
    ondblclick: () => { st.historyPick = r.id; cancelPayout(d); }},
  h('td', {}, r.when), h('td', {class: 'st-wrap'}, r.who), h('td', {class: 'num'}, r.amount),
  h('td', {class: 'st-wrap'}, r.method + (r.comment ? ` · ${r.comment}` : '')), h('td', {}, r.source))));
  win('История выплат', [
    h('div', {class: 'st-scroll st-pay-list'}, h('table', {class: 'table st-table'},
      h('thead', {}, h('tr', {}, h('th', {}, 'Когда'), h('th', {}, 'Кому'), h('th', {class: 'num'}, 'Сумма'), h('th', {}, 'Чем'), h('th', {}, 'Откуда'))),
      body), d.rows.length ? null : h('p', {class: 'st-none'}, 'Выплат ещё не было')),
    h('div', {class: 'st-pay-acts'},
      h('button', {type: 'button', class: 'btn lg danger', onclick: () => cancelPayout(d)}, 'Отменить запись'),
      h('button', {type: 'button', class: 'btn lg st-push', onclick: closeModal}, 'Назад'))], 'wide', payout);
  if (document.activeElement) document.activeElement.blur();
}

function cancelPayout(d) {
  const row = d.rows.find((r) => r.id === st.historyPick);
  if (!row) { toast('Выберите выплату'); return; }
  const admin = pinField();
  const save = h('button', {type: 'submit', class: 'btn danger lg'}, 'Отменить выплату');
  win('Отмена выплаты', h('form', {class: 'form', autocomplete: 'off', onsubmit: submitter(save, async () => {
    const res = await act(() => api('POST', `/api/people/payouts/${row.id}/cancel`, {pin: admin.value}));
    if (!res) return;
    toast(res.message);
    st.historyPick = null;
    history();
  })},
  h('p', {class: 'full st-info'}, row.question),
  h('label', {}, 'Админский PIN'), admin,
  h('div', {class: 'full'}, acts('Нет', save))), 'mid', history);
  admin.focus();
}

// --- Запуск ------------------------------------------------------------------------
function drawHeader() {
  drawMode(st.enabled, st.mode, (d) => { st.mode = d; drawHeader(); });
  drawNav('Сотрудники', st.mode);
}

(async function start() {
  setupModal();
  if (!TOKEN) { toast('Откройте новый вид из программы', true); return; }
  const board = await act(() => api('GET', '/api/board'));
  if (board) {
    st.enabled = board.enabled.length ? board.enabled : ['tire'];
    if (!st.enabled.includes(st.mode)) st.mode = st.enabled[0];
  }
  drawHeader();
  await load();
  if (st.selected) pick(st.selected);
  // Для снимков и ссылок: открыть окно сразу (#open=…, #sel=<номер> — выбранный сотрудник)
  const open = PARAMS.get('open');
  if (open === 'shift') $('shiftBtn').click();
  else if (open === 'count') { const f = await act(() => api('GET', '/api/people/shift/close')); if (f) countCash(f); }
  else if (open === 'salary') shiftSalary();
  else if (open === 'payout') { st.payoutPick = st.selected; payout(); }
  else if (open === 'history') history();
  else if (open === 'statement') $('statementBtn').click();
  else if (open === 'show') $('salaryForm').requestSubmit();
  // Кто вышел, кто ушёл, «работает Nч» — обновляется само, пока на экран смотрят
  setInterval(() => { if ($('modal').hidden && !document.hidden) load(); }, 30000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && $('modal').hidden) load(); });
})();
window.addEventListener('resize', () => { clearTimeout(st.resize); st.resize = setTimeout(() => drawNav('Сотрудники', st.mode), 150); });
