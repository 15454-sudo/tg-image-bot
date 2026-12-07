# Telegram-бот генерации изображений (Cloudflare Workers AI)

Бот принимает текст в Telegram и присылает сгенерированную картинку.
Генерация — на [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/),
хостинг — **GitHub Actions** (бесплатно, отдельный сервер не нужен).

```
Telegram  ──getUpdates──►  GitHub Actions (bot.py)  ──REST──►  Cloudflare Workers AI
```

---

## 1. Что нужно получить (3 секрета)

### 1.1 Токен Telegram-бота
1. Откройте в Telegram **@BotFather** → `/newbot`.
2. Задайте имя и username (должен заканчиваться на `bot`).
3. Скопируйте токен вида `123456789:AA...` → это `TELEGRAM_BOT_TOKEN`.

### 1.2 Аккаунт Cloudflare + Account ID + API-токен
> Аккаунт создаётся вручную: нужна почта и подтверждение. Автоматически
> зарегистрировать его нельзя (капча + подтверждение e-mail).

1. Регистрация: <https://dash.cloudflare.com/sign-up> (бесплатно, карта не нужна).
2. Подтвердите e-mail из письма.
3. Откройте **Workers AI**: <https://dash.cloudflare.com/?to=/:account/ai/workers-ai>
4. Нажмите **Use REST API**.
5. **Get Account ID** → скопируйте значение → это `CLOUDFLARE_ACCOUNT_ID`.
6. **Create a Workers AI API Token** → **Create API Token** → **Copy**
   → это `CLOUDFLARE_API_TOKEN` (права `Workers AI — Read` и `Edit`).

Бесплатный лимит: **10 000 нейронов в сутки** (сброс в 00:00 UTC).
На `flux-2-klein-4b` это ≈ 80 картинок/правок в сутки; на `flux-1-schnell`
больше (~170–230), но она не умеет редактировать. Сверху — $0.011 за 1000
нейронов на платном плане Workers ($5/мес), там же остаётся бесплатный
10 000/день. Подробная таблица — в `MODELS.md`.

---

## Бэкенды

Бот умеет работать через два источника, переключение автоматическое:

| `PROVIDER` | Что нужно | Что даёт |
|---|---|---|
| `cloudflare` | `CLOUDFLARE_ACCOUNT_ID` + `CLOUDFLARE_API_TOKEN` | Workers AI, модель из `IMAGE_MODEL` (по умолчанию `flux-2-klein-4b`), 10 000 нейронов/сутки бесплатно |
| `pollinations` | ничего (без ключей и регистрации) | Бесплатная генерация через `image.pollinations.ai`, модель flux |

Логика: если `PROVIDER` не задан, бот сам выбирает `cloudflare` при наличии
ключей, иначе `pollinations`. То есть можно запустить сразу, а ключи Cloudflare
добавить позже — бот переключится сам.

## 2. Запуск на GitHub Actions

1. Загрузите проект в репозиторий GitHub.
2. **Settings → Secrets and variables → Actions → Secrets** — добавьте:
   - `TELEGRAM_BOT_TOKEN`
   - `CLOUDFLARE_ACCOUNT_ID`
   - `CLOUDFLARE_API_TOKEN`
3. Вкладка **Variables** (необязательно):
   - `IMAGE_MODEL` — ID модели (см. `MODELS.md`). По умолчанию
     `@cf/black-forest-labs/flux-2-klein-4b`.
   - `EDIT_MODEL` — модель для редактирования присланных фото
     (по умолчанию совпадает с `IMAGE_MODEL`).
   - `ALLOWED_USERS` — ID пользователей через запятую (ограничить доступ).
     Свой ID узнать у **@userinfobot**.
4. Вкладка **Actions** → workflow `tg-image-bot` → **Enable workflow**.
5. Нажмите **Run workflow** для проверки. Дальше бот сам просыпается
   каждые 5 минут и обрабатывает новые сообщения.

> ⚙️ **Где работает бот.** Постоянный процесс на сервере: супервизор
> `run-forever.sh` держит `bot.py` живым и перезапускает его при сбое
> (`flock` не даёт запустить второй экземпляр). Ответ приходит за ~5–15 секунд.
> GitHub-репозиторий хранит исходники и умеет запускать бота вручную
> (`Actions → Run workflow`), но как always-on сервер GitHub Actions не
> используется: его cron ненадёжен и может не запускаться вовсе.

> 💡 **Репозиторий должен быть публичным.** У приватных репозиториев
> GitHub даёт 2 000 минут Actions в месяц, а этот бот при работе каждые
> 5 минут съедает ~39 000 минут/мес. В **публичном** репозитории минуты
> Actions бесплатны и безлимитны; секреты при этом остаются скрытыми.
>
> GitHub отключает расписание у «неактивных» репозиториев через 60 дней без
> коммитов — просто зайдите и включите workflow снова.

---

## 3. Альтернатива: обычный сервер / VPS (мгновенные ответы)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

export TELEGRAM_BOT_TOKEN="..."
export CLOUDFLARE_ACCOUNT_ID="..."
export CLOUDFLARE_API_TOKEN="..."
export IMAGE_MODEL="@cf/black-forest-labs/flux-2-klein-4b"
export RUN_SECONDS="100000000"   # фактически «работать всегда»
python bot.py
```

Для автозапуска — systemd-юнит:

```ini
[Unit]
Description=TG Image Bot
After=network-online.target

[Service]
WorkingDirectory=/opt/tg-image-bot
EnvironmentFile=/opt/tg-image-bot/.env
ExecStart=/opt/tg-image-bot/.venv/bin/python /opt/tg-image-bot/bot.py
Restart=always

[Install]
WantedBy=multi-user.target
```

---

## 4. Команды бота
- текст → генерация картинки;
- **фото (можно с подписью-промптом) → редактирование** через FLUX.2
  (`input_image_0`, до 4 картинок, каждая < 512×512; бот сам берёт
  уменьшенную версию из Telegram);
- `/start`, `/help` — справка;
- `/model` — текущие модели.

## 5. Частые проблемы
- **`409 Conflict: terminated by other getUpdates`** — запущено два экземпляра.
  Держите один (workflow уже защищён `concurrency`).
- **`403` / `3040 Out of Capacity`** — модель временно перегружена, повторите.
- **`401` от Cloudflare** — неверный/просроченный API-токен.
- **Не приходят сообщения** — проверьте, что workflow включён и секреты заданы,
  и что не установлен webhook (`deleteWebhook` бот делает сам).