// Раздел «Клиенты» в новом виде. Раскладка — как в старом экране: подвкладки
// «Клиенты» (поиск, список, карточка клиента окном) и «История нарядов»
// (поиск «что помню», подробности, возврат, гарантия, чек, удаление).
'use strict';

const cl = {mode: PARAMS.get('mode') || localGet('mode') || 'tire', enabled: ['tire'],
  page: PARAMS.get('tab') || localGet('cl.page') || 'clients',
  clients: [], selected: null, applied: '',
  history: null, hQuery: '', hPage: 1, hSelected: null, hCar: '', hFrom: '', hTo: '',
  card: null, cardId: null, car: null};

// --- Окна ----------------------------------------------------------------------
function box(title, body, wide, over) {
  document.querySelector('#modal .modal').classList.toggle('cl-wide', Boolean(wide));
  openModal(title, body, null, over);
  // Фокус на поле ввода — да; на кнопке — нет: обводка выглядит как «выделенная»
  if (document.activeElement && document.activeElement.tagName === 'BUTTON') document.activeElement.blur();
}
const ask = confirmModal;
function info(title, text) {
  box(title, [h('p', {style: 'margin:0 0 6px'}, text),
    h('div', {class: 'cl-mfoot'}, h('button', {type: 'button', class: 'btn', onclick: closeModal}, 'Понятно'))]);
}
// Короткий ответ: поле и две кнопки. Возвращает текст или null (отмена)
function askText(title, label, opts) {
  opts = opts || {};
  return new Promise((resolve) => {
    let done = false;
    const finish = (value) => { if (!done) { done = true; closeModal(); resolve(value); } };
    const input = h('input', {class: 'field', value: opts.value || '', maxlength: opts.max || 200,
      'aria-label': label, style: opts.plate ? 'text-transform:uppercase;font-weight:700' : null});
    box(title, h('form', {class: 'cl-form', autocomplete: 'off', onsubmit: (e) => { e.preventDefault(); finish(input.value); }},
      opts.text ? h('p', {class: 'cl-note full'}, opts.text) : null,
      h('label', {}, label), input,
      h('div', {class: 'acts2 full', style: 'margin-top:6px'},
        h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'),
        h('button', {type: 'submit', class: 'btn accent lg'}, opts.ok || 'Готово'))));
    input.focus();
    onGone(() => { if (!done) { done = true; resolve(null); } });
  });
}

function goOrder(id) { nav(`/orders#token=${encodeURIComponent(TOKEN)}&order=${id}`); }

// --- Шапка и подвкладки ----------------------------------------------------------
function drawHeader() {
  drawMode(cl.enabled, cl.mode, (d) => { cl.mode = d; drawHeader(); });
  drawNav('Клиенты', cl.mode);
}

function showPage(page) {
  if (page !== 'history') page = 'clients';
  cl.page = page;
  localSet('cl.page', page);
  for (const b of $('pages').querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.page === page));
  $('clientsPage').hidden = page !== 'clients';
  $('historyPage').hidden = page !== 'history';
  if (page === 'history' && !cl.history) loadHistory();
}
$('pages').addEventListener('click', (e) => { if (e.target.dataset.page) showPage(e.target.dataset.page); });

// --- Клиенты ---------------------------------------------------------------------
async function loadClients(query) {
  if (query !== undefined) cl.applied = query;
  const data = await act(() => api('GET', '/api/clients?q=' + encodeURIComponent(cl.applied)));
  if (!data) return null;
  cl.clients = data.clients;
  if (data.enabled && data.enabled.length) cl.enabled = data.enabled;
  if (!cl.clients.some((c) => c.id === cl.selected)) cl.selected = null;
  drawClients(data);
  return data;
}

