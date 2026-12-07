#!/usr/bin/env bash
# Идемпотентно поднимает супервизор бота.
# Запускать можно сколько угодно раз: лишние экземпляры сами выходят
# благодаря flock в run-forever.sh.
setsid nohup bash /root/tg-image-bot/run-forever.sh >/dev/null 2>&1 &