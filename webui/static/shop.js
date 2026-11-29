// Раздел «Магазин» в новом виде. Раскладка — как в старом экране: слева
// карточки товаров (поиск, категории), справа продажа: строки, +1/−1,
// кто продал, итого, «Пробить продажу» и «Добавить в открытый наряд».
'use strict';

const sh = {enabled: ['tire'], mode: PARAMS.get('mode') || localGet('mode') || 'tire', data: null,
  q: '', category: null, basket: [], selected: null, view: {lines: [], total: 0, total_text: '0 ₽'},
  seller: '', admin: '', photos: new Map(), searchTimer: null, resize: null, wide: false};

// Продажа живёт, пока открыта программа: ушли в другой раздел — вернулись к ней же
function loadBasket() {
  try {
    const saved = JSON.parse(localGet('shop.basket') || '[]');
    sh.basket = Array.isArray(saved) ? saved.filter((r) => Array.isArray(r) && r[1] > 0).map((r) => [Number(r[0]), Number(r[1])]) : [];
  } catch (e) { sh.basket = []; }
}
function keepBasket() { localSet('shop.basket', JSON.stringify(sh.basket)); }

// --- Шапка ---------------------------------------------------------------------
function drawHeader() {
  drawMode(sh.enabled, sh.mode, (d) => { sh.mode = d; drawHeader(); });
  drawNav('Магазин', sh.mode);
}

// --- Каталог -------------------------------------------------------------------
async function loadShop() {
  const query = new URLSearchParams();
  if (sh.q) query.set('q', sh.q);
  if (sh.category) query.set('category', sh.category);
  const data = await act(() => api('GET', '/api/shop' + (query.toString() ? '?' + query : '')));
  if (!data) return;
  sh.data = data;
  $('main').hidden = !data.on;
  $('off').hidden = data.on;
  if (!data.on) return;
  sh.category = data.category;
  $('hiddenBtn').textContent = data.hidden ? `Скрытые (${data.hidden})` : 'Скрытые';
  setShift(data.shift_open);
  drawChips();
  drawCards();
  drawWho();
  await drawBasket();
}

// «Смена открыта / закрыта» справа в шапке; поменялась — меню переразмечаем
function setShift(open) {
  const text = open ? 'Смена открыта' : 'Смена закрыта';
  if ($('shiftInfo').textContent === text) return;
  $('shiftInfo').textContent = text;
  drawNav('Магазин', sh.mode);
}

function drawChips() {
  const values = [null, ...sh.data.categories];
  $('chips').hidden = values.length < 2;
  $('chips').replaceChildren(...values.map((v) => h('button', {type: 'button', class: 'chip sh-chip',
    'aria-pressed': String(v === sh.category),
    onclick: () => { if (v !== sh.category) { sh.category = v; loadShop(); } }}, v || 'Все')));
}

function drawCards() {
  const cards = sh.data.cards;
  $('none').hidden = cards.length > 0;
  $('none').textContent = sh.data.searched || sh.category ? 'Ничего не нашлось' : 'Товаров нет. «+ Товар» — завести карточку.';
  $('grid').replaceChildren(...cards.map(cardTile));
}

function cardTile(c) {
  const picture = h('div', {class: 'sh-photo'});
  if (c.photo) showPhoto(picture, c);
  else picture.append(h('span', {}, 'нет фото'));
  return h('div', {class: 'sh-card' + (c.disabled ? ' off' : '')},
    h('button', {type: 'button', class: 'sh-add', title: c.disabled ? 'Нет на складе' : 'В продажу',
      onclick: () => addCard(c)},
    picture,
    h('span', {class: 'sh-info'},
      h('b', {class: 'sh-name'}, c.name),
      h('span', {class: 'sh-meta'}, c.meta || ' '),
      h('span', {class: 'sh-price'}, c.price_text),
      h('span', {class: 'sh-stock' + (c.tone ? ' tone-' + c.tone : '')}, c.stock))),
    h('button', {type: 'button', class: 'icon sh-pen', title: 'Править карточку', 'aria-label': `Править «${c.name}»`,
      onclick: () => cardDialog(c.id)}, '✎'));
}

async function showPhoto(box, c) {
  const key = `${c.id}:${c.photo}`;
  let src = sh.photos.get(key);
  if (src === undefined) {
    const data = await api('GET', `/api/shop/card/${c.id}/photo`).catch(() => null);
    src = data && data.photo;
    sh.photos.set(key, src || null);
  }
  box.replaceChildren(src ? h('img', {src, alt: ''}) : h('span', {}, 'нет фото'));
}

