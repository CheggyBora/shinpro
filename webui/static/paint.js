// Раздел «Покраска» в новом виде. Раскладка — как в старом экране
// (ui/paint_tab.py): сверху машина, слева выбор (размер, сколько колёс,
// дополнения, «Изменить цены»), справа счёт (строки, итог, «Готово к»,
// «Скопировать счёт», «Оформить покраску», «Через партнёра…»). Любое
// нажатие сразу пересчитывает итог — кнопки «посчитать» нет.
'use strict';

// Покраска — только в шиномонтаже: направление в шапке всегда «Шиномонтаж»
const pt = {form: null, diameter: null, wheels: 4, picked: new Set(), prices: {}, quote: null, seq: 0,
  owner: {name: '', phone: ''}, resize: null};

// --- Окна: обычное и пошире; back — куда вернуться ---------------------
function win(title, body, size, back) {
  const box = $('modal').querySelector('.modal');
  box.classList.toggle('pt-mid', size === 'mid');
  box.classList.toggle('pt-wide', size === 'wide');
  box.classList.toggle('pt-full', size === 'full');
  openModal(title, body, back);
  // Фокус на поле — да; на кнопке — нет: обводка выглядит как «выделенная»
  if (document.activeElement && document.activeElement.tagName === 'BUTTON') document.activeElement.blur();
}

function picks(cls, items, value, onPick, label) {
  const box = h('div', {class: cls, role: 'radiogroup', 'aria-label': label || null});
  const draw = (current) => box.replaceChildren(...items.map(([key, title]) => h('button', {type: 'button', role: 'radio',
    class: 'btn pt-pick' + (key === current ? ' on' : ''), 'aria-checked': String(key === current),
    onclick: () => { draw(key); onPick(key); }}, title)));
  draw(value);
  box.set = draw;
  return box;
}

// --- Калькулятор ---------------------------------------------------------------
async function loadForm() {
  const f = await act(() => api('GET', '/api/paint'));
  if (!f) return false;
  pt.form = f;
  if (pt.diameter === null || !f.sizes.includes(pt.diameter)) pt.diameter = f.diameter;
  if (!$('ready').value) $('ready').value = f.ready;
  // Дополнение скрыли в ценах — снимаем и отметку
  const ids = new Set(f.options.map((o) => o.id));
  for (const id of [...pt.picked]) if (!ids.has(id)) pt.picked.delete(id);
  drawChoice();
  return true;
}

function drawChoice() {
  const f = pt.form;
  $('sizes').replaceChildren(picks('pt-grid', f.sizes.map((d) => [d, 'R' + d]), pt.diameter,
    (d) => { pt.diameter = d; recalc(); }, 'Размер диска'));
  $('wheels').replaceChildren(picks('pt-grid', f.wheels, pt.wheels,
    (n) => { pt.wheels = n; recalc(); }, 'Сколько колёс'));
  if (!f.options.length) {
    $('options').replaceChildren(h('p', {class: 'muted pt-none'}, 'Дополнений нет — все скрыты в «Изменить цены».'));
    return;
  }
  $('options').replaceChildren(...f.options.map((o) => {
    const set = (on) => {
      if (on) pt.picked.add(o.id); else pt.picked.delete(o.id);
      row.classList.toggle('on', on);
      recalc();
    };
    const mark = h('input', {type: 'checkbox', checked: pt.picked.has(o.id), 'aria-label': o.name,
      onchange: (e) => {
        set(e.target.checked);
        if (own && e.target.checked) own.focus();
      }});
    // Своя цена (04.12.2026): вписали сумму — дополнение отметилось само
    const own = o.free ? h('input', {type: 'text', class: 'field pt-own', inputmode: 'decimal', maxlength: 9, placeholder: 'цена, ₽',
      value: pt.prices[o.id] || '', autocomplete: 'off', 'aria-label': `Цена «${o.name}»`,
      oninput: (e) => {
        pt.prices[o.id] = e.target.value = e.target.value.replace(/[^0-9., ]/g, '');
        mark.checked = !!e.target.value.trim();
        set(mark.checked);
      }}) : null;
    const row = h('label', {class: 'pt-opt' + (pt.picked.has(o.id) ? ' on' : '')}, mark,
      h('span', {class: 'pt-opt-text'}, h('b', {}, o.name), o.note ? h('small', {}, o.note) : null),
      own || h('span', {class: 'pt-opt-price'}, o.price, h('small', {}, o.how)));
    return row;
  }));
}