function drawClients(data) {
  const status = $('clientStatus');
  if (data) {
    status.textContent = data.status;
    status.className = data.found ? 'tone-free' : 'tone-late';
  }
  $('clientRows').replaceChildren(...cl.clients.map((c) => h('tr', {'aria-selected': String(c.id === cl.selected),
    onclick: () => { cl.selected = c.id; drawClients(); }, ondblclick: () => { cl.selected = c.id; openCard(c.id); }},
  h('td', {}, h('b', {}, c.name)), h('td', {}, c.phone), h('td', {class: 'wrap'}, c.plates),
  h('td', {class: 'num'}, String(c.visits)), h('td', {class: 'num'}, c.total))));
  $('clientEmpty').hidden = cl.clients.length > 0;
  $('clientEmpty').textContent = data ? data.status : $('clientEmpty').textContent;
}

$('clientForm').addEventListener('submit', (e) => {
  e.preventDefault();
  loadClients($('clientQuery').value.trim());
});
$('clientAll').addEventListener('click', () => { $('clientQuery').value = ''; loadClients(''); });
$('clientOpen').addEventListener('click', () => {
  if (!cl.selected) { toast('Выберите клиента в списке', true); return; }
  openCard(cl.selected);
});

// --- Карточка клиента --------------------------------------------------------------
async function openCard(id) {
  cl.cardId = id;
  cl.car = null;
  if (!await loadCard()) { cl.cardId = null; return; }
  $('cardBack').hidden = false;
  $('cName').focus();
}

async function loadCard() {
  const d = await act(() => api('GET', `/api/clients/${cl.cardId}`));
  if (!d) return false;
  cl.card = d;
  $('cardTitle').textContent = 'Карточка клиента' + (d.name ? ' · ' + d.name : '');
  $('cName').value = d.name;
  $('cPhone').value = d.phone;
  $('cPhone2').value = d.phone2 || '';
  drawCardLists();
  return true;
}

function drawCardLists() {
  const d = cl.card;
  $('cGroup').textContent = d.group || '';
  $('cGroup').hidden = !d.group;
  $('cSummary').textContent = [d.summary, d.discount].filter(Boolean).join('\n');
  if (!d.cars.some((c) => c.plate === cl.car)) cl.car = null;
  $('carRows').replaceChildren(...d.cars.map((c) => h('tr', {'aria-selected': String(c.plate === cl.car),
    onclick: () => { cl.car = c.plate; drawCardLists(); }, ondblclick: () => { cl.car = c.plate; editCar(c.plate); }},
  h('td', {}, h('b', {}, c.plate)), h('td', {}, c.type_title), h('td', {}, c.diameter || '—'), h('td', {}, c.wheels_title))));
  $('carEmpty').hidden = d.cars.length > 0;
  $('cRecs').replaceChildren(...(d.recommendations.length
    ? d.recommendations.map((r) => h('p', {}, h('b', {}, `${r.date} · ${r.plate}`), r.text))
    : [h('p', {class: 'muted'}, 'Рекомендаций пока нет')]));
  // Нажали машину — только её наряды (16.12.2026)
  const visits = cl.car ? d.visits.filter((v) => v.plate === cl.car) : d.visits;
  $('visitHead').textContent = cl.car ? `История визитов · ${cl.car}` : 'История визитов';
  $('visitAll').hidden = !cl.car;
  $('visitRows').replaceChildren(...visits.map((v) => h('tr', {class: 'cl-click', title: 'Двойной щелчок — наряд',
    ondblclick: () => details(v.id)},
    h('td', {}, v.date), h('td', {class: 'num'}, String(v.id)), h('td', {}, v.plate),
    h('td', {class: 'num'}, String(v.count)), h('td', {class: 'num'}, v.total),
    h('td', {class: 'cl-back'}, v.refunded ? h('span', {class: 'muted'}, `возвращено ${v.refunded}`) : null,
      v.can_refund ? h('button', {type: 'button', class: 'btn cl-mini', onclick: () => refundOrder(v.id)}, 'Возврат') : null))));
  $('visitEmpty').hidden = visits.length > 0;
}

