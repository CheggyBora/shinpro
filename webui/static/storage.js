// Раздел «Хранение шин» в новом виде. Раскладка — как в старом экране:
// подвкладки «Приём на хранение» (форма, цена, «Оплатить» → чек и акт) и
// «Выдача с хранения» (поиск «что помню», список комплектов, выдача с актом,
// наклейка, «Истекает хранение», «Заказать со склада», «Едут со склада»,
// «Надо отвезти на склад»).
'use strict';

// Хранение — только в шиномонтаже: направление в шапке всегда «Шиномонтаж»
const sg = {mode: 'tire', enabled: ['tire'],
  page: PARAMS.get('tab') || localGet('sg.page') || 'accept',
  form: null, clientId: null, orderId: null,
  rows: [], selected: null, applied: '', expiring: false, counts: {transit: 0, to_warehouse: 0}, labelOn: false};

// --- Окна ------------------------------------------------------------------------
function box(title, body, size) {
  const m = document.querySelector('#modal .modal');
  m.classList.toggle('sg-mid', size === 'mid');
  m.classList.toggle('sg-wide', size === 'wide');
  openModal(title, body);
  // Фокус на поле — да; на кнопке — нет: обводка выглядит как «выделенная»
  if (document.activeElement && document.activeElement.tagName === 'BUTTON') document.activeElement.blur();
}
const ask = confirmModal;
// Поверх любого окна: закрыли — вернулись к нему
function info(title, text) {
  openModal(title, [h('p', {class: 'sg-note'}, text),
    h('div', {class: 'sg-mfoot'}, h('button', {type: 'button', class: 'btn', onclick: closeModal}, 'Понятно'))], null, true);
}
const kv = (rows) => h('dl', {class: 'kv sg-kv'}, rows.filter(Boolean).map(([k, v]) => [h('dt', {}, k), h('dd', {}, v)]));

// Пришли из наряда: сверху — кнопка назад, а приняли или выдали и закрыли окно — сами туда же
const fromOrder = Number(PARAMS.get('order') || PARAMS.get('release')) || null;
const backToOrder = () => { location.href = `/orders#token=${encodeURIComponent(TOKEN)}&order=${fromOrder}`; };
function drawBack() {
  $('backBtn').hidden = !fromOrder;
  if (fromOrder) $('backBtn').textContent = `← Наряд №${fromOrder}`;
}
$('backBtn').addEventListener('click', backToOrder);
const thenOrder = () => { if (fromOrder) onGone(backToOrder); };

// --- Шапка и подвкладки ----------------------------------------------------------
function drawHeader() {
  drawMode(sg.enabled, sg.mode, (d) => {
    sg.mode = d;
    // Хранение — дело шиномонтажа: в мойке раздела нет
    if (d !== 'tire') { location.href = `/orders#token=${encodeURIComponent(TOKEN)}`; return; }
    drawHeader();
  });
  drawNav('Хранение шин', 'tire');
}

function showPage(page) {
  if (page !== 'accept') page = 'release';
  sg.page = page;
  localSet('sg.page', page);
  for (const b of $('pages').querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.page === page));
  $('acceptPage').hidden = page !== 'accept';
  $('releasePage').hidden = page !== 'release';
  if (page === 'accept') $('fPlate').focus();
}
$('pages').addEventListener('click', (e) => { if (e.target.dataset.page) showPage(e.target.dataset.page); });

// --- Приём на хранение -------------------------------------------------------------
function options(select, list, value) {
  select.replaceChildren(...list.map((x) => {
    const [k, t] = Array.isArray(x) ? x : [x, x];
    return h('option', {value: k, selected: k === value}, t);
  }));
}

async function loadForm(orderId) {
  const f = await act(() => api('GET', '/api/storage/form' + (orderId ? `?order=${orderId}` : '')));
  if (!f) return null;
  sg.form = f;
  sg.vehicle = f.vehicle_types[0][0];
  options($('fVehicle'), f.vehicle_types, sg.vehicle);
  options($('fType'), f.storage_types, 'Шины');
  options($('fWheel'), f.wheel_types, 'Литые');
  clearForm();
  if (f.prefill) prefill(f.prefill);
  return f;
}

function clearForm() {
  for (const id of ['fPlate', 'fName', 'fPhone', 'fSize1', 'fBrand1', 'fSize2', 'fBrand2',
    'fDamage', 'fWear', 'fComments']) $(id).value = '';
  $('fQty1').value = '4';
  $('fQty2').value = '2';
  $('fStaggered').checked = false;
  $('fType').value = 'Шины';
  $('fVehicle').value = sg.vehicle;
  sg.clientId = null;
  sg.orderId = null;
  sg.into = null;
  sg.ownPrice = false;
  $('payBtn').textContent = 'Оплатить';
  sg.touched = new Set();
  sg.auto = new Set();
  sg.looked = '';
  $('fromOrder').hidden = true;
  $('known').hidden = true;
  $('fWarehouse').value = sg.form ? sg.form.warehouse_day : '';
  drawStaggered();
  drawWheel();
  drawPrice();
}