async function recalc() {
  const seq = ++pt.seq;
  const own = [...pt.picked].filter((id) => pt.prices[id]).map((id) => `${id}:${pt.prices[id]}`).join(';');
  const q = await act(() => api('GET', `/api/paint/quote?d=${pt.diameter}&w=${pt.wheels}&o=${[...pt.picked].join(',')}&p=${encodeURIComponent(own)}`));
  if (!q || seq !== pt.seq) return;
  pt.quote = q;
  $('lines').replaceChildren(...q.lines.map((l) => h('div', {class: 'pt-line'}, h('span', {}, l.title), h('b', {}, l.total))));
  $('total').textContent = q.total;
}

// --- Машина: номер с подсказкой — как в нарядах ---------------------------------
function platePicker(onPick) {
  const input = h('input', {class: 'field pt-plate', id: 'plate', maxlength: 15, placeholder: 'номер', autocomplete: 'off'});
  const list = h('div', {class: 'pt-sugg', role: 'listbox', hidden: true});
  let timer = null, items = [], last = '';
  const pick = (value) => { list.hidden = true; input.value = value; last = value; onPick(value); };
  input.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const q = input.value.trim();
      if (!q) { list.hidden = true; return; }
      const res = await act(() => api('GET', `/api/paint/plates?q=${encodeURIComponent(q)}`));
      items = res ? res.plates : [];
      list.replaceChildren(...items.map((p) => h('button', {type: 'button', class: 'pt-sugg-it', role: 'option',
        onmousedown: (e) => e.preventDefault(), onclick: () => pick(p),
        onkeydown: (e) => { if (e.key === 'Escape') { e.stopPropagation(); list.hidden = true; input.focus(); } }}, p)));
      list.hidden = !items.length || document.activeElement !== input;
    }, 150);
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); pick(!list.hidden && items.length ? items[0] : input.value); }
    else if (e.key === 'ArrowDown' && !list.hidden && list.firstChild) { e.preventDefault(); list.firstChild.focus(); }
    else if (e.key === 'Escape' && !list.hidden) { e.stopPropagation(); list.hidden = true; }
  });
  input.addEventListener('blur', () => setTimeout(() => {
    if (list.contains(document.activeElement)) return;
    list.hidden = true;
    if (input.value !== last) { last = input.value; onPick(input.value); }
  }, 150));
  return {input, box: h('div', {class: 'pt-platebox'}, input, list)};
}

async function pickCar(value) {
  const res = await act(() => api('GET', `/api/paint/car?plate=${encodeURIComponent(value)}`));
  if (!res) return;
  pt.plate.input.value = res.plate;
  $('owner').textContent = res.owner;
  $('owner').title = res.owner;
  pt.owner = {name: res.name, phone: res.phone};
  // Размер дисков машины известен — ставим его
  if (res.diameter && res.diameter !== pt.diameter) {
    pt.diameter = res.diameter;
    drawChoice();
    await recalc();
  }
}

// --- Счёт в буфер — отправить клиенту в переписку ------------------------------------
async function copyBill() {
  if (!pt.quote) return;
  if (pt.quote.need) { toast(pt.quote.need, true); return; }
  const text = pt.quote.text;
  let done = false;
  try { await navigator.clipboard.writeText(text); done = true; } catch (e) { /* ниже — запасной путь */ }
  if (!done) {
    const area = h('textarea', {class: 'sr', readonly: true});
    area.value = text;
    document.body.append(area);
    area.select();
    try { done = document.execCommand('copy'); } catch (e) { done = false; }
    area.remove();
  }
  if (done) toast('Счёт скопирован — можно вставить в переписку с клиентом');
  else toast('Не удалось скопировать счёт', true);
}