function closeCard() {
  if ($('cardBack').hidden) return;
  $('cardBack').hidden = true;
  cl.cardId = null;
  // Открыли из наряда — закрыли карточку, вернулись к наряду
  const then = cl.cardThen;
  cl.cardThen = null;
  if (then) { then(); return; }
  if (EMBED) return;
  // Клиенту могли добавить машину или поправить телефон — список свежий
  loadClients();
}
$('cardClose').addEventListener('click', closeCard);
$('visitAll').addEventListener('click', () => { cl.car = null; drawCardLists(); });
$('cardDone').addEventListener('click', closeCard);
// Esc: сначала закрывается окно-вопрос (common.js), потом — карточка
window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && $('modal').hidden && !$('cardBack').hidden) closeCard();
}, true);

$('cardForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const res = await act(() => api('PATCH', `/api/clients/${cl.cardId}`,
    {name: $('cName').value, phone: $('cPhone').value, phone2: $('cPhone2').value}));
  if (!res) return;
  await loadCard();
  toast(res.message);
});

// Группа: только коды, расшифровки на экране нет (решение владельца 28.10.2026)
$('cGroupBtn').addEventListener('click', async () => {
  const g = await act(() => api('GET', `/api/clients/${cl.cardId}/groups`));
  if (!g) return;
  const choose = async (groupId) => {
    const res = await act(() => api('POST', `/api/clients/${cl.cardId}/group`, {group_id: groupId}));
    if (!res) return;
    closeModal();
    loadCard();
  };
  box('Группа клиента', [
    g.groups.length ? null : h('p', {class: 'cl-note'}, 'Групп нет. Заведите их в «Настройки» → «Группы клиентов».'),
    h('div', {class: 'cl-groups'}, g.groups.map((x) => h('button', {type: 'button',
      class: 'btn' + (x.id === g.current ? ' on' : ''), 'aria-pressed': String(x.id === g.current),
      onclick: () => choose(x.id)}, x.code))),
    h('div', {class: 'acts2', style: 'margin-top:6px'},
      g.current !== null ? h('button', {type: 'button', class: 'btn', onclick: () => choose(null)}, 'Снять группу') : h('span'),
      h('button', {type: 'button', class: 'btn', onclick: closeModal}, 'Закрыть'))]);
});

function selectedCar() {
  if (!cl.car) toast('Выберите автомобиль в списке', true);
  return cl.car;
}

$('carAdd').addEventListener('click', async () => {
  const plate = await askText('Новый автомобиль', 'Госномер', {plate: true, max: 15, ok: 'Добавить'});
  if (!plate || !plate.trim()) return;
  let res = await act(() => api('POST', `/api/clients/${cl.cardId}/cars`, {plate}));
  if (!res) return;
  if (res.ask) {
    if (!await ask('Машина уже закреплена', res.ask, 'Переписать')) return;
    res = await act(() => api('POST', `/api/clients/${cl.cardId}/cars`, {plate, confirmed: true}));
    if (!res) return;
  }
  cl.car = res.plate;
  await loadCard();
  editCar(res.plate);
});

function editCar(plate) {
  const car = cl.card.cars.find((c) => c.plate === plate);
  if (!car) return;
  const plateEl = h('input', {class: 'field', value: car.plate, maxlength: 15, 'aria-label': 'Госномер',
    style: 'text-transform:uppercase;font-weight:700'});
  const type = h('select', {class: 'field', 'aria-label': 'Тип транспорта'},
    cl.card.types.map(([k, t]) => h('option', {value: k, selected: k === car.type}, t)));
  const diameter = h('select', {class: 'field', 'aria-label': 'Диаметр'},
    car.diameter ? null : h('option', {value: '', selected: true}, '—'),
    cl.card.diameters.map((r) => h('option', {value: r, selected: r === car.diameter}, r)));
  const wheels = h('select', {class: 'field', 'aria-label': 'Колёса'},
    [['unknown', 'Не выяснено'], ['assembled', 'В сборе (на дисках)'], ['tires', 'Без дисков (только шины)']]
      .map(([k, t]) => h('option', {value: k, selected: k === car.wheels}, t)));
  box(`Автомобиль ${car.plate}`, h('form', {class: 'cl-form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => api('PATCH', `/api/clients/${cl.cardId}/cars`, {plate: car.plate,
      new_plate: plateEl.value, vehicle_type: type.value, diameter: diameter.value, wheels: wheels.value}));
    if (!res) return;
    closeModal();
    cl.car = res.plate;
    loadCard();
  }}, h('label', {}, 'Госномер'), plateEl, h('label', {}, 'Тип транспорта'), type,
  h('label', {}, 'Диаметр'), diameter, h('label', {}, 'Колёса'), wheels,
  h('div', {class: 'acts2 full', style: 'margin-top:6px'},
    h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'),
    h('button', {type: 'submit', class: 'btn accent lg'}, 'Сохранить'))));
}