$('search').addEventListener('input', (e) => {
  clearTimeout(sh.searchTimer);
  sh.searchTimer = setTimeout(() => { sh.q = e.target.value.trim(); loadShop(); }, 250);
});

// --- Продажа -------------------------------------------------------------------
function addCard(c) {
  if (c.disabled) { toast(`«${c.name}» нет на складе — продать нельзя (Настройки → Склад)`, true); return; }
  const row = sh.basket.find((r) => r[0] === c.id);
  if (row) row[1] += 1; else sh.basket.push([c.id, 1]);
  sh.selected = c.id;
  keepBasket();
  drawBasket();
}

async function drawBasket() {
  const view = sh.basket.length ? await act(() => api('POST', '/api/shop/basket', {lines: sh.basket})) : null;
  sh.view = view || {lines: [], total: 0, total_text: '0 ₽'};
  // Карточку убрали из магазина — строка уходит из продажи
  const alive = new Set(sh.view.lines.map((l) => l.id));
  if (view) { sh.basket = sh.basket.filter((r) => alive.has(r[0])); keepBasket(); }
  if (!alive.has(sh.selected)) sh.selected = sh.view.lines.length ? sh.view.lines[sh.view.lines.length - 1].id : null;
  $('lines').replaceChildren(...sh.view.lines.map((l) => h('tr', {'aria-selected': String(l.id === sh.selected),
    onclick: () => { sh.selected = l.id; markLine(); }},
  h('td', {class: 'sh-text'}, l.name), h('td', {class: 'sh-qty'}, l.qty), h('td', {class: 'num sh-sum'}, l.sum))));
  $('linesEmpty').hidden = sh.view.lines.length > 0;
  $('total').textContent = sh.view.total_text;
  for (const id of ['plusBtn', 'minusBtn', 'dropBtn', 'clearBtn']) $(id).disabled = !sh.view.lines.length;
}
function markLine() {
  [...$('lines').children].forEach((tr, i) => tr.setAttribute('aria-selected', String(sh.view.lines[i].id === sh.selected)));
}

function changeLine(change) {
  if (sh.selected === null) { toast('Выберите строку в продаже'); return; }
  const row = sh.basket.find((r) => r[0] === sh.selected);
  if (!row) return;
  if (change === 0) sh.basket = sh.basket.filter((r) => r !== row);
  else {
    row[1] = Math.max(0, row[1] + change);
    if (!row[1]) sh.basket = sh.basket.filter((r) => r !== row);
  }
  keepBasket();
  drawBasket();
}
function clearBasket() { sh.basket = []; sh.selected = null; keepBasket(); drawBasket(); }
$('plusBtn').addEventListener('click', () => changeLine(1));
$('minusBtn').addEventListener('click', () => changeLine(-1));
$('dropBtn').addEventListener('click', () => changeLine(0));
$('clearBtn').addEventListener('click', clearBasket);

// «Продал» — когда процент с продаж включён; «Администратор» — когда ему
// идёт процент с магазина, а на смене их несколько
function fillSelect(select, people, value) {
  select.replaceChildren(h('option', {value: ''}, people.length ? '— выберите —' : 'никого нет'),
    ...people.map((p) => h('option', {value: p.id, selected: String(p.id) === String(value)}, p.name)));
}
function drawWho() {
  const {seller, admin} = sh.data;
  $('sellerRow').hidden = !seller.show;
  $('adminRow').hidden = !admin.show;
  if (!seller.people.some((p) => String(p.id) === sh.seller)) sh.seller = seller.default ? String(seller.default) : '';
  if (!admin.people.some((p) => String(p.id) === sh.admin)) sh.admin = '';
  fillSelect($('seller'), seller.people, sh.seller);
  fillSelect($('admin'), admin.people, sh.admin);
}
$('seller').addEventListener('change', (e) => { sh.seller = e.target.value; });
$('admin').addEventListener('change', (e) => { sh.admin = e.target.value; });

function whoOk() {
  if (sh.data.seller.show && !sh.seller) { toast('Выберите, кто продал', true); $('seller').focus(); return false; }
  if (sh.data.admin.show && !sh.admin) { toast('Выберите администратора продажи', true); $('admin').focus(); return false; }
  return true;
}

// --- Оплата: наличные, карта или раздельно ---------------------------------------
function size(wide) {
  $('modal').querySelector('.modal').classList.toggle('sh-mid', !!wide);
}