// --- Размер шин: обычный или разноширокие (02.12.2026) ---------------------------------
function drawStaggered() {
  const on = $('fStaggered').checked;
  for (const el of document.querySelectorAll('.sg-rear')) el.hidden = !on;
  $('fSize1Label').textContent = on ? 'Перёд' : 'Размер шин';
}
$('fStaggered').addEventListener('change', () => {
  const on = $('fStaggered').checked;
  // Разноширокие — обычно по 2 штуки на ось; штуки не трогали — ставим 2
  if (!sg.touched.has('fQty1')) $('fQty1').value = on ? '2' : '4';
  drawStaggered();
  drawPrice();
  if (on) $('fSize2').focus();
});

// Диаметр из того, что вписали: «225/45 R17», «2254517», «R17» → 17
function diameterOf(text) {
  const m = String(text || '').replace(/\s/g, '').match(/(\d{2})[CcСс]?$/);
  return m ? Number(m[1]) : null;
}
function sizesBody() {
  const rows = [{size: $('fSize1').value, qty: $('fQty1').value, brand: $('fBrand1').value}];
  if ($('fStaggered').checked) {
    rows.push({size: $('fSize2').value, qty: $('fQty2').value, brand: $('fBrand2').value || $('fBrand1').value});
  }
  return rows;
}
function setSizes(list) {
  const rows = (list || []).filter((r) => r && r.size);
  if (!rows.length) return;
  $('fStaggered').checked = rows.length > 1;
  $('fSize1').value = rows[0].size;
  $('fQty1').value = String(rows[0].qty || (rows.length > 1 ? 2 : 4));
  $('fBrand1').value = rows[0].brand || '';
  if (rows[1]) {
    $('fSize2').value = rows[1].size;
    $('fQty2').value = String(rows[1].qty || 2);
    $('fBrand2').value = rows[1].brand && rows[1].brand !== rows[0].brand ? rows[1].brand : '';
  }
  drawStaggered();
  drawPrice();
}

// --- Вписали номер — подставить, что о машине известно (02.12.2026) -----------------
// Подставляем только в поля, которые человек сам не трогал; сменил номер —
// подставленное для прошлой машины меняется на новое
const AUTO = {name: 'fName', phone: 'fPhone', vehicle: 'fVehicle',
  storage_type: 'fType', wheel_type: 'fWheel'};
const SIZE_FIELDS = ['fStaggered', 'fSize1', 'fQty1', 'fBrand1', 'fSize2', 'fQty2', 'fBrand2'];
for (const id of ['fName', 'fPhone', 'fVehicle', 'fType', 'fWheel', ...SIZE_FIELDS]) {
  $(id).addEventListener('input', () => sg.touched.add(id));
  $(id).addEventListener('change', () => sg.touched.add(id));
}
function forget() {
  for (const id of sg.auto) {
    if (sg.touched.has(id)) continue;
    const el = $(id);
    if (el.type === 'checkbox') el.checked = false;
    else if (el.tagName === 'SELECT') el.value = id === 'fType' ? 'Шины' : (id === 'fVehicle' ? sg.vehicle : 'Литые');
    else el.value = id === 'fQty1' ? '4' : (id === 'fQty2' ? '2' : '');
  }
  if (sg.auto.has('fName') && !sg.touched.has('fName')) sg.clientId = null;
  sg.auto = new Set();
  $('known').hidden = true;
  drawStaggered();
  drawWheel();
  drawPrice();
}
async function lookupPlate(force) {
  const plate = $('fPlate').value.trim();
  if (!force && plate.replace(/\s/g, '').length < 6) return;
  if (!plate || plate === sg.looked) return;
  sg.looked = plate;
  let d;
  try { d = await api('GET', '/api/storage/lookup?plate=' + encodeURIComponent(plate)); } catch (e) { return; }
  if ($('fPlate').value.trim() !== plate) return;  // пока искали, номер поменяли
  forget();
  if (!d || !d.found) return;
  const put = (id, value) => {
    if (!value || sg.touched.has(id)) return;
    $(id).value = value;
    sg.auto.add(id);
  };
  for (const [key, id] of Object.entries(AUTO)) put(id, d[key]);
  if (d.client_id && !sg.touched.has('fName')) sg.clientId = d.client_id;
  const sizesFree = !SIZE_FIELDS.some((id) => sg.touched.has(id));
  if (sizesFree && d.sizes && d.sizes.length) {
    setSizes(d.sizes);
    for (const id of SIZE_FIELDS) sg.auto.add(id);
  } else if (sizesFree && d.diameter) {
    put('fSize1', d.diameter);
  }
  drawWheel();
  drawPrice();
  drawKnown(d);
}
function drawKnown(d) {
  const lines = [];
  const who = [d.name, d.phone].filter(Boolean).join(' · ');
  if (d.found) {
    lines.push(h('span', {}, h('b', {}, 'Машина знакомая'), ' — подставили, что помним' +
      (d.car_title ? ` · ${d.car_title}` : '') + (who ? ` · ${who}` : '')));
  }
  const now = (d.history || []).filter((r) => r.stored);
  for (const r of now) lines.push(h('span', {class: 'sg-now'}, `Сейчас уже лежит комплект №${r.id}: ${r.size} · принят ${r.when}`));
  const past = (d.history || []).slice(0, 4);
  if (past.length) {
    lines.push(h('span', {class: 'sg-past'}, 'Сдавали: ' + past.map((r) =>
      `${r.when} — ${r.size}${r.brand ? ' ' + r.brand : ''}${r.stored ? '' : ' (выдан)'}`).join('; ')));
  }
  $('known').replaceChildren(...lines);
  $('known').hidden = !lines.length;
}
let plateTimer = null;
$('fPlate').addEventListener('input', () => { clearTimeout(plateTimer); plateTimer = setTimeout(() => lookupPlate(false), 450); });
$('fPlate').addEventListener('change', () => { clearTimeout(plateTimer); lookupPlate(true); });

