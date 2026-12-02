// Раздел «Сотрудники» в новом виде. Раскладка — как в старом экране: слева
// смена (открыть / закрыть с пересчётом кассы), кто на смене, новый
// сотрудник, список сотрудников с правками; справа зарплата за период,
// выдача, ведомость. Проверяет и считает программа, здесь только показ.
'use strict';

const st = {enabled: ['tire'], mode: PARAMS.get('mode') || localGet('mode') || 'tire', data: null,
  selected: Number(PARAMS.get('sel')) || null, back: null, payoutPick: null, historyPick: null, role: null};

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
  box.classList.toggle('st-posts-win', size === 'posts');
  st.back = back || null;
  openModal(title, body);
}
function ask(title, text, okText, danger) {
  const box = $('modal').querySelector('.modal');
  box.classList.remove('st-mid', 'st-wide', 'st-posts-win');
  st.back = null;
  return confirmModal(title, text, okText, danger);
}
// Закрыли крестиком, Esc или щелчком мимо: вложенное окно — назад, иначе — свежий экран
function closedByHand() {
  setTimeout(() => {
    if (!$('modal').hidden) return;
    const back = st.back;
    st.back = null;
    if (back) back(); else load();
  }, 0);
}
function closeTo(back) { st.back = null; closeModal(); if (back) back(); else load(); }
const acts = (cancelText, okButton, back) => h('div', {class: 'acts2 st-acts'},
  h('button', {type: 'button', class: 'btn lg', onclick: () => closeTo(back)}, cancelText), okButton);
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
  $('washBtn').hidden = !d.wash;
  // Кто на смене
  $('onShift').replaceChildren(...(d.on_shift.length
    ? [h('span', {class: 'st-label'}, 'На смене:'), ...d.on_shift.map((p) => h('button', {type: 'button', class: 'chip',
      title: 'Подставить номер', onclick: () => { $('workId').value = p.id; $('workId').focus(); }}, `${p.title} · с ${p.since}`))]
    : [h('span', {class: 'muted'}, s.open ? 'Пока никто не начал смену' : 'Смена не открыта — сначала «Открыть смену»')]));
  $('peopleList').replaceChildren(...d.employees.map((p) => h('option', {value: p.id}, p.title)));
  // Новый сотрудник: категории
  const role = $('newRole');
  const keep = role.value;
  role.replaceChildren(...(d.roles.length ? d.roles : [{id: '', title: 'Мастер'}]).map((r) => h('option', {value: r.id}, r.title)));
  if ([...role.options].some((o) => o.value === keep)) role.value = keep;
  $('adminHint').textContent = d.admin_hint;
  adminToggled();
  // Список
  if (st.selected && !d.employees.some((p) => p.id === st.selected)) st.selected = null;
  $('people').replaceChildren(...d.employees.map((p) => h('tr', {'aria-selected': String(p.id === st.selected), tabindex: '0',
    onclick: () => pick(p.id), onkeydown: (e) => { if (e.key === 'Enter') pick(p.id); }},
  h('td', {class: 'st-c-id'}, String(p.id)), h('td', {class: 'st-wrap'}, p.name), h('td', {class: 'st-wrap'}, p.role),
  h('td', {class: 'st-wrap'}, p.percent), h('td', {}, p.phone), h('td', {class: 'st-c-date'}, p.created))));
  $('peopleNone').hidden = d.employees.length > 0;
  $('removedRow').hidden = !d.removed;
  $('removedBtn').textContent = `Убранные (${d.removed})`;
  $('salaryVisible').checked = d.salary_visible;
  // Зарплата не в тарифе — блок зарплаты и «видят заработок» не показываем.
  // Выдача и ведомость — с «Бизнеса» (01.12.2026)
  const salaryCard = document.querySelector('.st-right');
  if (salaryCard) salaryCard.hidden = d.salary_on === false;
  $('salaryVisible').closest('label').hidden = d.salary_on === false;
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
function chosen() {
  const p = st.data && st.data.employees.find((e) => e.id === st.selected);
  if (!p) toast('Выберите сотрудника в списке');
  return p || null;
}