function payDialog() {
  if (!sh.view.lines.length) { toast('Щёлкните по карточкам — товары встанут в продажу'); return; }
  if (!sh.data.shift_open) { toast('Откройте смену: продажа проводится в смене', true); return; }
  if (!whoOk()) return;
  const total = sh.view.total;
  let method = 'cash';
  const cash = h('input', {class: 'field sh-cash', inputmode: 'decimal', placeholder: 'Сколько наличными', 'aria-label': 'Сколько наличными'});
  const cashRow = h('div', {class: 'sh-cash-row', hidden: true}, cash, h('span', {class: 'muted'}, 'остальное — картой'));
  const ways = h('div', {class: 'sh-ways', role: 'radiogroup', 'aria-label': 'Чем платят'});
  const draw = () => ways.replaceChildren(...[['cash', 'Наличные'], ['card', 'Карта'], ['mixed', 'Раздельно']].map(([key, title]) =>
    h('button', {type: 'button', role: 'radio', class: 'btn lg sh-way' + (key === method ? ' on' : ''), 'aria-checked': String(key === method),
      onclick: () => { method = key; draw(); cashRow.hidden = key !== 'mixed'; if (key === 'mixed') cash.focus(); }}, title)));
  draw();
  const pay = h('button', {type: 'submit', class: 'btn lg main'}, 'Пробить');
  size(false);
  openModal('Оплата', h('form', {class: 'sh-pay', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    if (method === 'mixed') {
      const value = Number(String(cash.value).replace(',', '.').replace(/\s/g, ''));
      if (!(value > 0 && value < total)) { toast(`Наличными — больше 0 и меньше ${money(total)}`, true); cash.focus(); return; }
    }
    pay.disabled = true;
    const res = await act(() => api('POST', '/api/shop/sell', {lines: sh.basket, method, cash: cash.value,
      seller_id: sh.seller || null, admin_id: sh.admin || null, expected_total: total}));
    pay.disabled = false;
    if (!res) return;
    closeModal();
    toast(res.message);
    sh.basket = [];
    sh.selected = null;
    keepBasket();
    loadShop();
  }},
  h('div', {class: 'sh-due'}, h('span', {}, 'К оплате'), h('b', {}, money(total))),
  ways, cashRow,
  h('div', {class: 'acts2 sh-acts'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'), pay)));
  if (document.activeElement) document.activeElement.blur();
}
$('sellBtn').addEventListener('click', payDialog);

// --- В открытый наряд ------------------------------------------------------------
async function toOrder() {
  if (!sh.view.lines.length) { toast('Сначала выберите товары'); return; }
  if (!whoOk()) return;
  const data = await act(() => api('GET', '/api/shop/orders'));
  if (!data) return;
  if (!data.orders.length) { toast('Открытых нарядов нет'); return; }
  size(false);
  openModal('В наряд', [h('p', {class: 'sh-ask'}, 'В какой наряд добавить:'),
    h('div', {class: 'sh-orders'}, data.orders.map((o) => h('button', {type: 'button', class: 'opt', onclick: async () => {
      const res = await act(() => api('POST', '/api/shop/to-order', {order_id: o.id, lines: sh.basket,
        seller_id: sh.seller || null, admin_id: sh.admin || null}));
      if (!res) return;
      closeModal();
      sh.basket = [];
      keepBasket();
      localSet('mode', res.direction);
      location.href = `/orders#token=${encodeURIComponent(TOKEN)}&order=${res.order_id}&mode=${res.direction}`;
    }}, h('b', {}, o.title)))),
    h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, 'Отмена')]);
  if (document.activeElement) document.activeElement.blur();
}
$('orderBtn').addEventListener('click', toOrder);

// --- Карточка товара -------------------------------------------------------------
// Фото уменьшаем здесь же: в запрос идёт снимок до 60 КБ (сервер уменьшит ещё)
function shrinkPhoto(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('Фото не открылось'));
    reader.onload = () => {
      const image = new Image();
      image.onerror = () => reject(new Error('Это не похоже на фото — выберите картинку (jpg, png)'));
      image.onload = () => {
        let side = 480;
        let quality = 0.85;
        for (let i = 0; i < 8; i++) {
          const scale = Math.min(1, side / Math.max(image.width, image.height));
          const canvas = document.createElement('canvas');
          canvas.width = Math.max(1, Math.round(image.width * scale));
          canvas.height = Math.max(1, Math.round(image.height * scale));
          const ctx = canvas.getContext('2d');
          ctx.fillStyle = '#ffffff';
          ctx.fillRect(0, 0, canvas.width, canvas.height);
          ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
          const data = canvas.toDataURL('image/jpeg', quality);
          if (data.length < 60000) { resolve(data); return; }
          quality -= 0.1;
          if (quality < 0.5) { side = Math.round(side * 0.8); quality = 0.8; }
        }
        reject(new Error('Фото слишком большое'));
      };
      image.src = reader.result;
    };
    reader.readAsDataURL(file);
  });
}

