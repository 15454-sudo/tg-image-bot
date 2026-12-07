#!/usr/bin/env bash
# Постоянный запуск бота: держит процесс живым, перезапускает после сбоя.
# Защита от двойного запуска — через flock (один супервизор на сервер).
set -u
cd /root/tg-image-bot

exec 9>/root/tg-image-bot/.supervisor.lock
if ! flock -n 9; then
  echo "supervisor уже запущен — второй экземпляр не нужен" >&2
  exit 1
fi

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

export RUN_SECONDS=100000000
export PYTHONUNBUFFERED=1
LOG=/root/tg-image-bot/bot.log

echo "[supervisor] запуск $(date -u '+%Y-%m-%dT%H:%M:%SZ')" >> "$LOG"
while true; do
  # 9>&- — не передаём дочернему процессу fd блокировки flock
  python3 bot.py 9>&- >> "$LOG" 2>&1
  code=$?
  echo "[supervisor] bot.py завершился (exit=$code), перезапуск через 3с $(date -u '+%H:%M:%S')" >> "$LOG"
  sleep 3
done