// --- Смена: открыть и закрыть ----------------------------------------------------
$('shiftBtn').addEventListener('click', () => (st.data && st.data.shift.open ? closeShift() : openShift()));

async function openShift() {
  const f = await act(() => api('GET', '/api/people/shift/open'));
  if (!f) return;
  const posts = h('input', {class: 'field st-pct', inputmode: 'numeric', value: String(f.posts), maxlength: 2, 'aria-label': 'Постов'});
  const cash = h('input', {class: 'field st-amount', inputmode: 'decimal', value: f.cash, 'aria-label': 'Наличных в кассе, ₽'});
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Открыть смену');
  win('Открытие смены', h('form', {class: 'form', autocomplete: 'off', onsubmit: submitter(save, async () => {
    const res = await act(() => api('POST', '/api/people/shift/open', {posts: posts.value, cash: cash.value}));
    if (!res) return;
    done(res.message, res.lines);
  })},
  f.no_posts ? null : [h('label', {}, 'Сколько постов работает'), posts],
  h('label', {}, 'Наличных в кассе, ₽'), cash,
  h('span', {class: 'hint'}, 'Пересчитайте, сколько наличных сейчас в кассе. ' + (f.hint || '')),
  h('div', {class: 'full'}, acts('Отмена', save))), 'mid');
  (f.no_posts ? cash : posts).select();
}

// Итог действия — окно с одной кнопкой «Хорошо»
function done(title, lines) {
  win(title, [h('div', {class: 'st-lines'}, lines.map((l) => h('p', {}, l))),
    h('div', {class: 'acts2 st-acts'}, h('span'), h('button', {type: 'button', class: 'btn lg', onclick: () => closeTo(null)}, 'Хорошо'))]);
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
      o.skipped ? h('span', {class: 'st-earn-skip'}, `не начисляется: ${o.skipped}`) : null)))));
}

function closed(r) {
  win('Смена закрыта', [
    h('dl', {class: 'kv'}, h('dt', {}, 'Период'), h('dd', {}, r.period),
      h('dt', {}, 'Касса'), h('dd', {class: 'tone-' + ({ok: 'free', bad: 'late', warn: 'wait'})[r.cash_tone]}, r.cash)),
    h('div', {class: 'st-sep'}, 'Начислено зарплаты'),
    salaryList(r.people, 'Нет начислений'),
    h('p', {class: 'st-sum'}, r.total),
    h('div', {class: 'acts2 st-acts'}, h('span'), h('button', {type: 'button', class: 'btn lg', onclick: () => closeTo(null)}, 'Хорошо'))], 'mid');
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
    h('div', {class: 'acts2 st-acts'}, h('span'), h('button', {type: 'button', class: 'btn lg', onclick: () => closeTo(null)}, 'Закрыть'))], 'mid');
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