$('carDetach').addEventListener('click', async () => {
  const plate = selectedCar();
  if (!plate) return;
  if (!await ask('Открепить автомобиль', `Открепить ${plate} от этого клиента? Автомобиль и вся история нарядов останутся в базе.`, 'Открепить')) return;
  const res = await act(() => api('POST', `/api/clients/${cl.cardId}/cars/detach`, {plate}));
  if (res) { toast(res.message); loadCard(); }
});

$('carDelete').addEventListener('click', async () => {
  const plate = selectedCar();
  if (!plate) return;
  let res = await act(() => api('POST', `/api/clients/${cl.cardId}/cars/delete`, {plate}));
  if (!res) return;
  if (res.blocked) { info('Удалить нельзя', res.blocked); return; }
  if (res.ask) {
    if (!await ask('Удаление автомобиля', res.ask, 'Удалить', true)) return;
    res = await act(() => api('POST', `/api/clients/${cl.cardId}/cars/delete`, {plate, confirmed: true}));
    if (!res) return;
  }
  toast(res.message);
  loadCard();
});

// --- История нарядов -------------------------------------------------------------
async function loadHistory(query, page) {
  const q = query !== undefined ? query : cl.hQuery;
  const p = page !== undefined ? page : cl.hPage;
  const enc = encodeURIComponent;
  // Ответ на устаревший запрос не рисуем: пришёл позже нового — перекрыл бы его
  const seq = cl.hSeq = (cl.hSeq || 0) + 1;
  const data = await act(() => api('GET', `/api/history?q=${enc(q)}&page=${p}&car=${enc(cl.hCar)}&from=${cl.hFrom}&to=${cl.hTo}`));
  if (!data || seq !== cl.hSeq) return null;
  // Ничего не нашлось — список остаётся, как был
  if (data.nothing) { info('Ничего не найдено', data.nothing); return null; }
  cl.history = data;
  cl.hQuery = data.query;
  cl.hPage = data.page;
  if (!data.orders.some((o) => o.id === cl.hSelected)) cl.hSelected = null;
  drawHistory();
  return data;
}