// Из наряда: номер, клиент, телефон, транспорт, диаметр (как старый экран)
function prefill(p) {
  $('fPlate').value = p.plate || '';
  $('fName').value = p.name || '';
  $('fPhone').value = p.phone || '';
  $('fVehicle').value = p.vehicle || sg.vehicle;
  if (p.storage_type) $('fType').value = p.storage_type;
  if (p.wheel_type) $('fWheel').value = p.wheel_type;
  if (p.sizes && p.sizes.length) setSizes(p.sizes);
  else if (p.diameter) $('fSize1').value = p.diameter;
  sg.clientId = p.client_id || null;
  sg.looked = p.plate || '';
  drawKnown({history: p.history || []});
  drawWheel();
  sg.orderId = p.order_id || null;
  // Наряд ещё не пробит — хранение строкой в него, платят вместе (04.12.2026)
  sg.into = p.open ? p.order_id : null;
  if (sg.into) $('payBtn').textContent = `Принять и добавить в наряд №${sg.into}`;
  $('fromOrder').textContent = `Из наряда №${p.order_id} — данные клиента подставлены` + (sg.into ? '. Оплата — вместе с нарядом' : '');
  $('fromOrder').hidden = !p.order_id;
  drawPrice();
}

function drawWheel() {
  const on = $('fType').value === 'Шины с дисками';
  for (const el of document.querySelectorAll('.sg-wheel')) el.classList.toggle('sg-off', !on);
  $('fWheel').disabled = !on;
}
function drawPrice() {
  // Цена — по диаметру; разноширокие с разными диаметрами — по большему
  const ds = [$('fSize1').value, $('fStaggered').checked ? $('fSize2').value : ''].map(diameterOf).filter(Boolean);
  const price = sg.form && ds.length ? sg.form.prices['R' + Math.max(...ds)] : null;
  // Вписали свою сумму (19.12.2026) — её не трогаем, рядом — сколько по прайсу
  if (!sg.ownPrice) $('fPrice').value = price || '';
  $('listPrice').textContent = price ? `по прайсу ${money(price)}` : '';
  $('listPrice').hidden = !sg.ownPrice || !price;
}
$('fPrice').addEventListener('input', () => {
  sg.ownPrice = $('fPrice').value.trim() !== '';
  if (sg.ownPrice) drawPrice();
});
$('fPrice').addEventListener('change', drawPrice);
$('fType').addEventListener('change', drawWheel);
for (const id of ['fSize1', 'fSize2']) $(id).addEventListener('input', drawPrice);

function formBody() {
  return {plate: $('fPlate').value, name: $('fName').value, phone: $('fPhone').value,
    vehicle: $('fVehicle').value, storage_type: $('fType').value, wheel_type: $('fWheel').value,
    sizes: sizesBody(), damage: $('fDamage').value, wear: $('fWear').value,
    price: sg.ownPrice ? $('fPrice').value : null,
    comments: $('fComments').value, warehouse_day: $('fWarehouse').value, client_id: sg.clientId};
}