// --- Посты мойки на сегодня ------------------------------------------------------
$('washBtn').addEventListener('click', washPosts);
async function washPosts() {
  const d = await act(() => api('GET', '/api/people/wash-posts'));
  if (!d) return;
  const rows = d.posts.map((p) => {
    let tail;
    if (p.blocked) {
      tail = h('button', {type: 'button', class: 'btn', onclick: async () => {
        const res = await act(() => api('POST', `/api/people/wash-posts/${p.post}/unblock`, {}));
        if (res) toast(res.message);
        washPosts();
      }}, 'Открыть пост');
    } else {
      const reason = h('select', {class: 'field st-reason', 'aria-label': `Причина, пост ${p.post}`},
        d.reasons.map((r) => h('option', {value: r}, r)));
      tail = [reason, h('button', {type: 'button', class: 'btn', onclick: async () => {
        const text = `Закрыть пост ${p.post} до конца дня (${reason.value})?` +
          (p.state === 'busy' ? ' Машина на нём домывается — новых на этот пост не ставим.' : '');
        if (await ask('Закрыть пост', text, 'Закрыть на день')) {
          const res = await act(() => api('POST', `/api/people/wash-posts/${p.post}/block`, {reason: reason.value}));
          if (res) toast(res.message);
        }
        washPosts();
      }}, 'Закрыть на день')];
    }
    return h('div', {class: 'st-post'}, h('b', {class: 'st-post-no'}, `Пост ${p.post}`),
      h('span', {class: 'st-post-text tone-' + p.tone}, p.text), h('span', {class: 'st-post-acts'}, tail));
  });
  win(d.title, [h('p', {class: 'muted st-info'}, 'Заболел или выходной — закройте пост на весь день. До завтра на него не ставят машины.'),
    h('div', {class: 'st-posts'}, rows),
    h('p', {class: 'muted st-small'}, 'Часы работы постов — «Настройки» → «Мойка» → «Посты и запись».'),
    h('div', {class: 'acts2 st-acts'}, h('span'), h('button', {type: 'button', class: 'btn lg', onclick: () => closeTo(null)}, 'Закрыть'))], 'posts');
  if (document.activeElement) document.activeElement.blur();
}

// --- Новый сотрудник -------------------------------------------------------------
function isAdminRole(id) { return !!(st.data && st.data.roles.some((r) => String(r.id) === String(id) && r.is_admin)); }
function adminToggled() {
  const on = $('newAdmin').checked;
  $('adminBox').hidden = !on;
  const role = $('newRole');
  if (on) {
    const admin = st.data && st.data.roles.find((r) => r.is_admin);
    if (admin) role.value = String(admin.id);
  } else if (isAdminRole(role.value)) {
    const first = st.data && st.data.roles.find((r) => !r.is_admin);
    if (first) role.value = String(first.id);
  }
  role.disabled = on;
}
$('newAdmin').addEventListener('change', () => { adminToggled(); if ($('newAdmin').checked) $('newPercent').focus(); });
$('newRole').addEventListener('change', () => {
  if (isAdminRole($('newRole').value) && !$('newAdmin').checked) { $('newAdmin').checked = true; adminToggled(); $('newPercent').focus(); }
});
$('newForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  if (!$('newId').value.trim()) { toast('Номер сотрудника — числом', true); $('newId').focus(); return; }
  const admin = $('newAdmin').checked;
  if (admin && !$('newPercent').value.trim()) { toast('Укажите процент от выручки', true); $('newPercent').focus(); return; }
  const res = await act(() => api('POST', '/api/people', {id: $('newId').value, name: $('newName').value,
    role_id: admin ? null : ($('newRole').value || null), admin, admin_percent: $('newPercent').value}));
  if (!res) return;
  toast(res.message);
  $('newId').value = ''; $('newName').value = ''; $('newPercent').value = '';
  $('newAdmin').checked = false;
  await load();
});
$('rolesBtn').addEventListener('click', () => rolesEditor(null, null));

// --- Правки выбранного сотрудника ----------------------------------------------------
document.querySelector('.st-tools').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  const p = chosen();
  if (!p) return;
  ({pin: phonePin, name: editName, role: editRole, partners: togglePartners, rate: editRate,
    remove: removePerson})[b.dataset.do](p);
});