function drawHistory() {
  const d = cl.history;
  $('historyInfo').textContent = d.info;
  $('historyFilter').hidden = !d.filter;
  $('historyFilter').textContent = d.filter || '';
  $('historyRows').replaceChildren(...d.orders.map((o) => h('tr', {class: o.state || null,
    'aria-selected': String(o.id === cl.hSelected),
    onclick: () => { cl.hSelected = o.id; drawHistory(); }, ondblclick: () => { cl.hSelected = o.id; details(o.id); }},
  h('td', {class: 'cl-ic', title: o.hint || null}, o.icon), h('td', {}, o.created), h('td', {}, o.paid),
  h('td', {class: 'num'}, h('b', {}, String(o.id))), h('td', {}, h('b', {}, o.plate)),
  h('td', {}, o.client, o.phones ? h('div', {class: 'muted'}, o.phones) : null),
  h('td', {}, o.services, o.storage ? h('div', {class: 'muted'}, o.storage) : null),
  h('td', {class: 'num'}, o.amount), h('td', {}, o.payment))));
  $('historyEmpty').hidden = d.orders.length > 0;
  // Дни и машина (16.12.2026)
  $('dayFrom').value = d.day_from || '';
  $('dayTo').value = d.day_to || '';
  const day = !d.day_from && !d.day_to ? 'all'
    : d.day_from === d.day_to && d.day_from === d.days.today ? 'today'
      : d.day_from === d.day_to && d.day_from === d.days.yesterday ? 'yesterday' : '';
  for (const b of $('dayPick').querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.day === day));
  $('carOff').hidden = !d.car;
  $('carOff').textContent = d.car ? `Машина ${d.car}  ×` : '';
  $('pageText').textContent = `Страница ${d.page} из ${d.pages}`;
  $('prevPage').disabled = d.page <= 1;
  $('nextPage').disabled = d.page >= d.pages;
}

$('historyForm').addEventListener('submit', (e) => {
  e.preventDefault();
  const q = $('historyQuery').value.trim();
  if (!q) { toast('Введите номер машины, телефон, имя или номер наряда', true); return; }
  loadHistory(q, 1);
});
$('historyAll').addEventListener('click', () => {
  $('historyQuery').value = '';
  cl.hCar = cl.hFrom = cl.hTo = '';
  loadHistory('', 1);
});
$('dayPick').addEventListener('click', (e) => {
  const day = e.target.dataset.day;
  if (!day || !cl.history) return;
  const value = day === 'all' ? '' : cl.history.days[day];
  cl.hFrom = cl.hTo = value;
  loadHistory(cl.hQuery, 1);
});
for (const id of ['dayFrom', 'dayTo']) $(id).addEventListener('change', () => {
  cl.hFrom = $('dayFrom').value;
  cl.hTo = $('dayTo').value || $('dayFrom').value;
  if (!cl.hFrom) cl.hFrom = cl.hTo;
  loadHistory(cl.hQuery, 1);
});
$('carOff').addEventListener('click', () => { cl.hCar = ''; loadHistory(cl.hQuery, 1); });
// Все наряды машины: история только по ней, без поиска и дней
function carOrders(plate) {
  if (!$('cardBack').hidden) { cl.cardThen = null; closeCard(); }
  closeModal();
  $('historyQuery').value = '';
  cl.hCar = plate;
  cl.hFrom = cl.hTo = '';
  cl.history = null;
  cl.hQuery = '';
  cl.hPage = 1;
  showPage('history');   // сама загрузит — уже по машине
}
$('prevPage').addEventListener('click', () => loadHistory(cl.hQuery, cl.hPage - 1));
$('nextPage').addEventListener('click', () => loadHistory(cl.hQuery, cl.hPage + 1));

function selectedOrder() {
  if (!cl.hSelected) toast('Выберите наряд в списке', true);
  return cl.hSelected;
}

