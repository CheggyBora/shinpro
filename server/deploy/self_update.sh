#!/usr/bin/env bash
#
# Сервер клиента по лицензии: взять обновление с нашего сервера и поставить.
# Запускает таймер tire-selfupdate (ночью), можно и руками:
#
#     sudo bash /opt/tire-src/server/deploy/self_update.sh
#
# Сборку скачивает и проверяет служба (manage.py self-update): подпись
# нашим ключом, отпечаток файла, срок обновлений в лицензии. Дальше —
# как обычная раскатка: копия базы, зависимости, миграции, перезапуск
# (deploy/update.sh). Код, который выполняется от root, берём из
# /opt/tire-src — туда пишет только root.
set -euo pipefail

APP_DIR="/opt/tire-server"
SRC_ROOT="/opt/tire-src"
STAGE="$(mktemp -d /tmp/tire-update.XXXXXX)"
chown tire:tire "$STAGE"
trap 'rm -rf "$STAGE"' EXIT

ANSWER="$(sudo -u tire bash -c "cd '$APP_DIR' && set -a && . ./.env && set +a && ./venv/bin/python manage.py self-update --to '$STAGE'")"
echo "$ANSWER"
PACKAGE="$(echo "$ANSWER" | sed -n 's/^NEW //p' | tail -n 1)"
[ -n "$PACKAGE" ] || exit 0

echo "Ставим новую сборку сервера"
NEW="$SRC_ROOT/server.new"
rm -rf "$NEW"
mkdir -p "$NEW"
tar -xzf "$PACKAGE" -C "$NEW" --no-same-owner
[ -f "$NEW/server/CLIENT_PACKAGE.json" ] || { echo "Это не сборка для клиента" >&2; exit 1; }
rm -rf "$SRC_ROOT/server.old"
[ -d "$SRC_ROOT/server" ] && mv "$SRC_ROOT/server" "$SRC_ROOT/server.old"
mv "$NEW/server" "$SRC_ROOT/server"
rm -rf "$NEW"
chown -R root:root "$SRC_ROOT/server"

rsync -a --delete \
    --exclude '.env' --exclude 'venv' --exclude '*.db' \
    --exclude '/photos/' --exclude '/plate-models/' --exclude '/downloads/' --exclude '/shop-backups/' \
    "$SRC_ROOT/server/" "$APP_DIR/"
chown -R tire:tire "$APP_DIR"
bash "$SRC_ROOT/server/deploy/update.sh"