// Убрать сотрудника (владелец 29.11.2026: «просто можно убирать»): по PIN,
// не на смене; наряды и зарплата по нему остаются, вернуть можно
async function removePerson(p) {
  const info = await act(() => api('GET', `/api/people/${p.id}/owed`));
  if (!info) return;
  const admin = pinField();
  const go = h('button', {type: 'submit', class: 'btn danger lg'}, 'Убрать');
  win(`Убрать ${info.title}?`, h('form', {class: 'st-col', autocomplete: 'off', onsubmit: submitter(go, async () => {
    const res = await act(() => api('POST', `/api/people/${p.id}/remove`, {pin: admin.value}));
    if (!res) return;
    toast(res.message);
    st.selected = null;
    closeTo(null);
  })},
  h('p', {style: 'margin:0'}, 'Пропадёт из списка и со смены. Наряды, зарплата и выплаты по нему остаются в отчётах. Вернуть можно в «Убранные».'),
  info.owed >= 0.01 ? h('p', {class: 'banner warn', style: 'margin:0'}, `Ему ещё к выдаче ${money(info.owed)} — выдать можно и после.`) : null,
  h('div', {class: 'form'}, h('label', {}, 'Админский PIN'), admin),
  acts('Отмена', go)), 'mid');
  admin.focus();
}

$('removedBtn').addEventListener('click', removedWindow);
async function removedWindow() {
  const data = await act(() => api('GET', '/api/people/removed'));
  if (!data) return;
  const admin = pinField();
  const rows = data.people.map((p) => h('div', {class: 'opt'},
    h('span', {class: 'st-opt-text'}, h('b', {}, p.title), p.owed >= 0.01 ? h('small', {}, `к выдаче ${money(p.owed)}`) : null),
    h('button', {type: 'button', class: 'btn r', onclick: async () => {
      const res = await act(() => api('POST', `/api/people/${p.id}/restore`, {pin: admin.value}));
      if (!res) return;
      toast(res.message);
      closeTo(null);
    }}, 'Вернуть')));
  win('Убранные сотрудники', h('div', {class: 'st-col'},
    rows.length ? rows : h('p', {class: 'muted'}, 'Никого не убирали'),
    rows.length ? h('div', {class: 'form'}, h('label', {}, 'Админский PIN'), admin) : null,
    h('div', {class: 'row', style: 'justify-content:flex-end'}, h('button', {type: 'button', class: 'btn lg', onclick: () => closeTo(null)}, 'Закрыть'))), 'mid');
}

function editName(p) {
  const name = h('input', {class: 'field', maxlength: 100, value: p.name, 'aria-label': 'Имя'});
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Сохранить');
  win('Имя сотрудника', h('form', {class: 'form', autocomplete: 'off', onsubmit: submitter(save, async () => {
    const res = await act(() => api('POST', `/api/people/${p.id}/name`, {name: name.value}));
    if (!res) return;
    toast(res.message);
    closeTo(null);
  })},
  h('label', {}, `Имя №${p.id}`), name,
  h('span', {class: 'hint'}, 'Имя видно там, где речь о зарплате. В наряде и чеке сотрудник остаётся номером.'),
  h('div', {class: 'full'}, acts('Отмена', save))));
  name.select();
}

function phonePin(p) {
  const phone = h('input', {class: 'field st-pin', type: 'password', inputmode: 'numeric', maxlength: 4, autocomplete: 'off',
    'aria-label': 'ПИН для телефона'});
  const admin = pinField();
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Сохранить');
  win('ПИН для телефона', h('form', {class: 'form', autocomplete: 'off', onsubmit: submitter(save, async () => {
    const res = await act(() => api('POST', `/api/people/${p.id}/phone-pin`, {phone_pin: phone.value, pin: admin.value}));
    if (!res) return;
    toast(res.message);
    closeTo(null);
  })},
  h('p', {class: 'full st-lead'}, p.title),
  h('p', {class: 'full muted st-info'}, '4 цифры. Скажите их мастеру: он выберет себя на телефоне и введёт этот ПИН. Пусто — снять ПИН.'),
  h('label', {}, 'ПИН для телефона'), phone,
  h('label', {}, 'Админский PIN'), admin,
  h('div', {class: 'full'}, acts('Отмена', save))), 'mid');
  phone.focus();
}

