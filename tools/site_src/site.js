// Сайт «Заезд»: знак, картинки, мини-экраны и живые данные (цены, контакты).
// Собирается tools/site_build.py в server/app/web/site/s/site.js.
(function () {
  'use strict';
  const INK = '#0e1116', Y = '#ffc61a';
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

  // Знак «Трасса-З»: буква «З» — трасса сверху, клетчатый старт, жёлтый финиш.
  // draw — трасса прорисовывается, будто по ней проехали.
  function track({draw = false, ink = INK, line = '#ffffff'} = {}) {
    const d = 'M24 25 C 40 12, 80 12, 77 35 C 75 47, 60 49, 47 50 C 61 51, 80 55, 78 70 C 76 89, 40 90, 23 76';
    let chk = '';
    for (let i = 0; i < 4; i++) for (let j = 0; j < 2; j++)
      chk += `<rect x="${13 + j * 5}" y="${15 + i * 5}" width="5" height="5" fill="${(i + j) % 2 ? ink : line}"/>`;
    return `<svg viewBox="0 0 100 100" class="${draw ? 'draw' : ''}" aria-hidden="true">
      <path class="road" pathLength="220" d="${d}" fill="none" stroke="${ink}" stroke-width="15" stroke-linecap="round" stroke-linejoin="round"/>
      <path class="lane" d="${d}" fill="none" stroke="${line}" stroke-width="1.8" stroke-dasharray="5 5" stroke-linecap="round"/>
      <g class="flag"><g transform="rotate(-28 18 25)">${chk}</g></g>
      <circle class="finish" cx="23" cy="76" r="4.2" fill="${Y}"/></svg>`;
  }

  const art = {
    car(plate = 'А 123 ВС 77') {
      return `<svg viewBox="0 0 320 200" aria-hidden="true">
        <defs><linearGradient id="zb" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3b4452"/><stop offset="1" stop-color="#1c222b"/></linearGradient>
        <linearGradient id="zg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#9fb4c8"/><stop offset="1" stop-color="#4b5d70"/></linearGradient></defs>
        <ellipse cx="160" cy="186" rx="140" ry="10" fill="#000" opacity=".18"/>
        <path d="M58 92 L86 46 Q92 36 104 36 H216 Q228 36 234 46 L262 92 Z" fill="url(#zb)"/>
        <path d="M86 88 L104 52 Q108 46 116 46 H204 Q212 46 216 52 L234 88 Z" fill="url(#zg)"/>
        <path d="M30 104 Q32 90 58 90 H262 Q288 90 290 104 L294 150 Q294 160 284 160 H36 Q26 160 26 150 Z" fill="url(#zb)"/>
        <rect x="40" y="104" width="56" height="20" rx="8" fill="#ffe08a"/><rect x="224" y="104" width="56" height="20" rx="8" fill="#ffe08a"/>
        <rect x="110" y="110" width="100" height="10" rx="4" fill="#11151b"/>
        <rect x="40" y="156" width="40" height="26" rx="6" fill="#11151b"/><rect x="240" y="156" width="40" height="26" rx="6" fill="#11151b"/>
        <rect x="104" y="132" width="112" height="24" rx="4" fill="#fff" stroke="#11151b" stroke-width="2"/>
        <text x="160" y="149.5" text-anchor="middle" font-family="JetBrains Mono, Consolas, monospace" font-weight="700" font-size="13.5" fill="#11151b">${esc(plate)}</text></svg>`;
    },
    line({w = 360, h = 120, color = INK, data = [8, 12, 10, 18, 22, 19, 28, 34, 30, 41, 38, 48]} = {}) {
      const max = Math.max(...data), step = w / (data.length - 1);
      const pts = data.map((v, i) => [i * step, h - 8 - (v / max) * (h - 24)]);
      const d = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1)).join(' ');
      const last = pts[pts.length - 1], id = 'ln' + Math.random().toString(36).slice(2, 7);
      return `<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" aria-hidden="true"><defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="${color}" stop-opacity=".25"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>
        <path d="${d} L${w} ${h} L0 ${h} Z" fill="url(#${id})"/>
        <path d="${d}" fill="none" stroke="${color}" stroke-width="2.6" stroke-linejoin="round"/>
        <circle cx="${last[0] - 4}" cy="${last[1]}" r="5" fill="${Y}" stroke="${INK}" stroke-width="2"/></svg>`;
    },
    bars({data = [21, 34, 28, 40, 37, 52, 46], color = INK, hi = Y, h = 110} = {}) {
      const max = Math.max(...data);
      return `<div style="display:flex;align-items:flex-end;gap:8px;height:${h}px">${data.map((v, i) =>
        `<i style="flex:1;height:${(v / max * 100).toFixed(0)}%;border-radius:6px 6px 3px 3px;background:${i === data.length - 2 ? hi : color};display:block"></i>`).join('')}</div>`;
    },
  };

  // Мини-экраны: как это выглядит в программе (данные — пример)
  const widgets = {
    telegram() {
      return `<div style="background:#e7eef6;color:${INK};border-radius:16px;padding:14px;font-size:13px">
        <div style="display:flex;gap:8px;align-items:center;margin-bottom:10px"><span style="width:30px;height:30px;border-radius:50%;background:${INK};display:inline-flex;align-items:center;justify-content:center;padding:5px">${track({line: INK, ink: '#fff'})}</span><b>Заезд · сводка</b></div>
        <div style="background:#fff;border-radius:14px 14px 14px 4px;padding:10px 12px;line-height:1.5;box-shadow:0 1px 1px rgba(0,0,0,.08)">
        <b>Смена закрыта · пт</b><br>Выручка: <b>48 200 ₽</b><br>Машин: 17 · средний чек 2 835 ₽<br>Наличные 21 400 · карта 26 800<br>Зарплата: 14 900 ₽</div></div>`;
    },
    calendar() {
      const days = ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс'], load = [3, 5, 4, 6, 7, 8, 2];
      return `<div style="display:grid;grid-template-columns:repeat(7,1fr);gap:6px;font-size:12px;text-align:center">
        ${days.map((d, i) => `<div><div style="color:#6b7280;margin-bottom:6px">${d}</div>${Array.from({length: 8}, (_, k) =>
          `<i style="display:block;height:11px;border-radius:3px;margin:3px 0;background:${k < load[i] ? (i === 5 ? Y : INK) : '#e9e7e0'}"></i>`).join('')}</div>`).join('')}</div>`;
    },
    stock() {
      const rows = [['Вентиль TR414', 62, INK], ['Груз адгезивный', 18, '#ef3b2d'], ['Пакет для шин', 80, INK], ['Шампунь', 35, Y]];
      return rows.map(([n, v, c]) => `<div style="margin:9px 0;font-size:13px"><div style="display:flex;justify-content:space-between"><span>${n}</span><b>${v}%</b></div>
        <div style="height:8px;border-radius:4px;background:#ecebe4;margin-top:5px"><i style="display:block;height:100%;width:${v}%;border-radius:4px;background:${c}"></i></div></div>`).join('')
        + `<div style="font-size:12px;color:#ef3b2d;margin-top:6px">● Груз адгезивный заканчивается — пора заказать</div>`;
    },
    storage() {
      return `<div style="display:flex;gap:14px;align-items:center">
        <div style="width:86px;height:86px;flex:none;border-radius:14px;background:${INK};display:grid;grid-template-columns:1fr 1fr;gap:6px;padding:10px">
        ${'<i style="border-radius:50%;background:#2b3340;border:4px solid #4b5566;display:block"></i>'.repeat(4)}</div>
        <div style="font-size:13px;line-height:1.6"><b style="font-size:16px">Комплект №248</b><br>Michelin 225/55 R17 · 4 шт<br>Стеллаж C · полка 3<br><span style="background:${Y};padding:2px 8px;border-radius:999px;font-weight:700;font-size:12px">выдача 15.04</span></div></div>`;
    },
    salary() {
      return `<div style="font-size:13px">${[['Иван', '6 200', 'наряды №12, 15, 18'], ['Пётр', '4 900', 'общий котёл'], ['Анна', '3 800', 'мойка: 6 машин']].map(([n, s, w]) =>
        `<div style="display:flex;justify-content:space-between;align-items:center;padding:9px 0;border-top:1px solid #ecebe4"><span><b>${n}</b><br><span style="color:#6b7280">${w}</span></span><b style="font-size:16px">${s} ₽</b></div>`).join('')}</div>`;
    },
    photo() {
      return `<div style="display:flex;gap:8px">${['#9fb4c8', '#c9b29a', '#a9c4a9'].map((c, i) => `<div style="flex:1;height:78px;border-radius:12px;background:linear-gradient(135deg,${c},#e8e6e0);position:relative">
        ${i === 2 ? `<span style="position:absolute;left:8px;bottom:8px;background:${INK};color:#fff;font-size:11px;padding:2px 7px;border-radius:6px">▶ 0:14</span>` : ''}</div>`).join('')}</div>
        <div style="font-size:13px;margin-top:10px;color:#374151">Клиенту ушло: «Грыжа на правом переднем — заменить? 3 200 ₽»</div>
        <div style="display:flex;gap:6px;margin-top:8px;flex-wrap:wrap"><span style="background:#dcfce7;color:#166534;font-weight:700;font-size:12px;padding:4px 10px;border-radius:999px">Согласен ✓</span><span style="background:#f3f4f6;font-size:12px;padding:4px 10px;border-radius:999px">Позвоните мне</span></div>`;
    },
    posts() {
      const rows = [['Пост 1', [[0, 30, INK], [34, 26, Y], [64, 20, INK]]], ['Пост 2', [[6, 40, INK], [50, 30, '#3b82f6']]], ['Мойка', [[0, 18, '#3b82f6'], [22, 18, '#3b82f6'], [44, 22, '#3b82f6'], [70, 16, Y]]]];
      return `<div style="font-size:12px">${rows.map(([n, bl]) => `<div style="display:flex;align-items:center;gap:8px;margin:7px 0"><b style="width:52px;flex:none">${n}</b>
        <div style="position:relative;flex:1;height:22px;background:#f1f0ea;border-radius:6px">${bl.map(([x, w, c]) => `<i style="position:absolute;left:${x}%;width:${w}%;top:3px;bottom:3px;border-radius:4px;background:${c};display:block"></i>`).join('')}</div></div>`).join('')}
        <div style="display:flex;justify-content:space-between;color:#6b7280;padding-left:60px"><span>10:00</span><span>13:00</span><span>16:00</span><span>19:00</span></div></div>`;
    },
    queue() {
      return `<div style="display:flex;gap:14px;align-items:center"><div style="width:84px;height:84px;flex:none;background:#fff;border:6px solid ${INK};border-radius:12px;background-image:repeating-linear-gradient(90deg,${INK} 0 6px,transparent 6px 12px),repeating-linear-gradient(0deg,${INK} 0 6px,transparent 6px 12px);background-blend-mode:multiply;opacity:.9"></div>
        <div style="font-size:13px;line-height:1.6"><span style="color:#6b7280">Вы в очереди</span><br><b style="font:900 30px Onest">№ 3</b><br>примерно через <b>25 мин</b></div></div>`;
    },
    review() {
      return `<div style="font-size:13px"><div style="font-size:22px;letter-spacing:3px;color:${Y}">★★★★★</div><div style="margin-top:6px;color:#374151">«Быстро переобули, пока пил кофе. Спасибо Петру!»</div><div style="color:#6b7280;margin-top:6px">Алексей · А 123 ВС 77</div></div>`;
    },
  };

  // Заполнить места на странице: <span data-logo>, <div data-w="stock"> и т. п.
  function paint(root) {
    root.querySelectorAll('[data-logo]').forEach((el) => { el.innerHTML = track({draw: el.dataset.logo === 'draw'}); });
    root.querySelectorAll('[data-w]').forEach((el) => { const f = widgets[el.dataset.w]; if (f) el.innerHTML = f(); });
    root.querySelectorAll('[data-art]').forEach((el) => {
      const [name, arg] = el.dataset.art.split(':');
      if (name === 'car') el.innerHTML = art.car(arg || undefined);
      if (name === 'line') el.innerHTML = art.line({w: +el.dataset.w2 || 268, h: +el.dataset.h || 80});
      if (name === 'bars') el.innerHTML = art.bars({h: +el.dataset.h || 80});
    });
  }

  const money = (n) => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ' ') + ' ₽';

  // Цены — с сервера: уровни и скидки меняются в дашборде владельца.
  // Переключатель: месяц / 3 месяца / полгода / год — цена в месяц со скидкой
  const WORDS = {1: 'месяц', 3: '3 месяца', 6: 'полгода', 12: 'год'};
  function prices() {
    const box = document.querySelector('[data-prices]');
    const toggle = document.querySelector('[data-period]');
    let months = 1, off = {next_shop: 30, m3: 5, m6: 10, m12: 20};
    function show() {
      const d = months === 1 ? 0 : (off['m' + months] || 0);
      document.querySelectorAll('[data-month]').forEach((el) => {
        const m = +el.dataset.month;
        el.textContent = m ? money(m * (100 - d) / 100) : '0 ₽';
      });
      document.querySelectorAll('[data-per]').forEach((el) => {
        const m = +el.closest('[data-plan]')?.querySelector('[data-month]')?.dataset.month;
        el.textContent = !m ? 'навсегда' : (months === 1 ? 'в месяц за точку'
          : `в месяц за точку при оплате за ${WORDS[months]} — ${money(m * months * (100 - d) / 100)}`);
      });
      if (toggle) toggle.querySelectorAll('button').forEach((b) => {
        const n = +b.dataset.v, p = n === 1 ? 0 : (off['m' + n] || 0);
        b.hidden = n !== 1 && !p;
        const tag = b.querySelector('i');
        if (tag) tag.textContent = p ? `−${p}%` : '';
      });
      document.querySelectorAll('[data-disc-line]').forEach((el) => {
        el.textContent = off.next_shop ? `Каждая следующая точка — минус ${off.next_shop}%.` : '';
      });
    }
    if (toggle) toggle.querySelectorAll('button').forEach((b) => b.addEventListener('click', () => {
      months = +b.dataset.v;
      toggle.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
      show();
    }));
    if (!box) return;
    fetch('/signup/state', {headers: {Accept: 'application/json'}}).then((r) => r.ok ? r.json() : null).then((data) => {
      if (!data) return;
      if (data.discounts) off = data.discounts;
      (data.plans || []).forEach((p) => {
        const card = box.querySelector(`[data-plan="${CSS.escape(p.name)}"]`);
        const sum = card && card.querySelector('[data-month]');
        if (sum) sum.dataset.month = p.price_month || 0;
      });
      show();
    }).catch(() => {});
    show();
  }

  // Контакты и реквизиты — из дашборда («Заказчики» → «Сайт»)
  function contacts() {
    const spots = document.querySelectorAll('[data-info]');
    if (!spots.length) return;
    fetch('/site/info', {headers: {Accept: 'application/json'}}).then((r) => r.ok ? r.json() : null).then((info) => {
      if (!info) return;
      const tg = (info.telegram || '').replace(/^@/, '').replace(/^https?:\/\/t\.me\//, '');
      const wa = (info.whatsapp || '').replace(/\D/g, '');
      const links = {
        phone: info.phone && `<a href="tel:${esc(info.phone.replace(/[^\d+]/g, ''))}">${esc(info.phone)}</a>`,
        telegram: tg && `<a href="https://t.me/${esc(tg)}" rel="noopener">@${esc(tg)}</a>`,
        whatsapp: wa && `<a href="https://wa.me/${esc(wa)}" rel="noopener">${esc(info.whatsapp)}</a>`,
        email: info.email && `<a href="mailto:${esc(info.email)}">${esc(info.email)}</a>`,
      };
      spots.forEach((el) => {
        const key = el.dataset.info;
        if (key === 'legal') {
          const parts = [info.legal_name, info.inn && `ИНН ${info.inn}`, info.ogrn && `${(info.inn || '').length === 12 ? 'ОГРНИП' : 'ОГРН'} ${info.ogrn}`].filter(Boolean);
          if (parts.length) el.textContent = parts.join(' · ');
          return;
        }
        if (key === 'tg-href') { if (tg) el.href = `https://t.me/${tg}`; else el.hidden = !!el.dataset.hideEmpty; return; }
        const html = links[key] || (info[key] ? esc(info[key]) : '');
        if (html) { el.innerHTML = html; el.closest('[data-row]')?.removeAttribute('hidden'); }
      });
    }).catch(() => {});
  }

  // «Войти»: адрес дашборда своей организации
  function login() {
    const form = document.querySelector('[data-login]');
    if (!form) return;
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      const raw = form.querySelector('input').value.trim().toLowerCase()
        .replace(/^https?:\/\//, '').split('/')[0];
      const base = form.dataset.login;
      let slug = raw.endsWith('.' + base) ? raw.slice(0, -base.length - 1) : raw;
      slug = slug.replace(/-admin$/, '');
      const msg = form.querySelector('[data-msg]');
      if (!/^[a-z0-9][a-z0-9-]{1,40}$/.test(slug)) { msg.textContent = 'Впишите адрес латиницей, как в письме: например, shina-msk'; return; }
      location.href = `https://${slug}-admin.${base}/d`;
    });
  }

  function nav() {
    const bar = document.querySelector('.nav');
    if (!bar) return;
    const onScroll = () => bar.classList.toggle('scrolled', window.scrollY > 8);
    window.addEventListener('scroll', onScroll, {passive: true}); onScroll();
    const burger = bar.querySelector('.burger');
    if (burger) burger.addEventListener('click', () => {
      const open = bar.classList.toggle('open');
      burger.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
  }

  // Снимок программы — нажали, открылся крупно; Esc, крестик или мимо — закрыть
  function zoom() {
    const pics = document.querySelectorAll('.shot img, .st .pic img, .bp img');
    if (!pics.length) return;
    const box = document.createElement('div');
    box.className = 'zoom';
    box.hidden = true;
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-modal', 'true');
    box.innerHTML = '<button type="button" class="zx" aria-label="Закрыть">×</button><img alt=""><p></p>';
    document.body.appendChild(box);
    const big = box.querySelector('img'), cap = box.querySelector('p'), close = box.querySelector('.zx');
    let back = null;
    const hide = () => { box.hidden = true; document.body.classList.remove('zooming'); if (back) back.focus(); };
    pics.forEach((img) => {
      img.tabIndex = 0;
      img.setAttribute('role', 'button');
      img.title = 'Открыть крупно';
      const show = () => {
        back = img;
        big.src = img.currentSrc || img.src;
        big.alt = img.alt;
        const st = img.closest('.st, .bs');
        cap.textContent = st ? (st.querySelector('b')?.textContent || '') : img.alt;
        box.hidden = false;
        document.body.classList.add('zooming');
        close.focus();
      };
      img.addEventListener('click', show);
      img.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); show(); } });
    });
    box.addEventListener('click', (e) => { if (e.target !== big) hide(); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !box.hidden) hide(); });
  }

  window.Zaezd = {track, art, widgets, paint};
  document.addEventListener('DOMContentLoaded', () => { paint(document); nav(); prices(); contacts(); login(); zoom(); });
})();
