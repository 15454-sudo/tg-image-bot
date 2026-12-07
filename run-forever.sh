#!/usr/bin/env bash
# Постоянный запуск бота: держит процесс живым, перезапускает после сбоя.
set -u
cd /root/tg-image-bot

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
  python3 bot.py >> "$LOG" 2>&1
  code=$?
  echo "[supervisor] bot.py завершился (exit=$code), перезапуск через 3с $(date -u '+%H:%M:%S')" >> "$LOG"
  sleep 3
done