async function editRole(p) {
  const f = await act(() => api('GET', `/api/people/${p.id}/role`));
  if (!f) return;
  let value = f.current;
  const list = h('div', {class: 'st-options', role: 'radiogroup', 'aria-label': 'Категория'});
  const drawList = () => list.replaceChildren(...f.roles.map((r) => h('button', {type: 'button', role: 'radio',
    class: 'opt' + (r.id === value ? ' on' : ''), 'aria-checked': String(r.id === value), onclick: () => { value = r.id; drawList(); }},
  h('span', {class: 'st-radio' + (r.id === value ? ' on' : '')}), h('span', {class: 'st-opt-text'}, h('b', {}, r.title), h('small', {}, r.note)))));
  drawList();
  const admin = pinField();
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Сохранить');
  win(f.title, h('form', {class: 'st-col', autocomplete: 'off', onsubmit: submitter(save, async () => {
    const res = await act(() => api('POST', `/api/people/${p.id}/role`, {role_id: value, pin: admin.value}));
    if (!res) return;
    toast(res.message);
    closeTo(null);
  })},
  f.roles.length ? list : h('p', {class: 'muted'}, 'Категорий нет — заведите их кнопкой «Категории…».'),
  h('p', {class: 'muted st-small'}, 'Без категории — начисляется со всех услуг, как обычному мастеру.'),
  h('div', {class: 'form'}, h('label', {}, 'Админский PIN'), admin),
  h('div', {class: 'row'}, h('button', {type: 'button', class: 'btn', onclick: () => rolesEditor(null, () => editRole(p))}, 'Настроить категории…')),
  acts('Отмена', save)), 'mid');
  if (document.activeElement) document.activeElement.blur();
}

async function editRate(p) {
  const f = await act(() => api('GET', `/api/people/${p.id}/rate`));
  if (!f) return;
  let key = f.choices[0].key;
  const percent = h('input', {class: 'field st-pct', inputmode: 'decimal', maxlength: 6, 'aria-label': 'Новый процент'});
  const which = h('div', {class: 'st-options', role: 'radiogroup', 'aria-label': 'Какую ставку меняем'});
  const drawWhich = () => {
    which.replaceChildren(...f.choices.map((c) => h('button', {type: 'button', role: 'radio', class: 'opt' + (c.key === key ? ' on' : ''),
      'aria-checked': String(c.key === key), onclick: () => { key = c.key; drawWhich(); percent.value = c.value; percent.select(); }},
    h('span', {class: 'st-radio' + (c.key === key ? ' on' : '')}), h('span', {class: 'st-opt-text'}, h('b', {}, c.title)),
    h('span', {class: 'r'}, `${c.value}%`))));
  };
  drawWhich();
  percent.value = f.choices[0].value;
  const admin = pinField();
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Сохранить');
  win(f.title, h('form', {class: 'st-col', autocomplete: 'off', onsubmit: submitter(save, async () => {
    const res = await act(() => api('POST', `/api/people/${p.id}/rate`, {direction: key, percent: percent.value, pin: admin.value}));
    if (!res) return;
    toast(res.message);
    closeTo(null);
  })},
  f.choices.length > 1 ? [h('p', {class: 'muted st-small'}, 'Какую ставку меняем?'), which] : null,
  h('div', {class: 'form'}, h('label', {}, 'Новый процент'), h('div', {class: 'row'}, percent, h('span', {class: 'muted'}, '%')),
    h('label', {}, 'Админский PIN'), admin),
  acts('Отмена', save)), 'mid');
  percent.select();
}

async function togglePartners(p) {
  const f = await act(() => api('GET', `/api/people/${p.id}/partners`));
  if (!f) return;
  if (!await ask('Партнёры', f.question, f.ok_text)) return;
  const res = await act(() => api('POST', `/api/people/${p.id}/partners`, {on: f.on}));
  if (res) toast(res.message);
  load();
}

