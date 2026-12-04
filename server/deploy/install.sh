#!/usr/bin/env bash
#
# Развернуть сервер на чистой Ubuntu 22.04/24.04.
#
#     sudo bash deploy/install.sh shinomontazh.ru
#
# Что делает: ставит PostgreSQL и Python, заводит базу и пользователя,
# создаёт .env со свежими ключами, поднимает службу, настраивает nginx
# с бесплатным сертификатом и ежедневные копии базы.
#
# Запускать можно повторно: уже сделанное пропускается, пароли и ключи
# не перегенерируются. Это важно — иначе повторный запуск разлогинил бы
# всех и оборвал обмен с цехом.
set -euo pipefail

# Два адреса: кабинет клиента и дашборд. Второй можно не указывать —
# тогда дашборд живёт на том же адресе, по пути /d
DOMAIN="${1:-}"
ADMIN_DOMAIN="${2:-}"
EMAIL="${3:-}"

APP_USER="tire"
APP_DIR="/opt/tire-server"
DB_NAME="tire"
DB_USER="tire"

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[31mОшибка: %s\033[0m\n' "$*" >&2; exit 1; }

USAGE="sudo bash deploy/install.sh lk.домен.ру admin.домен.ру почта@домен.ру"

[ "$(id -u)" -eq 0 ] || fail "Запускать от root: $USAGE"
[ -n "$DOMAIN" ] || fail "Не указан адрес кабинета: $USAGE"

# Один адрес на двоих — разрешаем, но говорим вслух: ссылку на дашборд
# тогда видно оттуда же, откуда записываются клиенты
if [ -z "$ADMIN_DOMAIN" ]; then
    ADMIN_DOMAIN="$DOMAIN"
    echo "Адрес дашборда не указан — он будет на $DOMAIN/d"
fi

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Сборка «сервер для клиента» (лицензия, единоразовая покупка): код в
# собранном виде под ту же версию Python, что у нас, — проверяем сразу
CLIENT_PACKAGE=""
if [ -f "$SOURCE_DIR/CLIENT_PACKAGE.json" ]; then
    CLIENT_PACKAGE=1
    NEED_PY="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["python"])' "$SOURCE_DIR/CLIENT_PACKAGE.json")"
    HAVE_PY="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
    [ "$NEED_PY" = "$HAVE_PY" ] || fail "Сборка для Python $NEED_PY, а здесь $HAVE_PY. Нужна Ubuntu 24.04"
    CENTRAL_URL="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("central_url",""))' "$SOURCE_DIR/CLIENT_PACKAGE.json")"
fi

say "Ставим пакеты"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq \
    python3 python3-venv python3-dev build-essential \
    postgresql postgresql-contrib libpq-dev \
    nginx certbot python3-certbot-nginx \
    ufw rsync

say "Заводим пользователя $APP_USER"
id -u "$APP_USER" >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin "$APP_USER"

say "Копируем код в $APP_DIR"
mkdir -p "$APP_DIR"
rsync -a --delete \
    --exclude '.git' --exclude '__pycache__' --exclude '*.db' \
    --exclude '.env' --exclude 'venv' \
    --exclude '/photos/' --exclude '/plate-models/' --exclude '/downloads/' --exclude '/shop-backups/' \
    "$SOURCE_DIR"/ "$APP_DIR"/
chown -R "$APP_USER:$APP_USER" "$APP_DIR"

say "Готовим окружение Python"
if [ ! -d "$APP_DIR/venv" ]; then
    python3 -m venv "$APP_DIR/venv"
fi
"$APP_DIR/venv/bin/pip" install --quiet --upgrade pip
"$APP_DIR/venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"
chown -R "$APP_USER:$APP_USER" "$APP_DIR/venv"

say "База данных"
systemctl enable --now postgresql

if sudo -u postgres psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='$DB_USER'" | grep -q 1; then
    echo "Пользователь базы уже есть — пароль не трогаем"
    DB_PASSWORD=""
else
    DB_PASSWORD="$(head -c 32 /dev/urandom | base64 | tr -d '/+=' | head -c 24)"
    sudo -u postgres psql -qc "CREATE USER $DB_USER WITH PASSWORD '$DB_PASSWORD';"
fi

sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='$DB_NAME'" | grep -q 1 \
    || sudo -u postgres createdb -O "$DB_USER" "$DB_NAME"

say "Настройки в $APP_DIR/.env"
if [ -f "$APP_DIR/.env" ]; then
    echo "Файл уже есть — ключи и пароли оставляем как были"
else
    [ -n "$DB_PASSWORD" ] || fail "Пользователь базы есть, а .env нет: впишите SERVER_DATABASE_URL вручную"

    SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"

    # Ключи для уведомлений в браузере. Генерируются один раз: смена
    # ключей отпишет всех, кто успел подписаться на старые
    PUSH_PUBLIC=""
    PUSH_PRIVATE=""
    if PUSH_KEYS="$(cd "$APP_DIR" && ./venv/bin/python -c \
        'from app.services.webpush import generate_keys
public, private = generate_keys()
print(public)
print(private)' 2>/dev/null)"; then
        PUSH_PUBLIC="$(echo "$PUSH_KEYS" | sed -n 1p)"
        PUSH_PRIVATE="$(echo "$PUSH_KEYS" | sed -n 2p)"
    else
        echo "Ключи для уведомлений в браузере не вышли — допишите потом:"
        echo "    manage.py push-keys"
    fi

    cat > "$APP_DIR/.env" <<ENV
# Создано deploy/install.sh $(date '+%d.%m.%Y %H:%M')
SERVER_DATABASE_URL=postgresql+psycopg2://$DB_USER:$DB_PASSWORD@localhost:5432/$DB_NAME
SERVER_SECRET_KEY=$SECRET_KEY

# Владелец дашборда: впишите свой номер и перезапустите службу
SERVER_OWNER_PHONE=
SERVER_OWNER_NAME=

# Коды входа. Пока провайдер не подключён, код пишется в журнал сервера
SERVER_SMS_PROVIDER=log
SERVER_SMS_API_KEY=
SERVER_SMS_SENDER=

# Уведомления в браузере: ключи этого сервера. Не меняйте — смена
# отпишет всех, кто уже подписался
SERVER_PUSH_PUBLIC_KEY=$PUSH_PUBLIC
SERVER_PUSH_PRIVATE_KEY=$PUSH_PRIVATE
SERVER_PUSH_CONTACT=mailto:${EMAIL:-admin@$DOMAIN}

SERVER_SHOP_NAME=Шиномонтаж
SERVER_CORS_ORIGINS=https://$DOMAIN,https://$ADMIN_DOMAIN

# Оплата пользования: выключена, пока заказчик один
SERVER_BILLING_ENFORCE=0
ENV
    if [ -n "$CLIENT_PACKAGE" ]; then
        cat >> "$APP_DIR/.env" <<ENV

# Сервер по лицензии: файл лицензии ставит manage.py license-install,
# обновления — с нашего сервера (tire-selfupdate, ночью)
SERVER_LICENSE_FILE=$APP_DIR/downloads/license.json
SERVER_CENTRAL_URL=$CENTRAL_URL
ENV
    fi
    chmod 600 "$APP_DIR/.env"
    chown "$APP_USER:$APP_USER" "$APP_DIR/.env"
fi

say "Миграции базы"
sudo -u "$APP_USER" bash -c "cd '$APP_DIR' && set -a && . ./.env && set +a && ./venv/bin/alembic upgrade head"

# Папку копий заводим до запуска службы, а не после: systemd с
# ProtectSystem=strict проверяет пути при старте, и отсутствующая
# папка роняет службу ещё до первой строки кода
mkdir -p /var/backups/tire
chown "$APP_USER:$APP_USER" /var/backups/tire

say "Служба"
install -m 644 "$APP_DIR/deploy/tire-server.service" /etc/systemd/system/tire-server.service
systemctl daemon-reload
systemctl enable --now tire-server
sleep 2
systemctl is-active --quiet tire-server || fail "Служба не поднялась: journalctl -u tire-server -n 50"

say "nginx и сертификат"

# На сервере может уже работать чужой сайт. Свой добавляем, чужие не
# трогаем: уронить работающий сайт ради установки — худшее, что может
# сделать скрипт установки
OTHERS="$(find /etc/nginx/sites-enabled -mindepth 1 -not -name tire-server -not -name default 2>/dev/null | wc -l)"

if [ "$OTHERS" -gt 0 ]; then
    echo "На сервере уже есть сайты ($OTHERS шт.) — их не трогаем"
fi

sed -e "s/ДОМЕН_ЛК/$DOMAIN/g" -e "s/ДОМЕН_АДМИН/$ADMIN_DOMAIN/g" "$APP_DIR/deploy/nginx.conf" > /etc/nginx/sites-available/tire-server
ln -sf /etc/nginx/sites-available/tire-server /etc/nginx/sites-enabled/tire-server

# Заглушку nginx убираем, только если кроме нас сайтов нет. Там, где
# есть, она может оказаться не заглушкой, а чьим-то рабочим сайтом
if [ "$OTHERS" -eq 0 ]; then
    rm -f /etc/nginx/sites-enabled/default
fi

# Если наш файл ломает разбор, снимаем его и останавливаемся, а не
# оставляем сервер в состоянии, когда nginx больше не перезапустится
if ! nginx -t; then
    rm -f /etc/nginx/sites-enabled/tire-server
    fail "Настройка nginx не прошла проверку. Наш файл убран, остальное не тронуто"
fi

systemctl reload nginx

# Сертификат один на оба имени: certbot допишет блоки для 443 порта и
# перенаправление с http в обоих местах
CERT_NAMES="-d $DOMAIN"
if [ "$ADMIN_DOMAIN" != "$DOMAIN" ]; then
    CERT_NAMES="$CERT_NAMES -d $ADMIN_DOMAIN"
fi

if [ -n "$EMAIL" ]; then
    certbot --nginx $CERT_NAMES --non-interactive --agree-tos -m "$EMAIL" --redirect || \
        echo "Сертификат не выпустился — проверьте, что оба имени смотрят на этот сервер, и запустите certbot вручную"
else
    echo "Почта не указана — сертификат выпустите сами:"
    echo "    certbot --nginx $CERT_NAMES"
fi

# Кабинет открывается с телефона и просит разрешение на уведомления.
# Без HTTPS браузер не даст ни того, ни другого, поэтому про отсутствие
# сертификата надо сказать громко, а не строкой в середине вывода
if [ ! -f "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" ]; then
    NO_TLS=1
fi

say "Копии базы"
install -m 755 "$APP_DIR/deploy/backup.sh" /usr/local/bin/tire-backup
install -m 644 "$APP_DIR/deploy/tire-backup.service" /etc/systemd/system/tire-backup.service
install -m 644 "$APP_DIR/deploy/tire-backup.timer" /etc/systemd/system/tire-backup.timer
mkdir -p /var/backups/tire
chown "$APP_USER:$APP_USER" /var/backups/tire
systemctl daemon-reload
systemctl enable --now tire-backup.timer

say "Напоминания клиентам"
install -m 644 "$APP_DIR/deploy/tire-notify.service" /etc/systemd/system/tire-notify.service
install -m 644 "$APP_DIR/deploy/tire-notify.timer" /etc/systemd/system/tire-notify.timer
systemctl daemon-reload
systemctl enable --now tire-notify.timer

if [ -n "$CLIENT_PACKAGE" ]; then
    say "Обновления с нашего сервера"
    # Код для root — в /opt/tire-src (пишет только root), как при раскатке
    mkdir -p /opt/tire-src
    rm -rf /opt/tire-src/server
    cp -a "$SOURCE_DIR" /opt/tire-src/server
    chown -R root:root /opt/tire-src/server
    install -m 644 "$APP_DIR/deploy/tire-selfupdate.service" /etc/systemd/system/tire-selfupdate.service
    install -m 644 "$APP_DIR/deploy/tire-selfupdate.timer" /etc/systemd/system/tire-selfupdate.timer
    systemctl daemon-reload
    systemctl enable --now tire-selfupdate.timer
    echo "Ключ этого сервера для лицензии:"
    sudo -u "$APP_USER" bash -c "cd '$APP_DIR' && set -a && . ./.env && set +a && ./venv/bin/python manage.py plan-key"
fi

say "Сеть"
ufw allow OpenSSH >/dev/null 2>&1 || true
ufw allow 'Nginx Full' >/dev/null 2>&1 || true

# Включаем межсетевой экран только там, где он и так включён. Включить
# его самим на чужом работающем сервере — верный способ отрезать
# администратора от SSH, если тот сидит на нестандартном порту
if ufw status 2>/dev/null | grep -q 'Status: active'; then
    echo "Правила добавлены"
else
    echo "Межсетевой экран выключен — не трогаем. Включите, когда убедитесь,"
    echo "что SSH в правилах есть:  ufw enable"
fi

say "Готово"

if [ -n "${NO_TLS:-}" ]; then
    printf '\n\033[31m%s\033[0m\n' "ВНИМАНИЕ: сертификата нет, сайт работает по http."
    echo "Кабинет без HTTPS работать не будет: браузер не даст ни уведомлений,"
    echo "ни установки на экран. Выпустите сертификат:"
    echo "    certbot --nginx $CERT_NAMES"
fi

cat <<DONE

Кабинет клиента:  https://$DOMAIN
Дашборд:          https://$ADMIN_DOMAIN

Ссылку на кабинет ставьте кнопкой «Записаться» на сайте. Адрес дашборда
клиентам не нужен — с кабинета он не виден.

Что осталось сделать руками:

1. Заведите шиномонтаж и получите ключ обмена:
       cd $APP_DIR && sudo -u $APP_USER ./venv/bin/python manage.py \\
           add-account "Шиномонтаж «РИФ»"

   Ключ показывается один раз — впишите его в программе цеха:
   Настройки → Обмен с сервером. Адрес там — https://$ADMIN_DOMAIN

2. Теперь впишите свой номер в $APP_DIR/.env (SERVER_OWNER_PHONE) и
   перезапустите службу:
       systemctl restart tire-server

   Порядок важен: владелец заводится внутри шиномонтажа. Если завести
   его раньше, учётка повиснет ни на чём — вход пройдёт, а в дашборде
   не будет видно ничего

3. Подключите бота для напоминаний клиентам (токен у @BotFather):
       cd $APP_DIR && sudo -u $APP_USER ./venv/bin/python manage.py \\
           bot ИМЯ-ЗАКАЗЧИКА ТОКЕН --url https://$DOMAIN

   Без бота всё работает, просто клиентам не уходят напоминания.

4. Проверьте готовность:
       cd $APP_DIR && sudo -u $APP_USER ./venv/bin/python manage.py check

Полезное:
    journalctl -u tire-server -f          журнал сервера
    systemctl restart tire-server         перезапуск
    bash $APP_DIR/deploy/update.sh        обновление после правок
DONE