$('acceptForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!$('fPlate').value.trim()) { toast('Введите номер автомобиля', true); $('fPlate').focus(); return; }
  if (!$('fSize1').value.trim()) { toast('Впишите размер шин, например 225/45 R17', true); $('fSize1').focus(); return; }
  const check = await act(() => api('POST', '/api/storage/check', formBody()));
  if (!check) return;
  if (!sg.into) { payWindow(check); return; }
  $('payBtn').disabled = true;
  const res = await act(() => api('POST', '/api/storage/accept', Object.assign(formBody(), {order_id: sg.into})));
  $('payBtn').disabled = false;
  if (!res) return;
  clearForm();
  loadSets();
  docsWindow(res.id, res);
});

// Оплата: сумма, наличные или безнал — как окно старого экрана
function payWindow(check) {
  let method = 'cash';
  const list = h('div', {class: 'sg-methods'});
  const draw = () => list.replaceChildren(...check.methods.map(([k, t]) => h('button', {type: 'button',
    class: 'opt' + (k === method ? ' on' : ''), 'aria-pressed': String(k === method),
    onclick: () => { method = k; draw(); }}, h('span', {class: 'sg-radio'}), t)));
  draw();
  const pay = h('button', {type: 'button', class: 'btn accent lg', onclick: async () => {
    pay.disabled = true;
    const res = await act(() => api('POST', '/api/storage/accept', Object.assign(formBody(), {method})));
    pay.disabled = false;
    if (!res) return;
    clearForm();
    loadSets();
    docsWindow(res.id, res);
  }}, 'Оплатить');
  box('Оплата хранения', [
    h('p', {class: 'sg-sum'}, h('span', {}, 'Сумма к оплате'), h('b', {}, check.price_text)),
    h('p', {class: 'sg-note'}, `${check.plate} · ${$('fType').value} · ${check.size}`),
    list,
    h('div', {class: 'acts2 sg-acts'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'), pay)]);
}

// «Изменить сумму» (19.12.2026): что вписали, то и в акте, и в наряде. Пробит — сумма как в чеке
// Отдаёт [сумма для списка, кнопка или пусто]
function priceLine(d, tail) {
  const text = h('span', {}, d.price_text + (tail || ''));
  if (!d.price_edit) return [text, null];
  return [text, h('button', {type: 'button', class: 'btn lg wide', onclick: () => {
    const input = h('input', {class: 'field', inputmode: 'decimal', value: String(Math.round(d.price)), 'aria-label': 'Сумма хранения, ₽'});
    openModal(`Сумма хранения · комплект №${d.id}`, h('form', {class: 'sg-form', autocomplete: 'off', onsubmit: async (e) => {
      e.preventDefault();
      const res = await act(() => api('POST', `/api/storage/${d.id}/price`, {price: input.value}));
      if (!res) return;
      // Окно комплекта под этим — то же, меняем только сумму
      d.price = res.price;
      text.textContent = res.price_text + (tail || '');
      dismissModal();
      toast(res.message);
      loadSets();
    }},
    h('label', {}, 'Сумма, ₽'), input,
    h('p', {class: 'sg-note full'}, d.order_id ? `Изменится и в наряде №${d.order_id}, и в акте.` : 'Эта сумма будет в акте.'),
    h('div', {class: 'acts2 full sg-acts'},
      h('button', {type: 'button', class: 'btn lg', onclick: dismissModal}, 'Отмена'),
      h('button', {type: 'submit', class: 'btn accent lg'}, 'Сохранить'))), null, true);
    input.select();
  }}, 'Изменить сумму')];
}

// «Документы готовы»: чек и акт приёма, наклейка — если печать наклеек включена
async function docsWindow(id, done) {
  const d = await act(() => api('GET', `/api/storage/${id}`));
  if (!d) return;
  const printBtn = h('button', {type: 'button', class: 'btn accent lg wide', onclick: async () => {
    printBtn.disabled = true;
    const res = await act(() => api('POST', `/api/storage/${id}/documents`, {}));
    printBtn.disabled = false;
    if (res) { closeModal(); toast(res.message); }
  }}, 'Печать документов');
  const [sum, sumBtn] = priceLine(d, d.unpaid ? ' · в наряде, ещё не пробит' : '');
  box(`Комплект №${d.id} принят`, [
    done ? h('p', {class: 'banner ok'}, `${done.message}. ` + (done.in_order ? `Цена — в наряде №${done.order_id}, оплата вместе с ним.` : 'Оплата прошла.')) : null,
    kv([['Комплект', d.title], ['Автомобиль', d.plate + (d.who ? ' · ' + d.who : '')],
      ['Оплата', d.method_title ? `${d.method_title} · ${d.price_text}`
        : sum],
      d.order_id ? ['Наряд', `№${d.order_id}`] : null,
      done && done.warehouse ? ['Отвезти на склад', `к ${done.warehouse} — в «Надо отвезти на склад»`] : null]),
    h('p', {class: 'sg-note'}, d.unpaid ? 'На печать: акт приёма (2 экз.). Чек — после оплаты наряда.' : 'На печать: чек оплаты (1 экз.) и акт приёма (2 экз.).'),
    h('div', {class: 'sg-stack'}, printBtn, sumBtn,
      d.label_enabled ? h('button', {type: 'button', class: 'btn lg wide', onclick: () => printLabel(id)}, 'Печать наклейки') : null,
      h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, fromOrder ? 'Вернуться в наряд' : 'Закрыть'))], 'mid');
  if (done) thenOrder();
}

async function printLabel(id) {
  const res = await act(() => api('POST', `/api/storage/${id}/label`, {}));
  if (!res) return;
  if (res.off) { info('Печать наклеек выключена', res.off); return; }
  toast(res.message, !res.printed && !res.path);
}

// --- Выдача с хранения ---------------------------------------------------------------
async function loadSets(query, expiring) {
  if (query !== undefined) sg.applied = query;
  if (expiring !== undefined) sg.expiring = expiring;
  const path = sg.expiring ? '/api/storage?expiring=1' : '/api/storage?q=' + encodeURIComponent(sg.applied);
  const data = await act(() => api('GET', path));
  if (!data) return null;
  sg.rows = data.sets;
  sg.counts = data.counts;
  sg.labelOn = data.label_enabled;
  $('photoBtn').hidden = !data.photo_on;
  if (data.enabled && data.enabled.length) sg.enabled = data.enabled;
  if (!sg.rows.some((r) => r.id === sg.selected)) sg.selected = null;
  $('status').textContent = data.status;
  $('status').className = 'sg-status ' + (data.found ? 'muted' : 'tone-late');
  $('allBtn').hidden = !(data.expiring || data.query);
  drawSets();
  drawCounts();
  return data;
}

function drawSets() {
  $('rows').replaceChildren(...sg.rows.map((r) => h('tr', {class: r.tone || null, 'aria-selected': String(r.id === sg.selected),
    title: r.who || null, onclick: () => { sg.selected = r.id; drawSets(); },
    // Двойное нажатие (16.12.2026): лежит — выдать, выдан — документы. Раньше
    // всегда открывались «Документы» с актом приёма — пытались выдать, а там приём
    ondblclick: () => { sg.selected = r.id; drawSets(); if (r.stored) releaseSet(r); else reprintWindow(r.id); }},
  h('td', {class: 'num'}, String(r.id)), h('td', {}, h('b', {}, r.plate)), h('td', {}, r.type), h('td', {}, r.diameter),
  h('td', {class: 'sg-brand'}, r.brand), h('td', {class: 'num'}, r.price), h('td', {}, r.accepted),
  h('td', {class: 'sg-until'}, r.until), h('td', {class: 'sg-state'}, r.status), h('td', {}, r.released))));
  $('empty').hidden = sg.rows.length > 0;
  $('empty').textContent = $('status').textContent;
}

function drawCounts() {
  $('transitBtn').textContent = 'Едут со склада' + (sg.counts.transit ? ` (${sg.counts.transit})` : '');
  $('sendBtn').textContent = 'Надо отвезти на склад' + (sg.counts.to_warehouse ? ` (${sg.counts.to_warehouse})` : '');
}

$('searchForm').addEventListener('submit', (e) => { e.preventDefault(); loadSets($('query').value.trim(), false); });
$('allBtn').addEventListener('click', () => { $('query').value = ''; loadSets('', false); });
$('expiringBtn').addEventListener('click', async () => {
  $('query').value = '';
  const data = await loadSets('', true);
  if (data && !data.found) info('Хранение', data.status);
});

function selectedSet(need) {
  const row = sg.rows.find((r) => r.id === sg.selected);
  if (!row) { toast(need || 'Выберите комплект в списке', true); return null; }
  return row;
}

// «Фото при сдаче»: снимки колёс из кабинета мастера (решение владельца 29.11.2026)
$('photoBtn').addEventListener('click', async () => {
  const row = selectedSet();
  if (!row) return;
  const data = await act(() => api('GET', `/api/storage/${row.id}/photos`));
  if (!data) return;
  const big = (r) => box(`${data.plate} · ${r.wheel}`, [
    h('img', {class: 'sg-shot-big', src: r.src, alt: r.wheel}),
    h('p', {class: 'sg-note'}, [r.mark, r.comment, `снял ${r.who}, ${r.when}`].filter(Boolean).join(' · ')),
    h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, 'Назад')], 'wide');
  const photosWindow = () => box(`Фото при сдаче · №${data.id} · ${data.plate}`, [
    h('p', {class: 'sg-note'}, data.state),
    data.rows.length ? h('div', {class: 'sg-shots'}, data.rows.map((r) =>
      h('button', {type: 'button', class: 'sg-shot', title: 'Крупнее', onclick: () => r.src && big(r)},
        r.src ? h('img', {src: r.src, alt: r.wheel}) : h('span', {class: 'sg-noimg'}, 'нет файла'),
        h('b', {}, r.wheel),
        h('span', {class: 'sg-mark' + (!r.mark ? ' none' : (r.mark !== 'Без повреждений' ? ' warn' : ''))}, r.mark || 'без отметки'),
        r.comment ? h('span', {class: 'sg-cm'}, r.comment) : null,
        h('span', {class: 'muted'}, `${r.who} · ${r.when}`)))) : null,
    h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, 'Закрыть')], 'wide');
  photosWindow();
});

// «Документы» (02.12.2026): распечатать ещё раз акт приёма, чек, акт выдачи
async function reprintWindow(id) {
  const d = await act(() => api('GET', `/api/storage/${id}`));
  if (!d) return;
  const go = (what) => async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    const res = await act(() => api('POST', `/api/storage/${id}/reprint`, {what}));
    btn.disabled = false;
    if (res) toast(res.message);
  };
  const [sum, sumBtn] = priceLine(d);
  box(`Документы · комплект №${d.id}`, [
    kv([['Комплект', d.title], ['Автомобиль', d.plate + (d.who ? ' · ' + d.who : '')],
      ['Стоимость', sum],
      ['Принят', d.accepted], d.released ? ['Выдан', d.released] : null]),
    h('div', {class: 'sg-stack'},
      h('button', {type: 'button', class: 'btn accent lg wide', onclick: go('accept')}, 'Акт приёма (2 экз.)'),
      d.released ? h('button', {type: 'button', class: 'btn accent lg wide', onclick: go('release')}, 'Акт выдачи (2 экз.)') : null,
      d.order_id ? h('button', {type: 'button', class: 'btn lg wide', onclick: go('receipt')}, 'Чек оплаты хранения') : null,
      sumBtn,
      d.label_enabled ? h('button', {type: 'button', class: 'btn lg wide', onclick: () => printLabel(id)}, 'Наклейка') : null,
      h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, 'Закрыть'))], 'mid');
}
$('docsBtn').addEventListener('click', () => {
  const row = selectedSet('Выберите комплект в списке');
  if (row) reprintWindow(row.id);
});