// «Мастера видят свой заработок» — по админскому PIN; передумали — галочка как была
$('salaryVisible').addEventListener('change', (e) => {
  const wanted = e.target.checked;
  e.target.checked = !wanted;
  const admin = pinField();
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, wanted ? 'Показывать' : 'Не показывать');
  win('Заработок в телефоне', h('form', {class: 'form', autocomplete: 'off', onsubmit: submitter(save, async () => {
    const res = await act(() => api('POST', '/api/people/salary-visible', {on: wanted, pin: admin.value}));
    if (!res) return;
    toast(res.message);
    closeTo(null);
  })},
  h('p', {class: 'full st-info'}, wanted ? 'Мастера увидят в телефоне свой заработок: сегодня, неделя, к выплате.'
    : 'Мастера больше не увидят в телефоне свой заработок.'),
  h('label', {}, 'Админский PIN'), admin,
  h('div', {class: 'full'}, acts('Отмена', save))));
  admin.focus();
});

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
    hint.textContent = `${r.title}: к выдаче ${r.balance}`;
  };
  const body = h('tbody', {}, d.rows.map((r) => h('tr', {'data-id': r.id, 'aria-selected': String(r.id === st.payoutPick),
    onclick: () => { choose(r, true); amount.focus(); }},
  h('td', {class: 'st-wrap'}, r.title), h('td', {class: 'num'}, r.accrued), h('td', {class: 'num'}, r.paid),
  h('td', {class: 'num st-strong' + (r.negative ? ' tone-late' : '')}, r.balance))));
  const give = h('button', {type: 'submit', class: 'btn accent lg'}, 'Выдать');
  const send = async (advance) => api('POST', '/api/people/payout', {employee_id: st.payoutPick, amount: amount.value, method,
    pin: admin.value, comment: comment.value, advance});
  const form = h('form', {class: 'st-col', autocomplete: 'off', onsubmit: submitter(give, async () => {
    if (!st.payoutPick) { toast('Выберите сотрудника', true); return; }
    let res = await act(() => send(false));
    if (!res) return;
    if (res.advance) {
      const values = {amount: amount.value, method, pin: admin.value, comment: comment.value};
      if (!await ask('Это аванс', res.question, 'Выдать аванс')) { payout(); return; }
      res = await act(() => api('POST', '/api/people/payout', Object.assign({employee_id: st.payoutPick, advance: true}, values)));
      if (!res) { payout(); return; }
    }
    toast(res.message);
    payout();
  })},
  h('div', {class: 'st-scroll st-pay-list'}, h('table', {class: 'table st-table'},
    h('thead', {}, h('tr', {}, h('th', {}, 'Сотрудник'), h('th', {class: 'num'}, 'Начислено'), h('th', {class: 'num'}, 'Выдано'),
      h('th', {class: 'num'}, 'К выдаче'))), body)),
  hint,
  h('div', {class: 'st-pay-form'},
    h('label', {}, 'Сумма, ₽'), amount, h('label', {}, 'Чем'), way,
    h('label', {}, 'Админский PIN'), admin, h('label', {}, 'Комментарий'), comment),
  h('div', {class: 'st-pay-acts'}, give,
    h('button', {type: 'button', class: 'btn lg', onclick: () => history()}, 'История выплат'),
    h('button', {type: 'button', class: 'btn lg st-push', onclick: () => closeTo(null)}, 'Закрыть')));
  win('Выдача зарплаты', form, 'wide');
  const current = d.rows.find((r) => r.id === st.payoutPick);
  if (current) choose(current, true);
  if (document.activeElement) document.activeElement.blur();
}