async function details(id) {
  const d = await act(() => api('GET', `/api/history/${id}`));
  if (!d) return;
  const kv = (rows) => h('dl', {class: 'kv'}, rows.map(([k, v]) => [h('dt', {}, k), h('dd', {}, v)]));
  box(`Наряд №${d.id}`, [kv(d.rows),
    h('h3', {class: 'cl-h3'}, 'Услуги'),
    h('div', {class: 'cl-mtable'}, h('table', {class: 'table cl-table cl-static'},
      h('thead', {}, h('tr', {}, h('th', {}, 'Услуга'), h('th', {class: 'num'}, 'Кол-во'), h('th', {class: 'num'}, 'Скидка'),
        h('th', {class: 'num'}, 'Цена'), h('th', {class: 'num'}, 'Итого'))),
      h('tbody', {}, d.items.map((i) => h('tr', {class: i.refunded ? 'refunded' : null},
        h('td', {class: 'wrap'}, i.name + (i.refunded ? ' · возвращено' : '')), h('td', {class: 'num'}, String(i.quantity)),
        h('td', {class: 'num'}, `${i.discount}%`), h('td', {class: 'num'}, i.price), h('td', {class: 'num'}, i.total)))))),
    kv(d.foot),
    h('p', {class: 'cl-total'}, `Итого: ${d.total}`),
    // Переходы (16.12.2026): клиент, все наряды машины, хранение
    h('div', {class: 'cl-mfoot cl-links'},
      d.client_id ? h('button', {type: 'button', class: 'btn', onclick: () => {
        if (cl.cardId === d.client_id && !$('cardBack').hidden) { closeModal(); return; }
        closeModal();
        cl.cardThen = () => details(d.id);
        openCard(d.client_id);
      }}, 'Клиент') : null,
      d.plate ? h('button', {type: 'button', class: 'btn', onclick: () => carOrders(d.plate)}, `Все наряды ${d.plate}`) : null,
      d.storage.map((s) => [
        h('button', {type: 'button', class: 'btn', onclick: () => storageDocs(s, d.id)}, `Документы · ${s.title}`),
        s.stored ? h('button', {type: 'button', class: 'btn accent', onclick: () => storageRelease(s, d.id)}, `Выдать с хранения №${s.id}`) : null])),
    h('div', {class: 'cl-mfoot'},
      d.can_delete ? h('button', {type: 'button', class: 'btn danger', onclick: () => deleteOrder(d.id)}, 'Удалить наряд') : null,
      h('button', {type: 'button', class: 'btn', onclick: closeModal}, 'Закрыть'))], true);
}

// Хранение из наряда (16.12.2026): те же документы и выдача, что в «Хранении шин»
function storageDocs(s, orderId) {
  const go = (what) => async (e) => {
    const b = e.currentTarget;
    b.disabled = true;
    const res = await act(() => api('POST', `/api/storage/${s.id}/reprint`, {what}));
    b.disabled = false;
    if (res) toast(res.message);
  };
  box(`Документы · ${s.title}`, [h('div', {class: 'cl-stack'},
    h('button', {type: 'button', class: 'btn lg wide', onclick: go('accept')}, 'Акт приёма (2 экз.)'),
    s.stored ? null : h('button', {type: 'button', class: 'btn lg wide', onclick: go('release')}, 'Акт выдачи (2 экз.)'),
    h('button', {type: 'button', class: 'btn lg wide', onclick: dismissModal}, 'Назад'))], false, true);
}
async function storageRelease(s, orderId) {
  if (!await ask('Выдать комплект', `Выдать комплект №${s.id} (наряд №${orderId})?`, 'Выдать')) { details(orderId); return; }
  const res = await act(() => api('POST', `/api/storage/${s.id}/release`, {}));
  if (!res) { details(orderId); return; }
  const printBtn = h('button', {type: 'button', class: 'btn accent lg wide', onclick: async () => {
    printBtn.disabled = true;
    const done = await act(() => api('POST', `/api/storage/${s.id}/release-act`, {}));
    printBtn.disabled = false;
    if (done) { toast(done.message); details(orderId); }
  }}, 'Печать документов');
  box(`Комплект №${s.id} выдан`, [
    h('p', {class: 'banner ' + (res.act === false ? 'warn' : 'ok')}, res.act === false ? res.message : `Акт выдачи №${s.id} создан`),
    h('p', {class: 'muted'}, 'На печать: акт выдачи (2 экз.).'),
    h('div', {class: 'cl-stack'}, printBtn,
      h('button', {type: 'button', class: 'btn lg wide', onclick: () => details(orderId)}, 'К наряду'))]);
  if (cl.history) loadHistory();
}