$('labelBtn').addEventListener('click', () => {
  const row = selectedSet();
  if (row) printLabel(row.id);
});

$('releaseBtn').addEventListener('click', () => {
  const row = selectedSet('Выберите комплект для выдачи');
  if (row) releaseSet(row);
});
async function releaseSet(row) {
  if (!row.stored) { info('Комплект выдан', 'Этот комплект уже был выдан.'); return; }
  if (!await ask('Выдать комплект', `Выдать комплект №${row.id} — ${row.plate}, ${row.title}?`, 'Выдать')) return;
  const res = await act(() => api('POST', `/api/storage/${row.id}/release`, {}));
  if (!res) return;
  loadSets();
  releasedWindow(row.id, res);
}

// «Акт выдачи создан» → «Печать документов», как старый экран
function releasedWindow(id, res) {
  const printBtn = h('button', {type: 'button', class: 'btn accent lg wide', onclick: async () => {
    printBtn.disabled = true;
    const done = await act(() => api('POST', `/api/storage/${id}/release-act`, {}));
    printBtn.disabled = false;
    if (done) { closeModal(); toast(done.message); }
  }}, 'Печать документов');
  box(`Комплект №${id} выдан`, [
    h('p', {class: 'banner ' + (res.act === false ? 'warn' : 'ok')}, res.act === false ? res.message : `Акт выдачи №${id} создан`),
    h('p', {class: 'sg-note'}, 'На печать: акт выдачи (2 экз.).'),
    h('div', {class: 'sg-stack'}, printBtn, h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, fromOrder ? 'Вернуться в наряд' : 'Закрыть'))], 'mid');
  thenOrder();
}

