#!/usr/bin/env bash
# Ежедневный бэкап базы бота: локальная копия + выгрузка в облако (rclone).
#
# Установка описана в DEPLOYMENT.md, раздел «Резервное копирование».
# Запуск вручную для проверки:  ./deploy/backup.sh
set -euo pipefail

# --- настройки (можно переопределить переменными окружения) ---
PROJECT_DIR="${PROJECT_DIR:-/home/botuser/Fitness-Trainer-Bot}"
DB_PATH="${DB_PATH:-$PROJECT_DIR/data/bot.db}"
PROFILES_DIR="${PROFILES_DIR:-$PROJECT_DIR/data/profiles}"
BACKUP_DIR="${BACKUP_DIR:-$PROJECT_DIR/backups}"
KEEP_DAYS="${KEEP_DAYS:-30}"                 # сколько дней хранить локально
RCLONE_REMOTE="${RCLONE_REMOTE:-gdrive}"     # имя remote в rclone
# путь к конфигу rclone — важно для cron, где HOME может отличаться
export RCLONE_CONFIG="${RCLONE_CONFIG:-$HOME/.config/rclone/rclone.conf}"
RCLONE_PATH="${RCLONE_PATH:-fitness-bot-backups}"
CLOUD_KEEP_DAYS="${CLOUD_KEEP_DAYS:-90}"     # сколько дней хранить в облаке

STAMP="$(date +%F_%H-%M)"
ARCHIVE="$BACKUP_DIR/bot-backup-$STAMP.tar.gz"

mkdir -p "$BACKUP_DIR"

if [ ! -f "$DB_PATH" ]; then
  echo "[backup] База не найдена: $DB_PATH" >&2
  exit 1
fi

# 1) Консистентный снимок SQLite (безопасно на работающем боте)
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

if command -v sqlite3 >/dev/null 2>&1; then
  sqlite3 "$DB_PATH" ".backup '$TMP_DIR/bot.db'"
else
  # запасной путь: sqlite3 не установлен — копируем файл вместе с WAL
  cp "$DB_PATH" "$TMP_DIR/bot.db"
  [ -f "$DB_PATH-wal" ] && cp "$DB_PATH-wal" "$TMP_DIR/" || true
  [ -f "$DB_PATH-shm" ] && cp "$DB_PATH-shm" "$TMP_DIR/" || true
fi

# 2) Профили целей рядом с базой
if [ -d "$PROFILES_DIR" ]; then
  mkdir -p "$TMP_DIR/profiles"
  cp -a "$PROFILES_DIR/." "$TMP_DIR/profiles/" 2>/dev/null || true
fi

# 3) Архив
tar -czf "$ARCHIVE" -C "$TMP_DIR" .
echo "[backup] Локальный архив: $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"

# 4) Выгрузка в облако
if command -v rclone >/dev/null 2>&1; then
  # Пробуем выгрузить напрямую: если remote не настроен, rclone сам скажет об этом.
  # (Проверку через `rclone listremotes` не делаем — она молча ломается,
  #  когда конфиг лежит в нестандартном месте или скрипт запущен из cron.)
  if rclone copy "$ARCHIVE" "${RCLONE_REMOTE}:${RCLONE_PATH}" --no-traverse; then
    echo "[backup] Выгружено в ${RCLONE_REMOTE}:${RCLONE_PATH}"
    # чистка старого в облаке
    rclone delete "${RCLONE_REMOTE}:${RCLONE_PATH}" \
      --min-age "${CLOUD_KEEP_DAYS}d" --include "bot-backup-*.tar.gz" || true
  else
    echo "[backup] Не удалось выгрузить в '${RCLONE_REMOTE}:${RCLONE_PATH}' — осталась локальная копия" >&2
    echo "[backup] Проверь: rclone lsd ${RCLONE_REMOTE}:  и  rclone config file" >&2
  fi
else
  echo "[backup] rclone не установлен — только локальная копия" >&2
fi

# 5) Чистка локальных старых копий
find "$BACKUP_DIR" -name 'bot-backup-*.tar.gz' -mtime "+$KEEP_DAYS" -delete
echo "[backup] Готово."