// Возврат — по услугам, галочками (решение владельца 15.11.2026)
async function refundOrder(id) {
  const f = await act(() => api('GET', `/api/history/${id}/refund`));
  if (!f) return;
  let kind = 'refund';
  const marks = [];
  const sum = h('p', {class: 'cl-sum'});
  const cash = f.mixed ? h('input', {class: 'field', inputmode: 'decimal', 'aria-label': 'Наличными из кассы'}) : null;
  const chosen = () => marks.filter((m) => m.box.checked);
  const amount = () => {
    const list = chosen();
    if (list.length === marks.length) return f.available;
    return Math.round(list.reduce((s, m) => s + m.money, 0) * 100) / 100;
  };
  const fmt = (v) => v.toLocaleString('ru-RU', {minimumFractionDigits: 0, maximumFractionDigits: 2}) + ' ₽';
  const recount = () => {
    sum.textContent = `К возврату: ${fmt(amount())}`;
    if (cash) cash.value = String(Math.min(f.cash_left, amount()));
  };
  const lines = h('div', {class: 'cl-lines'}, f.lines.map((line) => {
    if (line.refunded) return h('div', {class: 'gone'}, `${line.name} — возвращено`);
    const input = h('input', {type: 'checkbox', checked: true, onchange: recount});
    marks.push({id: line.id, money: line.money, box: input});
    return h('label', {class: 'opt'}, input, h('span', {}, line.name), h('b', {class: 'r'}, line.money_text));
  }));
  const kinds = h('div', {class: 'seg cl-kind', role: 'group', 'aria-label': 'Что делаем'});
  const drawKinds = () => kinds.replaceChildren(...[['refund', 'Возврат денег клиенту'], ['reversal', 'Сторно (пробили по ошибке)']]
    .map(([k, t]) => h('button', {type: 'button', 'aria-pressed': String(k === kind), onclick: () => { kind = k; drawKinds(); }}, t)));
  drawKinds();
  const reason = h('input', {class: 'field', maxlength: 300, 'aria-label': 'Причина'});
  const title = `Возврат по наряду №${f.id}`;
  const form = h('form', {class: 'cl-form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    const items = chosen().map((m) => m.id);
    if (!items.length) { toast('Отметьте услуги, которые возвращаете', true); return; }
    if (cash && !/^\s*\d+([.,]\d+)?\s*$/.test(cash.value || '0')) { toast('Наличные — числом', true); return; }
    if (!reason.value.trim()) { toast('Укажите причину возврата', true); reason.focus(); return; }
    const what = kind === 'reversal' ? 'Сторно' : 'Возврат денег клиенту';
    const yes = await ask('Подтверждение', `${what} на сумму ${fmt(amount())} по наряду №${f.id}? Действие будет записано в журнал.`, 'Провести', true);
    if (!yes) return;
    const res = await act(() => api('POST', `/api/history/${f.id}/refund`,
      {items, reason: reason.value, kind, cash: cash ? cash.value : null}));
    if (!res) return;
    info('Готово', res.message);
    if (cl.cardId) loadCard(); else if (!EMBED) loadHistory();
  }},
  h('p', {class: 'cl-note full'}, `${f.plate} · оплачено ${f.paid_text}` + (f.already_text ? ` · уже возвращено ${f.already_text}` : '')),
  h('div', {class: 'full'}, kinds),
  h('label', {class: 'full'}, 'Что возвращаем'), h('div', {class: 'full'}, lines),
  h('div', {class: 'full'}, sum),
  cash ? [h('label', {}, 'Наличными, ₽'), cash, h('p', {class: 'cl-note full'}, f.split)] : (f.split ? h('p', {class: 'cl-note full'}, f.split) : null),
  h('label', {}, 'Причина'), reason,
  h('p', {class: 'cl-note full'}, 'Зарплата за отмеченные услуги откатится, списанное по ним вернётся на склад.'),
  h('div', {class: 'acts2 full', style: 'margin-top:4px'},
    h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'),
    h('button', {type: 'submit', class: 'btn lg danger'}, 'Провести')));
  recount();
  box(title, form);
}