// «Заказать со склада»: к дню и часу, зачем; складу — Telegram
async function callWindow(id) {
  const d = await act(() => api('GET', `/api/storage/${id}`));
  if (!d) return;
  if (!d.stored) { info('Склад', 'Этот комплект уже выдан.'); return; }
  const day = h('input', {class: 'field', type: 'date', value: d.call_day, 'aria-label': 'День'});
  const time = h('input', {class: 'field sg-time', type: 'time', value: d.call_time, 'aria-label': 'Время'});
  const why = h('input', {class: 'field', value: d.call_why, maxlength: 200, 'aria-label': 'Зачем'});
  box('Заказать со склада', h('form', {class: 'sg-form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => api('POST', `/api/storage/${id}/call`, {day: day.value, time: time.value, why: why.value}));
    if (!res) return;
    closeModal();
    toast(res.message);
    loadSets();
  }},
  h('p', {class: 'sg-lead full'}, h('b', {}, `№${d.id} · ${d.title}`), h('span', {}, d.plate + (d.who ? ' · ' + d.who : ''))),
  h('label', {}, 'Нужен в цеху'), h('div', {class: 'sg-when'}, day, time),
  h('label', {}, 'Зачем'), why,
  h('div', {class: 'acts2 full sg-acts'},
    h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'),
    h('button', {type: 'submit', class: 'btn accent lg'}, 'Заказать'))), 'mid');
}
$('callBtn').addEventListener('click', () => {
  const row = selectedSet();
  if (!row) return;
  if (!row.stored) { info('Склад', 'Этот комплект уже выдан.'); return; }
  callWindow(row.id);
});