async function cardDialog(id) {
  const info = await act(() => api('GET', '/api/shop/card' + (id ? `/${id}` : '')));
  if (!info) return;
  const c = info.card || {name: '', category: '', sku: '', price: '', purchase_price: '', quantity: '0', min_quantity: '0', bonus: ''};
  const field = (key, extra) => h('input', Object.assign({class: 'field', value: c[key], 'aria-label': key}, extra || {}));
  const f = {
    name: field('name', {maxlength: 120, 'aria-label': 'Название'}),
    category: field('category', {maxlength: 60, list: 'shCats', 'aria-label': 'Категория'}),
    sku: field('sku', {maxlength: 60, 'aria-label': 'Артикул', class: 'field sh-mid-field'}),
    price: field('price', {inputmode: 'decimal', class: 'field sh-num', 'aria-label': 'Цена продажи'}),
    purchase_price: field('purchase_price', {inputmode: 'decimal', class: 'field sh-num', 'aria-label': 'Закупка'}),
    quantity: field('quantity', {inputmode: 'decimal', class: 'field sh-num', 'aria-label': 'Остаток'}),
    min_quantity: field('min_quantity', {inputmode: 'decimal', class: 'field sh-num', 'aria-label': 'Мало, если меньше'}),
    bonus: field('bonus', {inputmode: 'decimal', class: 'field sh-num', 'aria-label': 'Бонус продавцу'}),
  };
  const cats = h('datalist', {id: 'shCats'}, info.categories.map((v) => h('option', {value: v})));
  let photo = null;          // новое фото строкой data:
  let dropPhoto = false;
  const preview = h('div', {class: 'sh-preview'});
  const drawPreview = (src) => preview.replaceChildren(src ? h('img', {src, alt: 'Фото товара'}) : h('span', {}, 'нет фото — необязательно'));
  drawPreview(info.photo);
  const file = h('input', {type: 'file', accept: 'image/*', hidden: true, onchange: async () => {
    if (!file.files.length) return;
    const data = await act(() => shrinkPhoto(file.files[0]));
    file.value = '';
    if (!data) return;
    photo = data;
    dropPhoto = false;
    drawPreview(data);
  }});
  const save = h('button', {type: 'submit', class: 'btn lg accent'}, 'Сохранить');
  const form = h('form', {class: 'form sh-form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    const body = {};
    for (const [key, input] of Object.entries(f)) body[key] = input.value;
    if (photo) body.photo = photo;
    if (dropPhoto) body.drop_photo = true;
    save.disabled = true;
    const res = await act(() => api(id ? 'PATCH' : 'POST', '/api/shop/card' + (id ? `/${id}` : ''), body));
    save.disabled = false;
    if (!res) return;
    closeModal();
    toast(res.message);
    loadShop();
  }},
  h('label', {}, 'Название'), f.name,
  h('label', {}, 'Категория'), f.category, cats,
  h('label', {}, 'Артикул'), f.sku,
  h('label', {}, 'Цена продажи, ₽'), f.price,
  h('label', {}, 'Закупка, ₽'), f.purchase_price,
  h('label', {}, id ? 'Остаток' : 'Остаток сейчас'), f.quantity,
  h('label', {}, 'Мало, если меньше'), f.min_quantity,
  h('label', {}, 'Бонус продавцу, ₽ за шт'), f.bonus,
  h('span', {class: 'hint'}, 'Пусто — по ставке магазина. Указан — бонус вместо процента.'),
  h('label', {class: 'sh-top'}, 'Фото'),
  h('div', {class: 'sh-photo-edit'}, preview, h('div', {class: 'sh-photo-acts'},
    h('button', {type: 'button', class: 'btn', onclick: () => file.click()}, 'Выбрать фото…'),
    h('button', {type: 'button', class: 'btn', onclick: () => { photo = null; dropPhoto = !!id; drawPreview(null); }}, 'Убрать фото')), file),
  h('div', {class: 'full sh-card-acts'},
    id ? h('button', {type: 'button', class: 'btn lg', onclick: () => removeCard(id, c.name)}, 'Скрыть') : null,
    id ? h('button', {type: 'button', class: 'btn lg danger', onclick: () => deleteCard(id, c.name)}, 'Удалить') : null,
    h('span', {class: 'sh-grow'}),
    h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'), save));
  size(true);
  openModal(id ? 'Товар' : 'Новый товар', form);
  f.name.focus();
}
$('newBtn').addEventListener('click', () => cardDialog(null));

async function removeCard(id, name) {
  size(false);
  if (!await confirmModal('Скрыть товар', `Скрыть «${name}» из магазина? Вернуть можно в «Скрытых». Проданное останется в истории.`, 'Скрыть')) {
    cardDialog(id);
    return;
  }
  const res = await act(() => api('DELETE', `/api/shop/card/${id}`));
  if (res) toast(res.message);
  loadShop();
}

// Удалить насовсем и «Скрытые» (владелец 29.11.2026: скрыть, добавить, удалить — везде)
async function deleteCard(id, name, after) {
  size(false);
  if (!await confirmModal('Удалить товар', `Удалить «${name}» насовсем? Вернуть будет нельзя. Если его уже продавали — в старых продажах он останется. Чтобы убрать на время, лучше «Скрыть».`, 'Удалить', true)) {
    if (after) after(); else cardDialog(id);
    return;
  }
  const res = await act(() => api('POST', `/api/shop/card/${id}/delete`, {}));
  if (res) toast(res.message);
  loadShop();
  if (after) after();
}

$('hiddenBtn').addEventListener('click', openHidden);
async function openHidden() {
  const data = await act(() => api('GET', '/api/shop/hidden'));
  if (!data) return;
  size(false);
  const list = data.rows.length
    ? h('div', {class: 'sh-hidden'}, data.rows.map((row) => h('div', {class: 'sh-hidden-row'},
      h('span', {}, h('b', {}, row.name), row.category ? h('small', {}, row.category) : null),
      h('button', {type: 'button', class: 'btn', onclick: async () => {
        const res = await act(() => api('POST', `/api/shop/card/${row.id}/restore`, {}));
        if (!res) return;
        toast(res.message);
        loadShop();
        openHidden();
      }}, 'Вернуть'),
      h('button', {type: 'button', class: 'btn', onclick: () => deleteCard(row.id, row.name, openHidden)}, 'Удалить'))))
    : h('p', {class: 'muted'}, 'Скрытых товаров нет');
  openModal('Скрытые товары', [h('p', {class: 'muted', style: 'margin:0'}, 'Их нет на витрине и в продаже. «Вернуть» — и товар снова в магазине с ценой и остатком.'),
    list, h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, 'Закрыть')]);
}