async function history() {
  const d = await act(() => api('GET', '/api/people/payouts'));
  if (!d) return;
  if (!d.rows.some((r) => r.id === st.historyPick)) st.historyPick = null;
  const body = h('tbody', {}, d.rows.map((r) => h('tr', {'data-id': r.id, 'aria-selected': String(r.id === st.historyPick),
    onclick: () => { st.historyPick = r.id; for (const tr of body.children) tr.setAttribute('aria-selected', String(Number(tr.dataset.id) === r.id)); },
    ondblclick: () => { st.historyPick = r.id; cancelPayout(d); }},
  h('td', {}, r.when), h('td', {class: 'st-wrap'}, r.who), h('td', {class: 'num'}, r.amount), h('td', {}, r.method), h('td', {}, r.source))));
  win('История выплат', [
    h('div', {class: 'st-scroll st-pay-list'}, h('table', {class: 'table st-table'},
      h('thead', {}, h('tr', {}, h('th', {}, 'Когда'), h('th', {}, 'Кому'), h('th', {class: 'num'}, 'Сумма'), h('th', {}, 'Чем'), h('th', {}, 'Откуда'))),
      body), d.rows.length ? null : h('p', {class: 'st-none'}, 'Выплат ещё не было')),
    h('div', {class: 'st-pay-acts'},
      h('button', {type: 'button', class: 'btn lg danger', onclick: () => cancelPayout(d)}, 'Отменить выплату'),
      h('button', {type: 'button', class: 'btn lg st-push', onclick: () => closeTo(payout)}, 'Назад'))], 'wide', payout);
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
    st.back = null;
    history();
  })},
  h('p', {class: 'full st-info'}, row.question),
  h('label', {}, 'Админский PIN'), admin,
  h('div', {class: 'full'}, acts('Нет', save, history))), 'mid', history);
  admin.focus();
}

// --- Категории мастеров: с каких услуг не начислять (сохраняется сразу) ----------------
async function rolesEditor(selectId, back) {
  st.rolesBack = back || null;
  const d = await act(() => api('GET', '/api/people/roles'));
  if (!d) return;
  const ids = d.roles.map((r) => r.id);
  st.role = ids.includes(selectId) ? selectId : (ids.includes(st.role) ? st.role : (ids[0] || null));
  const card = st.role ? await act(() => api('GET', `/api/people/roles/${st.role}`)) : null;
  const list = h('div', {class: 'st-roles-list'}, d.roles.map((r) => h('button', {type: 'button',
    class: 'opt' + (r.id === st.role ? ' on' : ''), onclick: () => rolesEditor(r.id, back)},
  h('span', {class: 'st-opt-text'}, r.title), r.excluded ? h('span', {class: 'r muted'}, `без ${r.excluded}`) : null)));
  const left = h('div', {class: 'st-roles-left'}, list,
    h('button', {type: 'button', class: 'btn wide', onclick: () => roleTitle(null)}, 'Добавить'),
    h('button', {type: 'button', class: 'btn wide', disabled: !card, onclick: () => roleTitle(card)}, 'Переименовать'),
    h('button', {type: 'button', class: 'btn wide danger', disabled: !card, onclick: () => roleDelete(card)}, 'Удалить'));
  let right;
  if (!card) right = h('div', {class: 'st-roles-right'}, h('p', {class: 'muted'}, 'Добавьте категорию слева'));
  else {
    const patch = async (body) => {
      const res = await act(() => api('PATCH', `/api/people/roles/${card.id}`, body));
      rolesEditor(card.id, back);
      return res;
    };
    const flag = (text, key) => h('label', {class: 'st-check'}, h('input', {type: 'checkbox', checked: card[key],
      onchange: (e) => patch({[key]: e.target.checked})}), text);
    const boxes = [];
    const groups = card.groups.map((g) => h('div', {class: 'st-svc-group'},
      g.title ? h('div', {class: 'st-svc-title'}, g.title) : null,
      h('div', {class: 'st-svc'}, g.names.map((n) => {
        const box = h('input', {type: 'checkbox', checked: n.off, value: n.name,
          onchange: () => patch({excluded: boxes.filter((b) => b.checked).map((b) => b.value)})});
        boxes.push(box);
        return h('label', {class: 'st-check'}, box, n.name);
      }))));
    right = h('div', {class: 'st-roles-right'},
      h('b', {class: 'st-roles-cap'}, `«${card.title}»: отметьте услуги, с которых НЕ начислять`),
      flag('Может стоять на смене один (без мастера)', 'can_work_alone'),
      flag('Администратор: свой процент с выручки, работу не делит', 'is_admin'),
      h('div', {class: 'st-svc-box'}, groups, card.notes.map((t) => h('p', {class: 'muted st-small'}, t))));
  }
  win('Категории мастеров', [h('div', {class: 'st-roles'}, left, right),
    h('div', {class: 'st-pay-acts'}, h('span', {class: 'muted st-small'}, 'Правки сохраняются сразу и действуют на будущие оплаты.'),
      h('button', {type: 'button', class: 'btn lg st-push', onclick: () => { closeTo(back); }}, back ? 'Назад' : 'Закрыть'))],
  'wide', back || load);
  if (document.activeElement) document.activeElement.blur();
}
const backToRoles = () => rolesEditor(st.role, st.rolesBack);