// --- Оформить покраску: задача в календаре и сообщение в Telegram ---------------------
async function placeOrder() {
  if (!pt.plate.input.value.trim()) { toast('Впишите номер машины', true); pt.plate.input.focus(); return; }
  const button = $('orderBtn');
  button.disabled = true;
  const res = await act(() => api('POST', '/api/paint/order', {plate: pt.plate.input.value, diameter: pt.diameter,
    wheels: pt.wheels, options: [...pt.picked], prices: pt.prices, ready: $('ready').value}));
  button.disabled = false;
  if (res) { toast(res.message); countDone(); }
}

// --- Оформленные покраски: сколько отдали партнёру — вписать, когда узнали ----------------
async function countDone() {
  const d = await act(() => api('GET', '/api/paint/done'));
  if (d) $('doneBtn').textContent = 'Оформленные' + (d.empty ? ` · без цены партнёра ${d.empty}` : '');
  return d;
}

async function openDone() {
  const d = await countDone();
  if (!d) return;
  const rows = d.rows.map((r) => {
    const margin = h('td', {class: 'num'}, r.margin);
    const given = priceInput(r.theirs, `Отдали партнёру за ${r.plate}`, async (v) => {
      const res = await api('POST', `/api/paint/done/${r.id}`, {price: v});
      margin.textContent = res.margin;
      countDone();
      return res;
    });
    given.placeholder = 'сумма';
    given.disabled = r.locked;
    return h('tr', {},
      h('td', {}, h('b', {}, r.plate), h('small', {}, r.client)),
      h('td', {class: 'pt-dname'}, r.name, h('small', {}, [r.note, r.ready ? 'готово к ' + r.ready : ''].filter(Boolean).join(' · '))),
      h('td', {}, r.order_id ? '№' + r.order_id : '—', h('small', {}, r.paid ? 'оплачен' : 'не оплачен')),
      h('td', {class: 'num'}, r.our),
      h('td', {}, given),
      margin,
      h('td', {}, r.party || 'партнёр не указан', h('small', {}, r.status)),
      h('td', {}, h('button', {type: 'button', class: 'btn sm', onclick: () => framePopup('/cash', `open=card-${r.id}`, openDone)}, 'Открыть')));
  });
  win('Оформленные покраски', [
    h('p', {class: 'muted pt-small'}, '«Отдали партнёру» можно вписать, когда узнаете цену — сохранится само. Партнёр, оплата ему и зарплата с работы — кнопка «Открыть».'),
    rows.length ? h('div', {class: 'pt-otable pt-done'}, h('table', {class: 'table'},
      h('thead', {}, h('tr', {}, ['Машина', 'Что делаем', 'Наряд', 'Клиенту', 'Отдали партнёру, ₽', 'Нам осталось', 'Партнёр', ''].map((t, i) => h('th', {class: i === 3 || i === 5 ? 'num' : null}, t)))),
      h('tbody', {}, rows))) : h('p', {class: 'muted pt-none'}, 'Пока ничего не оформляли.'),
    h('div', {class: 'pt-mfoot'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Закрыть'))], 'full');
  if (document.activeElement) document.activeElement.blur();
}

// --- Цены на покраску ---------------------------------------------------------------
function priceInput(value, label, save) {
  const input = h('input', {class: 'field pt-price', inputmode: 'decimal', value, 'aria-label': label});
  let saved = value;
  const commit = async () => {
    if (input.value.trim() === saved) return;
    const res = await act(() => save(input.value));
    if (res) { saved = res.price; input.value = res.price; toast(res.message); } else input.value = saved;
  };
  input.addEventListener('change', commit);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); input.blur(); } });
  return input;
}

