// Раздел «Касса» в новом виде. Раскладка — как в старом экране: смена,
// плитки остатка, всё, что было в кассе за смену; приходный и расходный
// ордер, отмена ошибочного двойным щелчком, оплата партнёрам.
'use strict';

const cs = {enabled: ['tire'], mode: PARAMS.get('mode') || localGet('mode') || 'tire', shift: Number(PARAMS.get('shift')) || null, data: null,
  selected: null, allJobs: false, checked: new Set(), jobs: null};

// --- Окна: обычное, пошире и широкое; «назад» для вложенных окон ------------
function win(title, body, size, back) {
  const box = $('modal').querySelector('.modal');
  box.classList.toggle('cs-mid', size === 'mid');
  box.classList.toggle('cs-wide', size === 'wide');
  openModal(title, body, back);
}
// Вопрос «да / нет» — обычным окном; закрыли — вызывающий решает сам, куда вернуться
function ask(title, text, okText, danger) {
  const box = $('modal').querySelector('.modal');
  box.classList.remove('cs-mid', 'cs-wide');
  return confirmModal(title, text, okText, danger);
}
// Закрыли последнее окно — показать свежее
wins.closed = () => loadCash();
// Сделали дело: закрыть — и к окну back, а без него к самой странице
function closeTo(back) { closeModal(); if (back) back(); else loadCash(); }
// Открыли окном поверх другой страницы («+ Работа у партнёра» в наряде, работа в
// календаре) — закрыли и вернулись туда; здесь, в «Кассе», — к списку работ
const fromOrder = Number(PARAMS.get('order')) || null;
const afterJob = EMBED ? null : () => partners();

// --- Касса за смену ------------------------------------------------------------
async function loadCash() {
  const data = await act(() => api('GET', '/api/cash' + (cs.shift ? `?shift=${cs.shift}` : '')));
  if (!data) return;
  cs.data = data;
  cs.shift = data.shift_id;
  drawCash();
}

function drawCash() {
  const d = cs.data;
  const select = $('shift');
  select.replaceChildren(...d.shifts.map((s) => h('option', {value: s.id, selected: s.id === d.shift_id}, s.title)));
  select.hidden = !d.shifts.length;
  $('empty').hidden = !d.empty;
  $('empty').textContent = d.empty || '';
  $('tiles').hidden = !!d.empty;
  $('list').hidden = !!d.empty;
  $('tiles').replaceChildren(...d.tiles.map((t) => h('div', {class: 'cs-tile' + (t.main ? ' main' : '')},
    h('span', {}, t.title), h('b', {class: t.tone ? 'tone-' + t.tone : null}, t.value))));
  if (cs.selected !== null && !d.lines.some((l, i) => i === cs.selected)) cs.selected = null;
  $('rows').replaceChildren(...d.lines.map((l, i) => h('tr', {
    class: (l.order_id ? 'order' : 'info') + (l.tone === 'muted' ? ' grey' : ''),
    'aria-selected': String(cs.selected === i),
    title: l.order_id ? 'Двойной щелчок — отменить ордер' : null,
    onclick: () => { cs.selected = i; markSelected(); },
    ondblclick: () => { cs.selected = i; markSelected(); if (l.order_id) reverseOrder(l.order_id); }},
  h('td', {class: 'cs-time'}, l.time), h('td', {class: 'cs-what'}, l.what), h('td', {class: 'cs-text'}, l.text),
  h('td', {class: 'num cs-sum' + (l.tone && l.tone !== 'muted' ? ' tone-' + l.tone : '')}, l.amount))));
  $('none').hidden = d.lines.length > 0 || !!d.empty;
}
function markSelected() {
  [...$('rows').children].forEach((tr, i) => tr.setAttribute('aria-selected', String(cs.selected === i)));
}
$('shift').addEventListener('change', (e) => { cs.shift = Number(e.target.value); cs.selected = null; loadCash(); });

// --- Отмена ошибочного ордера --------------------------------------------------
async function reverseOrder(id) {
  const info = await act(() => api('GET', `/api/cash/order/${id}`));
  if (!info) return;
  if (!info.reversible) { toast(info.message); return; }
  if (!await ask(info.title, `${info.text}. ${info.question}`, 'Отменить ордер', true)) return;
  const res = await act(() => api('POST', `/api/cash/order/${id}/reverse`, {}));
  if (res) toast(res.message);
  loadCash();
}