function roleTitle(card) {
  const title = h('input', {class: 'field', maxlength: 60, value: card ? card.title : '', 'aria-label': 'Название категории'});
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, card ? 'Переименовать' : 'Добавить');
  win(card ? 'Категория' : 'Новая категория', h('form', {class: 'form', autocomplete: 'off', onsubmit: submitter(save, async () => {
    const res = card ? await act(() => api('PATCH', `/api/people/roles/${card.id}`, {title: title.value}))
      : await act(() => api('POST', '/api/people/roles', {title: title.value}));
    if (!res) return;
    st.back = null;
    rolesEditor(card ? card.id : res.id, st.rolesBack);
  })},
  h('label', {}, 'Название'), title,
  h('div', {class: 'full'}, acts('Отмена', save, backToRoles))), null, backToRoles);
  title.select();
}

async function roleDelete(card) {
  const text = `Удалить категорию «${card.title}»?` + (card.employees
    ? ` Сотрудников в ней: ${card.employees}. Им станет начисляться со всех услуг, как мастеру.` : '');
  if (await ask('Удалить категорию', text, 'Удалить', true)) {
    const res = await act(() => api('DELETE', `/api/people/roles/${card.id}`));
    if (res) { toast(res.message); st.role = null; }
  }
  backToRoles();
}

// --- Запуск ------------------------------------------------------------------------
function drawHeader() {
  drawMode(st.enabled, st.mode, (d) => { st.mode = d; drawHeader(); });
  drawNav('Сотрудники', st.mode);
}

(async function start() {
  setupModal();
  $('modalClose').addEventListener('click', closedByHand);
  $('modal').addEventListener('click', (e) => { if (e.target === $('modal')) closedByHand(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closedByHand(); });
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
  const p = st.data && st.data.employees.find((e) => e.id === st.selected);
  if (open === 'shift') $('shiftBtn').click();
  else if (open === 'count') { const f = await act(() => api('GET', '/api/people/shift/close')); if (f) countCash(f); }
  else if (open === 'salary') shiftSalary();
  else if (open === 'wash') washPosts();
  else if (open === 'payout') { st.payoutPick = st.selected; payout(); }
  else if (open === 'history') history();
  else if (open === 'remove' && p) removePerson(p);
  else if (open === 'removed') removedWindow();
  else if (open === 'roles') rolesEditor(null, null);
  else if (open === 'statement') $('statementBtn').click();
  else if (open === 'show') $('salaryForm').requestSubmit();
  else if (open === 'admin') { $('newAdmin').checked = true; adminToggled(); }
  else if (p && open) ({pin: phonePin, name: editName, role: editRole, partners: togglePartners, rate: editRate})[open](p);
  // Кто вышел, кто ушёл, «работает Nч» — обновляется само, пока на экран смотрят
  setInterval(() => { if ($('modal').hidden && !document.hidden) load(); }, 30000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && $('modal').hidden) load(); });
})();
window.addEventListener('resize', () => { clearTimeout(st.resize); st.resize = setTimeout(() => drawNav('Сотрудники', st.mode), 150); });