// --- Запуск --------------------------------------------------------------------------
(async function start() {
  setupModal();
  if (!TOKEN) { toast('Откройте новый вид из программы', true); return; }
  loadBasket();
  // Для снимков и ссылок: продажа сразу с товарами (#fill=id:сколько,…)
  const fill = PARAMS.get('fill');
  if (fill) sh.basket = fill.split(',').map((p) => p.split(':').map(Number)).filter((r) => r[0] > 0 && r[1] > 0);
  const board = await act(() => api('GET', '/api/board'));
  if (board) {
    sh.enabled = board.enabled.length ? board.enabled : ['tire'];
    if (!sh.enabled.includes(sh.mode)) sh.mode = sh.enabled[0];
    $('shiftInfo').textContent = board.shift_open ? 'Смена открыта' : 'Смена закрыта';
  }
  drawHeader();
  await loadShop();
  if (PARAMS.get('seller')) { sh.seller = PARAMS.get('seller'); $('seller').value = sh.seller; }
  // Открыть окно сразу (#open=pay|order|new|card-<id>)
  const open = PARAMS.get('open');
  if (open === 'pay') payDialog();
  else if (open === 'order') toOrder();
  else if (open === 'new') cardDialog(null);
  else if (open === 'hidden') openHidden();
  else if (open && open.startsWith('card-')) cardDialog(Number(open.slice(5)));
  // Остатки меняются и из нарядов — обновляем, пока на раздел смотрят
  setInterval(() => { if ($('modal').hidden && !document.hidden) loadShop(); }, 30000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && $('modal').hidden) loadShop(); });
})();
window.addEventListener('resize', () => { clearTimeout(sh.resize); sh.resize = setTimeout(() => drawNav('Магазин', sh.mode), 150); });