// «Продлить хранение» (владелец 29.11.2026): на месяцы или до даты, с оплатой или без
async function extendWindow(id) {
  const d = await act(() => api('GET', `/api/storage/${id}/extend`));
  if (!d) return;
  let months = 0;
  let paid = true;
  let method = 'cash';
  const until = h('input', {class: 'field', type: 'date', 'aria-label': 'До какого числа'});
  const amount = h('input', {class: 'field', inputmode: 'decimal', value: String(Math.round(d.price)), 'aria-label': 'Сумма'});
  const seg = (items, value, onPick) => {
    const box = h('div', {class: 'seg'});
    const draw = (v) => box.replaceChildren(...items.map(([key, title]) => h('button', {type: 'button',
      'aria-pressed': String(key === v), onclick: () => { draw(key); onPick(key); }}, title)));
    draw(value);
    return box;
  };
  const term = seg([[1, '1 мес.'], [3, '3 мес.'], [6, '6 мес.'], [0, 'до даты']], months, (k) => {
    months = k; until.hidden = k !== 0; if (k === 0) until.focus();
  });
  term.querySelectorAll('button')[2].click();
  const payBox = h('div', {class: 'form full'},
    h('label', {}, 'Сумма, ₽'), amount,
    h('span', {class: 'hint'}, `Цена хранения размера — ${Math.round(d.price).toLocaleString('ru-RU')} ₽ за ${d.price_months} мес.`),
    h('label', {}, 'Чем'), seg([['cash', 'Наличные'], ['card', 'Безнал']], method, (k) => { method = k; }));
  const payToggle = seg([[true, 'С оплатой'], [false, 'Без оплаты']], paid, (k) => { paid = k; payBox.hidden = !k; });
  const go = h('button', {type: 'submit', class: 'btn accent lg'}, 'Продлить');
  box('Продлить хранение', h('form', {class: 'sg-form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    go.disabled = true;
    const res = await act(() => api('POST', `/api/storage/${id}/extend`, {months: months || null,
      until: months ? null : until.value, paid, amount: amount.value, method}));
    go.disabled = false;
    if (!res) return;
    closeModal();
    toast(res.message);
    loadSets();
  }},
  h('p', {class: 'sg-lead full'}, h('b', {}, `№${d.id} · ${d.plate}`), h('span', {}, `сейчас до ${d.until}` + (d.who ? ' · ' + d.who : ''))),
  h('label', {}, 'Продлить на'), h('div', {class: 'row'}, term, until),
  h('label', {}, 'Оплата'), payToggle,
  payBox,
  h('div', {class: 'acts2 full sg-acts'},
    h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'), go)), 'mid');
  until.hidden = true;
}
$('extendBtn').addEventListener('click', () => {
  const row = selectedSet();
  if (!row) return;
  if (!row.stored) { info('Хранение', 'Этот комплект уже выдан.'); return; }
  extendWindow(row.id);
});

// «Едут со склада» → «Приехало»; «Надо отвезти на склад» → «Отвезли»
async function transitWindow(mode) {
  const d = await act(() => api('GET', '/api/storage/transit?mode=' + mode));
  if (!d) return;
  const sending = mode === 'to_warehouse';
  const chosen = new Set();
  const body = h('tbody');
  const draw = () => body.replaceChildren(...(d.rows.length ? d.rows.map((r) => h('tr', {class: r.late ? 'late' : null,
    'aria-selected': String(chosen.has(r.id)),
    onclick: () => { if (chosen.has(r.id)) chosen.delete(r.id); else chosen.add(r.id); draw(); }},
  h('td', {class: 'num'}, String(r.id)), h('td', {class: 'sg-when-cell'}, r.when), h('td', {}, h('b', {}, r.plate)),
  h('td', {class: 'wrap'}, r.title), h('td', {class: 'wrap'}, r.who)))
    : [h('tr', {class: 'none'}, h('td', {colspan: 5}, sending ? 'Отвозить нечего' : 'Ничего не едет'))]));
  draw();
  const done = h('button', {type: 'button', class: 'btn accent lg', disabled: !d.rows.length, onclick: async () => {
    if (!chosen.size) { toast('Выберите комплект в списке', true); return; }
    done.disabled = true;
    const res = await act(() => api('POST', '/api/storage/transit', {mode, ids: [...chosen]}));
    done.disabled = false;
    if (!res) return;
    toast(res.message);
    loadSets();
    transitWindow(mode);
  }}, sending ? 'Отвезли' : 'Приехало');
  box(sending ? 'Надо отвезти на склад' : 'Едут со склада', [
    h('p', {class: 'sg-note'}, sending
      ? 'Приняли на хранение — отвезти на склад. Отвезли — отметьте комплекты и нажмите «Отвезли».'
      : 'Заказаны со склада и ещё не приехали. Привезли — отметьте и нажмите «Приехало»: клиенту придёт, что колёса на месте.'),
    h('div', {class: 'sg-mtable'}, h('table', {class: 'table sg-table'},
      h('thead', {}, h('tr', {}, h('th', {class: 'num'}, '№'), h('th', {}, sending ? 'Отвезти до' : 'К дате'),
        h('th', {}, 'Номер авто'), h('th', {}, 'Комплект'), h('th', {}, 'Клиент'))), body)),
    h('p', {class: 'sg-foot'}, 'Щелчок по строке — отметить; можно несколько. Красным — дата уже прошла.'),
    h('div', {class: 'sg-mfoot'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Закрыть'), done)], 'wide');
}
$('transitBtn').addEventListener('click', () => transitWindow('transit'));
$('sendBtn').addEventListener('click', () => transitWindow('to_warehouse'));

// --- Запуск ----------------------------------------------------------------------
(async function start() {
  setupModal();
  if (!TOKEN) { toast('Откройте новый вид из программы', true); return; }
  const order = Number(PARAMS.get('order'));          // из наряда: принять на хранение
  const releaseOrder = Number(PARAMS.get('release')); // из наряда: выдать комплект машины
  if (order) sg.page = 'accept';
  if (releaseOrder || PARAMS.get('plate') || PARAMS.get('call') || PARAMS.get('open') || PARAMS.get('extend')) sg.page = 'release';
  await loadForm(order || null);
  let plate = PARAMS.get('plate') || '';
  if (releaseOrder) {
    const p = await act(() => api('GET', `/api/storage/order/${releaseOrder}`));
    if (p) plate = p.plate;
  }
  $('query').value = plate;
  const data = await loadSets(plate, false);
  drawHeader();
  drawBack();
  showPage(sg.page);
  // Из наряда «выдать»: первый комплект машины, что ещё лежит, — выбран
  if (releaseOrder && data) {
    const first = sg.rows.find((r) => r.stored);
    if (first) { sg.selected = first.id; drawSets(); }
  }
  // Адрес может сразу открыть окно: заказ со склада, «едут», «отвезти», документы
  const callId = Number(PARAMS.get('call'));
  if (callId) embedOpen(callWindow(callId));
  const open = PARAMS.get('open');
  if (open === 'transit' || open === 'to_warehouse') transitWindow(open);
  if (open === 'expiring') $('expiringBtn').click();
  const extendId = Number(PARAMS.get('extend'));
  if (extendId) extendWindow(extendId);
  const docs = Number(PARAMS.get('docs'));
  if (docs) docsWindow(docs);
  const released = Number(PARAMS.get('released'));
  if (released) releasedWindow(released, {act: true});
  if (PARAMS.get('pay') && $('fPlate').value) $('acceptForm').requestSubmit();
})();
window.addEventListener('resize', () => { clearTimeout(sg.resize); sg.resize = setTimeout(() => drawNav('Хранение шин', 'tire'), 150); });