// --- Приходный и расходный ордер ----------------------------------------------
function picks(cls, items, value, onPick) {
  const box = h('div', {class: cls, role: 'group'});
  const draw = (current) => box.replaceChildren(...items.map(([key, title]) => h('button', {type: 'button',
    class: 'btn cs-pick' + (key === current ? ' on' : ''), 'aria-pressed': String(key === current),
    onclick: () => { draw(key); onPick(key); }}, title)));
  draw(value);
  box.set = draw;
  return box;
}

async function newOrder(kind) {
  const f = await act(() => api('GET', `/api/cash/form?kind=${kind}`));
  if (!f) return;
  let category = '';
  let method = f.methods[0][0];
  // «Своя статья» (04.12.2026): вписать любую — на один раз или оставить в списке
  const OWN = '+own';
  const ownName = h('input', {class: 'field', maxlength: 60, placeholder: 'Название статьи', 'aria-label': 'Название статьи'});
  const ownKeep = h('input', {type: 'checkbox'});
  const own = h('div', {class: 'cs-own', hidden: true}, ownName, h('label', {class: 'cs-keep'}, ownKeep, 'Оставить в списке'));
  const cats = picks('cs-cats', [...f.categories.map((c) => [c, c]), [OWN, '+ Своя статья']], '', (c) => {
    category = c;
    own.hidden = c !== OWN;
    if (c === OWN) ownName.focus();
  });
  const amount = h('input', {class: 'field cs-amount', inputmode: 'decimal', 'aria-label': 'Сумма, ₽', placeholder: '0'});
  const ways = picks('cs-ways', f.methods, method, (m) => { method = m; });
  const note = h('input', {class: 'field', maxlength: 300, 'aria-label': f.note_label});
  const who = h('select', {class: 'field', 'aria-label': f.who_label},
    h('option', {value: ''}, f.people.length ? '— не выбран —' : 'никого нет на смене'),
    f.people.map((p) => h('option', {value: p.id, selected: p.id === f.who}, p.name)));
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Провести');
  const form = h('form', {class: 'form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    save.disabled = true;
    const res = await act(() => api('POST', '/api/cash/order', {kind, category: category === OWN ? ownName.value : category, own: category === OWN, keep: ownKeep.checked,
      amount: amount.value, method,
      note: note.value, employee_id: who.value || null}));
    save.disabled = false;
    if (!res) return;
    closeModal();
    toast(res.message);
    cs.shift = null;   // ордер — в открытой смене: показываем её
    loadCash();
  }},
  h('label', {}, 'Статья'), h('div', {}, cats, own),
  h('label', {}, 'Сумма, ₽'), amount,
  h('label', {}, 'Чем'), ways,
  h('label', {}, f.note_label), note,
  h('label', {}, f.who_label), who,
  h('div', {class: 'acts2 full cs-acts'},
    h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'), save));
  win(f.title, form, 'mid');
  amount.focus();
}
$('inBtn').addEventListener('click', () => newOrder('in'));
$('outBtn').addEventListener('click', () => newOrder('out'));

// --- Оплата партнёрам: список работ -----------------------------------------------
async function partners() {
  const data = await act(() => api('GET', '/api/cash/partners' + (cs.allJobs ? '?all=1' : '')));
  if (!data) return;
  cs.jobs = data;
  const ids = new Set(data.rows.map((r) => r.id));
  for (const id of [...cs.checked]) if (!ids.has(id)) cs.checked.delete(id);
  const only = h('input', {type: 'checkbox', id: 'onlyWait', checked: !cs.allJobs,
    onchange: (e) => { cs.allJobs = !e.target.checked; partners(); }});
  const rows = data.rows.map((r) => {
    const mark = h('input', {type: 'checkbox', 'aria-label': `Отметить ${r.num}`, checked: cs.checked.has(r.id),
      onclick: (e) => e.stopPropagation(),
      onchange: (e) => { if (e.target.checked) cs.checked.add(r.id); else cs.checked.delete(r.id); tr.setAttribute('aria-selected', String(e.target.checked)); }});
    const tr = h('tr', {'aria-selected': String(cs.checked.has(r.id)), title: 'Двойной щелчок — карточка работы',
      onclick: () => { mark.checked = !mark.checked; mark.dispatchEvent(new Event('change')); },
      ondblclick: () => jobCard(r.id)},
    h('td', {class: 'cs-mark'}, mark), h('td', {}, r.num), h('td', {class: 'cs-text'}, r.title), h('td', {class: 'cs-text'}, r.party),
    h('td', {class: 'num'}, r.our), h('td', {class: 'num' + (r.theirs === 'не указана' ? ' tone-muted' : '')}, r.theirs),
    h('td', {class: 'num'}, r.margin), h('td', {}, h('span', {class: 'cs-status tone-' + r.tone}, r.status_title)));
    return tr;
  });
  const table = h('div', {class: 'cs-plist'}, h('table', {class: 'table'},
    h('thead', {}, h('tr', {}, h('th', {class: 'cs-mark'}, ''), h('th', {}, 'Работа'), h('th', {}, 'Что'), h('th', {}, 'Партнёр'),
      h('th', {class: 'num'}, 'С клиента'), h('th', {class: 'num'}, 'Партнёру'), h('th', {class: 'num'}, 'Маржа'), h('th', {}, 'Статус'))),
    h('tbody', {}, rows)),
  rows.length ? null : h('p', {class: 'cs-none'}, cs.allJobs ? 'Работ у партнёров ещё не было' : 'Оплаты партнёрам никто не ждёт'));
  win('Работы у партнёров', [
    h('div', {class: 'cs-phead'}, h('b', {}, data.total),
      h('label', {class: 'cs-check', for: 'onlyWait'}, only, 'только «ждёт оплаты»')),
    table,
    h('div', {class: 'cs-pacts'},
      h('button', {type: 'button', class: 'btn accent', onclick: payChecked}, 'Оплатить отмеченные…'),
      h('button', {type: 'button', class: 'btn', onclick: newJob}, '+ Работа у партнёра'),
      h('span', {class: 'muted cs-small'}, 'Отметьте одну или несколько галочкой; двойной щелчок — карточка'),
      h('button', {type: 'button', class: 'btn cs-right', onclick: closeModal}, 'Закрыть'))], 'wide');
  if (document.activeElement) document.activeElement.blur();
}
$('partnersBtn').addEventListener('click', () => { cs.checked.clear(); partners(); });
$('depositsBtn').addEventListener('click', () => depositsList());

function payChecked() {
  const ids = [...cs.checked];
  if (!ids.length) { toast('Отметьте работы в списке.'); return; }
  payDialog(ids, partners, () => { cs.checked.clear(); partners(); });
}

// --- Оплатить партнёру: наличные (РКО), безнал, другое ------------------------
async function payDialog(ids, back, onPaid) {
  const info = await act(() => api('GET', `/api/cash/partners/pay?ids=${ids.join(',')}`));
  if (!info) return;
  let method = info.methods[0].key;
  const options = h('div', {class: 'cs-methods', role: 'radiogroup', 'aria-label': 'Чем платим'});
  const draw = () => options.replaceChildren(...info.methods.map((m) => h('button', {type: 'button', role: 'radio',
    class: 'opt' + (m.key === method ? ' on' : ''), 'aria-checked': String(m.key === method),
    onclick: () => { method = m.key; draw(); }},
  h('span', {class: 'cs-radio' + (m.key === method ? ' on' : '')}), h('span', {}, h('b', {}, m.title), h('small', {}, m.hint)))));
  draw();
  const note = h('input', {class: 'field', maxlength: 300, 'aria-label': 'Пометка'});
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Оплачено');
  win('Оплатить партнёру', h('form', {class: 'cs-pay', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    save.disabled = true;
    const res = await act(() => moneyApi('POST', '/api/cash/partners/pay', {ids: info.ids, method, note: note.value}));
    save.disabled = false;
    if (!res) return;
    toast(res.message);
    loadCash();
    onPaid();
  }},
  h('p', {class: 'cs-what-pay'}, info.what), h('p', {class: 'cs-total'}, info.total), options,
  h('div', {class: 'form'}, h('label', {}, 'Пометка'), note),
  h('div', {class: 'acts2 cs-acts'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'), save)),
  'mid', back);
  note.focus();
}

// --- Карточка работы ------------------------------------------------------------
async function jobCard(id) {
  const t = await act(() => api('GET', `/api/cash/partners/${id}`));
  if (!t) return;
  const our = h('input', {class: 'field cs-price', inputmode: 'decimal', value: t.our, 'aria-label': 'Цена клиенту', disabled: !t.prices});
  const theirs = h('input', {class: 'field cs-price', inputmode: 'decimal', value: t.theirs, 'aria-label': 'Цена партнёра',
    placeholder: 'не указана', disabled: !t.prices});
  const run = async (path, body) => {
    const res = await act(() => api('POST', `/api/cash/partners/${id}/${path}`, body || {}));
    // Не вышло — окно с введёнными ценами остаётся, ошибка — подсказкой
    if (res) { toast(res.message); jobCard(id); } else if ($('modal').hidden) jobCard(id);
  };
  const doAction = async (a) => {
    if (a.do === 'client_yes') return run('client', {yes: true});
    if (a.do === 'client_no') return run('client', {yes: false});
    if (a.do === 'finish') return run('finish');
    if (a.do === 'pay') return payDialog([id], () => jobCard(id), () => jobCard(id));
    if (a.do === 'refuse') {
      if (await ask('Отказ', 'Партнёр не возьмётся? Работа закроется, строка уйдёт из неоплаченного наряда.', 'Отказ партнёра', true)) return run('refuse');
      return null;
    }
  };
  // Партнёр и зарплата с этой работы (04.12.2026): вписать можно и потом
  const party = h('select', {class: 'field', 'aria-label': 'Партнёр', disabled: !t.prices}, h('option', {value: ''}, t.paint ? '— не указан —' : '— выберите —'),
    t.parties.map((p) => h('option', {value: p.uid, selected: p.uid === t.party}, p.title)));
  const to = h('select', {class: 'field', 'aria-label': 'Зарплата с этой работы'}, t.salary_to.map(([k, v]) => h('option', {value: k, selected: k === t.salary.to}, v)));
  const creator = h('select', {class: 'field', 'aria-label': 'Кто оформил'}, h('option', {value: ''}, '— кто оформил —'),
    t.people.map((p) => h('option', {value: p.id, selected: p.id === t.salary.creator}, p.title)));
  const people = new Set(t.salary.people);
  const who = h('div', {class: 'cs-people'}, t.people.map((p) => h('label', {class: 'cs-check'}, h('input', {type: 'checkbox', checked: people.has(p.id),
    onchange: (e) => { if (e.target.checked) people.add(p.id); else people.delete(p.id); }}), p.name)));
  const mode = h('select', {class: 'field', 'aria-label': 'Как начислять'}, t.modes.map(([k, v]) => h('option', {value: k, selected: k === t.salary.mode}, v)));
  const value = h('input', {class: 'field cs-price', inputmode: 'decimal', value: t.salary.value, 'aria-label': 'Сколько', placeholder: 'сколько'});
  const drawRule = () => {
    creator.hidden = to.value !== 'creator';
    who.hidden = to.value !== 'people';
    mode.hidden = to.value === 'none';
    value.hidden = to.value === 'none' || mode.value === 'margin_all';
  };
  to.addEventListener('change', drawRule);
  mode.addEventListener('change', drawRule);
  drawRule();
  const rule = h('div', {class: 'form cs-rule'},
    h('label', {}, 'Партнёр'), party,
    h('label', {}, 'Зарплата с работы'), h('div', {class: 'row'}, to, creator, mode, value),
    h('div', {class: 'full'}, who, h('button', {type: 'button', class: 'btn', onclick: () => run('rule', {party: party.value,
      salary: {to: to.value, mode: mode.value, value: value.value, people: [...people], creator: creator.value || null}})}, 'Сохранить партнёра и зарплату')));
  win(`Работа ${t.num}`, [
    h('div', {class: 'cs-jhead'}, h('b', {}, t.title), h('span', {class: 'cs-status tone-' + t.tone}, t.status_title)),
    h('p', {class: 'muted cs-info'}, t.info),
    h('div', {class: 'cs-prices'},
      h('label', {}, 'Цена клиенту', our), h('label', {}, 'Цена партнёра', theirs), h('span', {class: 'muted'}, t.margin)),
    t.prices ? h('div', {}, h('button', {type: 'button', class: 'btn', onclick: () => run('prices', {our: our.value, theirs: theirs.value})}, 'Сохранить цены')) : null,
    t.status === 'refused' ? null : rule,
    t.paid ? h('p', {class: 'cs-paid'}, t.paid) : null,
    h('div', {class: 'cs-jacts'},
      t.actions.map((a) => h('button', {type: 'button', class: 'btn' + (a.main ? ' accent' : '') + (a.do === 'refuse' ? ' danger' : ''),
        onclick: () => doAction(a)}, a.title)),
      h('button', {type: 'button', class: 'btn cs-right', onclick: closeModal}, 'Закрыть'))], 'mid', afterJob);
}

// --- + Работа у партнёра ----------------------------------------------------------
async function newJob() {
  const f = await act(() => api('GET', '/api/cash/partners/form'));
  if (!f) return;
  if (!f.parties.length) {
    win('Работа у партнёра', [h('p', {style: 'margin:0'}, f.message),
      h('div', {class: 'acts2 cs-acts'}, h('span'), h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Закрыть'))],
    null, afterJob);
    return;
  }
  let kind = f.kinds[0][0];
  let offers = [];
  const salary = {to: PARAMS.get('salary') || f.sal_none, mode: f.default_mode, people: new Set()};
  const needs = h('input', {type: 'checkbox', checked: f.needs_client.includes(kind)});
  const kindRow = picks('cs-kinds', f.kinds, kind, (k) => { kind = k; needs.checked = f.needs_client.includes(k); });
  const party = h('select', {class: 'field', 'aria-label': 'Партнёр'}, h('option', {value: ''}, '— выберите —'),
    f.parties.map((p) => h('option', {value: p.uid}, p.title)));
  const list = h('datalist', {id: 'offerList'});
  const offer = h('input', {class: 'field', list: 'offerList', maxlength: 200, 'aria-label': 'Услуга'});
  const plate = h('input', {class: 'field cs-plate', maxlength: 15, 'aria-label': 'Номер машины', placeholder: 'Номер'});
  const client = h('input', {class: 'field', 'aria-label': 'Клиент', placeholder: 'Клиент'});
  const phone = h('input', {class: 'field', inputmode: 'tel', 'aria-label': 'Телефон', placeholder: 'Телефон'});
  const our = h('input', {class: 'field cs-price', inputmode: 'decimal', 'aria-label': 'Цена клиенту'});
  const theirs = h('input', {class: 'field cs-price', inputmode: 'decimal', 'aria-label': 'Цена партнёра'});
  const creator = h('select', {class: 'field', 'aria-label': 'Оформил'}, h('option', {value: ''}, '— не выбран —'),
    f.people.map((p) => h('option', {value: p.id, selected: p.id === f.creator}, p.title)));
  // Зарплата с этой работы: кому, кому именно, как и сколько
  const toRow = picks('cs-kinds', f.salary_to, salary.to, (k) => { salary.to = k; drawSalary(); });
  const peopleRow = h('div', {class: 'cs-people'});
  const drawPeople = () => peopleRow.replaceChildren(...f.people.map((p) => h('label', {class: 'cs-check'},
    h('input', {type: 'checkbox', checked: salary.people.has(p.id),
      onchange: (e) => { if (e.target.checked) salary.people.add(p.id); else salary.people.delete(p.id); }}), p.name)));
  const mode = h('select', {class: 'field', 'aria-label': 'Как начислять'},
    f.modes.map(([k, t]) => h('option', {value: k, selected: k === salary.mode}, t)));
  const value = h('input', {class: 'field cs-price', inputmode: 'decimal', 'aria-label': 'Сколько'});
  const howRow = h('div', {class: 'row'}, mode, value);
  const howHint = h('span', {class: 'hint'}, 'Сколько — % или ₽; для «вся маржа» не нужно');
  const peopleLabel = h('label', {}, 'Кому именно');
  const howLabel = h('label', {}, 'Как, сколько');
  function drawSalary() {
    toRow.set(salary.to);
    drawPeople();
    peopleLabel.hidden = peopleRow.hidden = salary.to !== f.sal_people;
    howLabel.hidden = howRow.hidden = howHint.hidden = salary.to === f.sal_none;
  }
  drawSalary();
  party.addEventListener('change', async () => {
    offers = [];
    list.replaceChildren();
    if (!party.value) return;
    const res = await act(() => api('GET', `/api/cash/partners/offerings?party=${encodeURIComponent(party.value)}`));
    if (!res) return;
    offers = res.offerings;
    list.replaceChildren(...offers.map((o) => h('option', {value: o.name})));
  });
  // Выбрали постоянную услугу партнёра — вид, цены и зарплата из неё
  offer.addEventListener('input', () => {
    const o = offers.find((x) => x.name === offer.value);
    if (!o) return;
    kind = o.kind || f.kinds[0][0];
    kindRow.set(kind);
    needs.checked = f.needs_client.includes(kind);
    our.value = o.our;
    theirs.value = o.theirs;
    salary.to = o.salary_to || f.sal_none;
    salary.mode = o.salary_mode || f.default_mode;
    mode.value = salary.mode;
    value.value = o.salary_value;
    salary.people = new Set(o.salary_people);
    drawSalary();
  });
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Оформить');
  const form = h('form', {class: 'form cs-job', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    save.disabled = true;
    const res = await act(() => api('POST', '/api/cash/partners/job', {party: party.value, name: offer.value, kind,
      order_id: fromOrder, plate: plate.value, client: client.value, phone: phone.value, our: our.value, theirs: theirs.value,
      needs_client: needs.checked, creator_id: creator.value || null,
      salary: {to: salary.to, mode: mode.value, value: value.value, people: [...salary.people]}}));
    save.disabled = false;
    if (!res) return;
    toast(res.message);
    closeTo(afterJob);
  }},
  h('label', {}, 'Вид'), kindRow,
  h('label', {}, 'Партнёр'), party,
  h('label', {}, 'Услуга'), h('div', {}, offer, list),
  h('span', {class: 'hint'}, 'Из списка партнёра — цены и зарплата подставятся; или напишите свою. Название — как в наряде и чеке.'),
  // Из наряда машина и клиент уже известны — в наряд и встанет
  fromOrder ? [h('label', {}, 'Наряд'), h('span', {}, `№${fromOrder} — работа встанет в этот наряд`)]
    : [h('label', {}, 'Машина'), h('div', {class: 'cs-trio'}, plate, client, phone),
      h('span', {class: 'hint'}, 'Номер, клиент, телефон — можно не заполнять')],
  h('label', {}, 'Цена клиенту'), h('div', {class: 'row'}, our, h('span', {class: 'muted cs-small'}, '₽')),
  h('label', {}, 'Цена партнёра'), h('div', {class: 'row'}, theirs, h('span', {class: 'muted cs-small'}, '₽, пусто — согласуем с партнёром')),
  h('span'), h('label', {class: 'cs-check'}, needs, 'Цену согласовать с клиентом, когда партнёр назовёт свою'),
  h('label', {}, 'Оформил'), creator,
  h('div', {class: 'full cs-sep'}, 'Зарплата с этой работы'),
  h('label', {}, 'Кому'), toRow,
  peopleLabel, peopleRow,
  howLabel, howRow, howHint,
  h('div', {class: 'acts2 full cs-acts'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'), save));
  win('Работа у партнёра', form, 'mid', afterJob);
  party.focus();
}

// --- Запуск ----------------------------------------------------------------------
function drawHeader() {
  drawMode(cs.enabled, cs.mode, (d) => { cs.mode = d; drawHeader(); });
  drawNav('Касса', cs.mode);
}

(async function start() {
  setupModal();
  if (!TOKEN) { toast('Откройте новый вид из программы', true); return; }
  const board = await act(() => api('GET', '/api/board'));
  if (board) {
    cs.enabled = board.enabled.length ? board.enabled : ['tire'];
    if (!cs.enabled.includes(cs.mode)) cs.mode = cs.enabled[0];
  }
  drawHeader();
  await loadCash();
  // Для снимков и ссылок: открыть окно сразу (#open=in|out|partners|job|card-<id>)
  const open = PARAMS.get('open');
  if (open === 'deposits') depositsList();
  else if (open === 'in' || open === 'out') newOrder(open);
  else if (open === 'partners') partners();
  else if (open === 'all') { cs.allJobs = true; partners(); }
  else if (open === 'job') embedOpen(newJob());
  else if (open && open.startsWith('card-')) embedOpen(jobCard(Number(open.slice(5))));
  else if (open && open.startsWith('pay-')) payDialog(open.slice(4).split(','), partners, partners);
  else if (open && open.startsWith('rev-')) reverseOrder(Number(open.slice(4)));
  // Оплаты нарядов идут весь день — касса обновляется сама, пока на неё смотрят
  setInterval(() => { if ($('modal').hidden && !document.hidden) loadCash(); }, 20000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && $('modal').hidden) loadCash(); });
})();
window.addEventListener('resize', () => { clearTimeout(cs.resize); cs.resize = setTimeout(() => drawNav('Касса', cs.mode), 150); });