async function warrantyOrder(id) {
  // Смена закрыта — сразу говорим, причину не спрашиваем
  if (!await act(() => api('POST', `/api/history/${id}/warranty`, {check: true}))) return;
  const reason = await askText('Гарантийная переделка', 'Что и почему',
    {text: `По наряду №${id} будет создан новый наряд — те же услуги по 0 ₽.`, ok: 'Создать наряд', max: 500});
  if (reason === null) return;
  const res = await act(() => api('POST', `/api/history/${id}/warranty`, {reason}));
  if (!res) return;
  toast(res.message);
  setTimeout(() => goOrder(res.order_id), 600);
}

async function reprintOrder(id) {
  const res = await act(() => api('POST', `/api/history/${id}/receipt`, {}));
  if (res) toast(res.message);
}

async function deleteOrder(id) {
  // Оплаченный: программа сразу ответит «только возврат»
  const res = await act(() => api('POST', `/api/history/${id}/delete`, {}));
  if (!res) return;
  if (!res.ask) { toast(res.message); loadHistory(); return; }
  const reason = h('input', {class: 'field', maxlength: 300, 'aria-label': 'Причина удаления'});
  box(`Удалить наряд №${id}?`, [
    h('p', {class: 'cl-note'}, 'Наряд пометится удалённым, начисления зарплаты отменятся, из статистики он уйдёт.'),
    h('div', {class: 'cl-form'}, h('label', {}, 'Причина'), reason),
    h('div', {class: 'acts2', style: 'margin-top:6px'},
      h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'),
      h('button', {type: 'button', class: 'btn lg danger', onclick: async () => {
        const done = await act(() => api('POST', `/api/history/${id}/delete`, {reason: reason.value, confirmed: true}));
        if (!done) return;
        closeModal();
        toast(done.message);
        loadHistory();
      }}, 'Удалить'))], false, true);
}

$('hRefund').addEventListener('click', () => { const id = selectedOrder(); if (id) refundOrder(id); });
$('hWarranty').addEventListener('click', () => { const id = selectedOrder(); if (id) warrantyOrder(id); });
$('hReceipt').addEventListener('click', () => { const id = selectedOrder(); if (id) reprintOrder(id); });
$('hDelete').addEventListener('click', () => { const id = selectedOrder(); if (id) deleteOrder(id); });

// --- Запуск ----------------------------------------------------------------------
(async function start() {
  setupModal();
  if (!TOKEN) { toast('Откройте новый вид из программы', true); return; }
  const data = await loadClients('');
  if (data && !cl.enabled.includes(cl.mode)) cl.mode = cl.enabled[0];
  drawHeader();
  showPage(cl.page);
  // Адрес может сразу открыть карточку клиента или наряд из истории
  const client = Number(PARAMS.get('client'));
  // В рамке (из наряда) — только карточка: закрыли её — закрылось окно
  embedWatch($('cardBack'));
  if (client) { await openCard(client); if (EMBED && $('cardBack').hidden) embedClosed(); }
  // Из наряда (16.12.2026): все наряды машины, сверху — назад к наряду
  const carParam = PARAMS.get('car');
  const fromOrder = Number(PARAMS.get('back_order')) || null;
  if (fromOrder) {
    $('backBtn').hidden = false;
    $('backBtn').textContent = `← Наряд №${fromOrder}`;
    $('backBtn').addEventListener('click', () => goOrder(fromOrder));
  }
  if (carParam) carOrders(carParam);
  const order = Number(PARAMS.get('details'));
  if (order) { if (cl.page !== 'history') showPage('history'); cl.hSelected = order; details(order); }
  const back = Number(PARAMS.get('refund'));
  // Из оплаченного наряда (04.12.2026) — только само окно
  if (EMBED && back) { await embedOpen(refundOrder(back)); return; }
  if (back) { if (cl.page !== 'history') showPage('history'); cl.hSelected = back; refundOrder(back); }
})();
window.addEventListener('resize', () => { clearTimeout(cl.resize); cl.resize = setTimeout(() => drawNav('Клиенты', cl.mode), 150); });