// Как считается дополнение: «своя цена» — сумму вписывают в калькуляторе, за всю работу
const HOW = [['wheel', 'за колесо'], ['order', 'за заказ'], ['free', 'своя цена']];
const howBody = (way) => way === 'free' ? {free: true} : {free: false, per_wheel: way === 'wheel'};
async function openPrices() {
  const d = await act(() => api('GET', '/api/paint/prices'));
  if (!d) return;
  const base = h('div', {class: 'pt-base'}, d.sizes.map((s) => h('label', {class: 'pt-base-cell'},
    h('span', {}, 'R' + s.diameter),
    priceInput(s.price, `Цена R${s.diameter} за колесо`,
      (v) => api('POST', '/api/paint/prices/base', {diameter: s.diameter, price: v})))));
  const saveOption = (id, body) => api('POST', `/api/paint/options/${id}`, body);
  const rows = d.options.map((o) => {
    let way = o.free ? 'free' : o.per_wheel ? 'wheel' : 'order';
    const price = priceInput(o.price, `Цена «${o.name}»`, (v) => saveOption(o.id, {price: v}));
    const free = h('span', {class: 'muted pt-small'}, 'в калькуляторе');
    const showPrice = () => { price.hidden = way === 'free'; free.hidden = way !== 'free'; };
    showPrice();
    const how = picks('pt-how', HOW, way, async (value) => {
      const res = await act(() => saveOption(o.id, howBody(value)));
      if (res) { way = value; toast(res.message); showPrice(); } else how.set(way);
    }, 'Считается');
    const shown = h('input', {type: 'checkbox', checked: o.active, 'aria-label': `Показывать «${o.name}»`,
      onchange: async (e) => {
        const res = await act(() => saveOption(o.id, {active: e.target.checked}));
        if (res) { o.active = e.target.checked; toast(res.message); } else e.target.checked = o.active;
        tr.classList.toggle('pt-off', !o.active);
      }});
    const tr = h('tr', {class: o.active ? null : 'pt-off'},
      h('td', {class: 'pt-oname'}, h('b', {}, o.name), o.note ? h('small', {}, o.note) : null),
      h('td', {}, price, free),
      h('td', {}, how),
      h('td', {class: 'pt-shown'}, shown),
      h('td', {class: 'pt-del'}, h('button', {type: 'button', class: 'del', 'aria-label': `Удалить «${o.name}»`,
        title: 'Удалить', onclick: async () => {
          if (!await confirmModal('Удалить дополнение', `Удалить «${o.name}» насовсем? В уже выданных счетах оно останется.`,
            'Удалить', true)) return;
          const res = await act(() => api('DELETE', `/api/paint/options/${o.id}`));
          if (res) toast(res.message);
          openPrices();
        }}, '×')));
    return tr;
  });
  win('Цены на покраску', [
    h('h3', {class: 'pt-h3'}, 'Базовая покраска по размерам'),
    h('p', {class: 'muted pt-small'}, 'Цена за одно колесо, ₽. Поправьте число — сохранится само.'),
    base,
    h('h3', {class: 'pt-h3'}, 'Дополнения'),
    h('p', {class: 'muted pt-small'}, 'Снятая галочка «Показывать» прячет дополнение из калькулятора, не удаляя его.'),
    h('div', {class: 'pt-otable'}, h('table', {class: 'table'},
      h('thead', {}, h('tr', {}, h('th', {}, 'Дополнение'), h('th', {}, 'Цена, ₽'), h('th', {}, 'Считается'), h('th', {class: 'pt-shown'}, 'Показывать'), h('th', {}, ''))),
      h('tbody', {}, rows)),
    rows.length ? null : h('p', {class: 'muted pt-none'}, 'Дополнений нет')),
    h('div', {class: 'pt-mfoot'},
      h('button', {type: 'button', class: 'btn lg', onclick: addOption}, '+ Дополнение'),
      h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Закрыть'))], 'wide');
  onGone(async () => { if (await loadForm()) recalc(); });
  // Курсор в цене R13 — лишний: случайная цифра поменяла бы цену
  if (document.activeElement) document.activeElement.blur();
}

// «+ Дополнение» (владелец 29.11.2026): своё дополнение со своей ценой
function addOption() {
  let way = 'wheel';
  const name = h('input', {class: 'field', maxlength: 100, placeholder: 'Например: Полировка', 'aria-label': 'Что за дополнение'});
  const price = h('input', {class: 'field', inputmode: 'numeric', placeholder: '0', 'aria-label': 'Цена'});
  const note = h('input', {class: 'field', maxlength: 200, placeholder: 'Коротко, что это — видно в калькуляторе', 'aria-label': 'Пояснение'});
  const priceLabel = h('label', {}, 'Цена, ₽');
  const how = picks('pt-how', HOW, way, (v) => { way = v; price.hidden = priceLabel.hidden = v === 'free'; }, 'Считается');
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Добавить');
  win('Новое дополнение', h('form', {class: 'form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    save.disabled = true;
    const res = await act(() => api('POST', '/api/paint/options', Object.assign({name: name.value, price: price.value, note: note.value}, howBody(way))));
    save.disabled = false;
    if (!res) return;
    toast(res.message);
    openPrices();
  }},
  h('label', {}, 'Название'), name,
  priceLabel, price,
  h('label', {}, 'Считается'), how,
  h('label', {}, 'Пояснение'), note,
  h('div', {class: 'acts2 full', style: 'margin-top:6px'},
    h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Назад'), save)), null, openPrices);
  name.focus();
}

// --- Через партнёра: работа у партнёра с ценой с калькулятора ---------------------------
async function viaPartner() {
  await recalc();   // цена и название — по тому, что выбрано сейчас
  if (!pt.quote) return;
  const q = pt.quote;
  if (q.need) { toast(q.need, true); return; }
  const f = await act(() => api('GET', '/api/paint/partner/form'));
  if (!f) return;
  if (!f.parties.length) {
    win('Работа у партнёра', [h('p', {class: 'pt-note'}, f.message),
      h('div', {class: 'pt-mfoot'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Закрыть'))]);
    return;
  }
  let kind = f.kinds.some(([k]) => k === 'paint') ? 'paint' : f.kinds[0][0];
  let offers = [];
  const salary = {to: f.sal_none, mode: f.default_mode, people: new Set()};
  const needs = h('input', {type: 'checkbox', checked: f.needs_client.includes(kind)});
  const kindRow = picks('pt-kinds', f.kinds, kind, (k) => { kind = k; needs.checked = f.needs_client.includes(k); }, 'Вид');
  const party = h('select', {class: 'field', 'aria-label': 'Партнёр'}, h('option', {value: ''}, '— выберите —'),
    f.parties.map((p) => h('option', {value: p.uid}, p.title)));
  const list = h('datalist', {id: 'offerList'});
  const offer = h('input', {class: 'field', list: 'offerList', maxlength: 200, value: q.name, 'aria-label': 'Услуга'});
  const plate = h('input', {class: 'field pt-plate', maxlength: 15, value: pt.plate.input.value.trim(),
    'aria-label': 'Номер машины', placeholder: 'Номер'});
  const client = h('input', {class: 'field', value: pt.owner.name, 'aria-label': 'Клиент', placeholder: 'Клиент'});
  const phone = h('input', {class: 'field', inputmode: 'tel', value: pt.owner.phone, 'aria-label': 'Телефон', placeholder: 'Телефон'});
  const our = h('input', {class: 'field pt-price', inputmode: 'decimal', value: q.sum, 'aria-label': 'Цена клиенту'});
  const theirs = h('input', {class: 'field pt-price', inputmode: 'decimal', 'aria-label': 'Цена партнёра'});
  const creator = h('select', {class: 'field', 'aria-label': 'Оформил'}, h('option', {value: ''}, '— не выбран —'),
    f.people.map((p) => h('option', {value: p.id, selected: p.id === f.creator}, p.title)));
  // Зарплата с этой работы: кому, кому именно, как и сколько
  const toRow = picks('pt-kinds', f.salary_to, salary.to, (k) => { salary.to = k; drawSalary(); }, 'Кому');
  const peopleRow = h('div', {class: 'pt-people'});
  const drawPeople = () => peopleRow.replaceChildren(...f.people.map((p) => h('label', {class: 'pt-check'},
    h('input', {type: 'checkbox', checked: salary.people.has(p.id),
      onchange: (e) => { if (e.target.checked) salary.people.add(p.id); else salary.people.delete(p.id); }}), p.name)));
  const mode = h('select', {class: 'field', 'aria-label': 'Как начислять'},
    f.modes.map(([k, t]) => h('option', {value: k, selected: k === salary.mode}, t)));
  const value = h('input', {class: 'field pt-price', inputmode: 'decimal', 'aria-label': 'Сколько'});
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
    const res = await act(() => api('GET', `/api/paint/partner/offerings?party=${encodeURIComponent(party.value)}`));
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
  const note = q.extras.join(', ');
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Оформить');
  const form = h('form', {class: 'form pt-job', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    save.disabled = true;
    const res = await act(() => api('POST', '/api/paint/partner/job', {party: party.value, name: offer.value, kind,
      plate: plate.value, client: client.value, phone: phone.value, our: our.value, theirs: theirs.value,
      needs_client: needs.checked, creator_id: creator.value || null, note,
      salary: {to: salary.to, mode: mode.value, value: value.value, people: [...salary.people]}}));
    save.disabled = false;
    if (res) jobDone(res);
  }},
  h('label', {}, 'Вид'), kindRow,
  h('label', {}, 'Партнёр'), party,
  h('label', {}, 'Услуга'), h('div', {}, offer, list),
  h('span', {class: 'hint'}, note ? `Дополнения уйдут пометкой: ${note}` : 'Название — как в наряде и чеке; можно взять из списка партнёра.'),
  h('label', {}, 'Машина'), h('div', {class: 'pt-trio'}, plate, client, phone),
  h('span', {class: 'hint'}, 'Номер, клиент, телефон — можно не заполнять'),
  h('label', {}, 'Цена клиенту'), h('div', {class: 'row'}, our, h('span', {class: 'muted pt-small'}, '₽ — с калькулятора')),
  h('label', {}, 'Цена партнёра'), h('div', {class: 'row'}, theirs, h('span', {class: 'muted pt-small'}, '₽, пусто — согласуем с партнёром')),
  h('span'), h('label', {class: 'pt-check'}, needs, 'Цену согласовать с клиентом, когда партнёр назовёт свою'),
  h('label', {}, 'Оформил'), creator,
  h('div', {class: 'full pt-sep'}, 'Зарплата с этой работы'),
  h('label', {}, 'Кому'), toRow,
  peopleLabel, peopleRow,
  howLabel, howRow, howHint,
  h('div', {class: 'acts2 full pt-formacts'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'), save));
  win('Работа у партнёра', form, 'mid');
  party.focus();
}

// Оформили — что дальше; карточка работы живёт в «Кассе» → «Оплата партнёрам»
function jobDone(res) {
  win('Покраска у партнёра', [
    h('p', {class: 'pt-note'}, res.message),
    h('div', {class: 'acts2 pt-formacts'},
      h('button', {type: 'button', class: 'btn lg', onclick: () => { closeModal(); framePopup('/cash', `open=card-${res.id}`); }}, 'Карточка работы'),
      h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Готово'))]);
}

// --- Запуск ----------------------------------------------------------------------
function drawHeader() {
  drawMode(['tire'], 'tire', () => {});
  drawNav('Покраска', 'tire');
}

(async function start() {
  setupModal();
  if (!TOKEN) { toast('Откройте новый вид из программы', true); return; }
  pt.plate = platePicker(pickCar);
  $('plateBox').replaceWith(pt.plate.box);
  $('copyBtn').addEventListener('click', copyBill);
  $('orderBtn').addEventListener('click', placeOrder);
  $('partnerBtn').addEventListener('click', viaPartner);
  $('pricesBtn').addEventListener('click', openPrices);
  $('doneBtn').addEventListener('click', openDone);
  drawHeader();
  if (!await loadForm()) return;
  countDone();
  // Для снимков и ссылок: машина, выбор и окно сразу (#plate=…&d=…&w=…&o=1,2&open=prices|partner)
  const d = Number(PARAMS.get('d'));
  if (d && pt.form.sizes.includes(d)) { pt.diameter = d; }
  const w = Number(PARAMS.get('w'));
  if (w) pt.wheels = w;
  for (const id of (PARAMS.get('o') || '').split(',').map(Number).filter(Boolean)) pt.picked.add(id);
  drawChoice();
  await recalc();
  if (PARAMS.get('plate')) { pt.plate.input.value = PARAMS.get('plate'); await pickCar(PARAMS.get('plate')); }
  const open = PARAMS.get('open');
  if (open === 'prices') openPrices();
  else if (open === 'partner') viaPartner();
  else if (open === 'add') addOption();
  else if (open === 'done') openDone();
})();
window.addEventListener('resize', () => { clearTimeout(pt.resize); pt.resize = setTimeout(() => drawNav('Покраска', 'tire'), 150); });
