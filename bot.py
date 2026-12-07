#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Telegram-бот генерации изображений на Cloudflare Workers AI.

Без внешних зависимостей — только стандартная библиотека Python 3.9+.
Работает:
  1) на GitHub Actions (по расписанию, короткими сессиями long-polling);
  2) на обычном сервере/VPS (постоянный процесс).

Обязательные переменные окружения:
  TELEGRAM_BOT_TOKEN       — токен от @BotFather
  CLOUDFLARE_ACCOUNT_ID    — Account ID из панели Cloudflare
  CLOUDFLARE_API_TOKEN     — API-токен с правами Workers AI

Необязательные:
  IMAGE_MODEL    — ID модели (по умолчанию @cf/black-forest-labs/flux-1-schnell)
  ALLOWED_USERS  — Telegram user id через запятую; пусто = доступ всем
  RUN_SECONDS    — сколько секунд работать за один запуск (по умолчанию 270)
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import random
import sys
import time
import pathlib
import urllib.error
import urllib.parse
import urllib.request
import uuid

# ---------------------------------------------------------------- настройки
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CF_ACCOUNT = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
CF_TOKEN = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
DEFAULT_MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
MODEL = os.environ.get("IMAGE_MODEL", "").strip() or DEFAULT_MODEL
# Модель для редактирования присланных фото (по умолчанию — та же FLUX.2)
EDIT_MODEL = os.environ.get("EDIT_MODEL", "").strip() or MODEL
# Бэкенд: cloudflare (нужны ключи) или pollinations (бесплатно, без ключей).
# Если PROVIDER не задан — выбираем автоматически.
PROVIDER = os.environ.get("PROVIDER", "").strip().lower()
if PROVIDER not in {"cloudflare", "pollinations"}:
    PROVIDER = "cloudflare" if (CF_ACCOUNT and CF_TOKEN) else "pollinations"
BACKEND_LABEL = (
    f"{MODEL}" if PROVIDER == "cloudflare" else "pollinations (flux, без ключей)"
)
ALLOWED_USERS = {
    int(x) for x in os.environ.get("ALLOWED_USERS", "").replace(";", ",").split(",")
    if x.strip().lstrip("-").isdigit()
}
RUN_SECONDS = int(os.environ.get("RUN_SECONDS") or "270")

TG_API = f"https://api.telegram.org/bot{TG_TOKEN}"
CF_API = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT}/ai/run/{MODEL}"

STATE_DIR = pathlib.Path(".state")
STATE_FILE = STATE_DIR / "offset.json"

HELP_TEXT = (
    "🖼 *Бот генерации изображений*\n\n"
    "• Отправь текст — нарисую картинку.\n"
    "• Отправь фото (можно с подписью) — отредактирую его.\n\n"
    "Генерация: `{model}`\n"
    "Редактирование: `{edit}`\n\n"
    "Команды:\n"
    "/start — помощь\n"
    "/model — модели\n"
    "/help — эта справка\n\n"
    "Совет: чем подробнее промпт (стиль, свет, детали), тем лучше результат."
)


# ---------------------------------------------------------------- HTTP (stdlib)
def _request(url: str, data: bytes | None = None, headers: dict | None = None,
             timeout: int = 60, attempts: int = 3) -> tuple[int, dict, bytes]:
    """HTTP-запрос с повторами при обрыве соединения (IncompleteRead и т.п.)."""
    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(
            url,
            data=data,
            headers=headers or {},
            method="POST" if data is not None else "GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
                return resp.status, dict(resp.headers), body
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read()
            except Exception:  # noqa: BLE001
                body = b""
            return exc.code, dict(exc.headers or {}), body
        except (http.client.HTTPException, urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            print(f"[http] попытка {attempt}/{attempts}: {exc}", file=sys.stderr, flush=True)
            if attempt < attempts:
                time.sleep(1.0 * attempt)
                continue
            raise
    raise last_exc or RuntimeError("HTTP request failed")


def _multipart(fields: dict, files: dict) -> tuple[bytes, str]:
    """fields: {name: str}; files: {name: (filename, bytes, content_type)}."""
    boundary = "----tgbot" + uuid.uuid4().hex
    out = bytearray()
    for key, val in fields.items():
        out += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'
            f"{val}\r\n"
        ).encode()
    for key, (filename, data, ctype) in files.items():
        out += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; '
            f'filename="{filename}"\r\nContent-Type: {ctype}\r\n\r\n'
        ).encode()
        out += data + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={boundary}"


# ---------------------------------------------------------------- состояние
def load_offset() -> int:
    try:
        return int(json.loads(STATE_FILE.read_text())["offset"])
    except Exception:
        return 0


def save_offset(offset: int) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps({"offset": offset}))
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] не удалось сохранить offset: {exc}", file=sys.stderr)


# ---------------------------------------------------------------- Telegram
def tg(method: str, payload: dict, timeout: int = 60, attempts: int = 3) -> dict:
    body = json.dumps(payload).encode()
    _, _, raw = _request(
        f"{TG_API}/{method}", body,
        {"Content-Type": "application/json"}, timeout, attempts,
    )
    try:
        data = json.loads(raw)
    except ValueError:
        data = {"ok": False, "description": raw[:300].decode("utf-8", "replace")}
    if not data.get("ok"):
        print(f"[tg] {method} -> {data}", file=sys.stderr)
    return data


def send_text(chat_id: int, text: str) -> None:
    tg("sendMessage", {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "Markdown",
        "disable_web_page_preview": True,
    })


def send_photo(chat_id: int, image: bytes, caption: str) -> None:
    if image[:3] == b"\xff\xd8\xff":
        name, mime = "image.jpg", "image/jpeg"
    elif image[:8] == b"\x89PNG\r\n\x1a\n":
        name, mime = "image.png", "image/png"
    else:
        name, mime = "image.jpg", "image/jpeg"
    body, ctype = _multipart(
        {"chat_id": str(chat_id), "caption": caption[:1024]},
        {"photo": (name, image, mime)},
    )
    _, _, raw = _request(f"{TG_API}/sendPhoto", body, {"Content-Type": ctype}, 120)
    try:
        data = json.loads(raw)
    except ValueError:
        data = {"ok": False, "description": raw[:300].decode("utf-8", "replace")}
    if not data.get("ok"):
        print(f"[tg] sendPhoto -> {data}", file=sys.stderr)


# ---------------------------------------------------------------- Cloudflare
def _is_flux2(model: str) -> bool:
    return "/flux-2" in model


def generate(prompt: str, image: bytes | None = None) -> bytes:
    """Возвращает байты изображения. Бросает RuntimeError при ошибке API."""
    if image is not None:
        if PROVIDER != "cloudflare":
            raise RuntimeError("Редактирование фото доступно только через Cloudflare")
        return _generate_cloudflare(prompt, image)
    if PROVIDER == "pollinations":
        return _generate_pollinations(prompt)
    return _generate_cloudflare(prompt)


def _generate_pollinations(prompt: str) -> bytes:
    seed = random.randint(0, 2**31 - 1)
    query = urllib.parse.urlencode({
        "width": 1024, "height": 1024, "nologo": "true",
        "seed": seed, "model": "flux",
    })
    url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt) + "?" + query
    status, _, body = _request(url, None, {"User-Agent": "tg-image-bot"}, 180)
    if status >= 400:
        raise RuntimeError(f"Pollinations HTTP {status}: {body[:300].decode('utf-8', 'replace')}")
    if not body:
        raise RuntimeError("Pollinations вернул пустой ответ")
    return body


def _generate_cloudflare(prompt: str, image: bytes | None = None) -> bytes:
    model = EDIT_MODEL if image is not None else MODEL
    api = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT}/ai/run/{model}"
    headers = {"Authorization": f"Bearer {CF_TOKEN}"}
    seed = random.randint(0, 2**31 - 1)

    def call(include_seed: bool) -> tuple[int, dict, bytes]:
        h = dict(headers)
        if _is_flux2(model) or image is not None:
            # FLUX.2 принимает multipart/form-data (и картинку для редактирования)
            fields = {"prompt": prompt}
            if include_seed:
                fields["seed"] = str(seed)
            files = {}
            if image is not None:
                files["input_image_0"] = ("input.jpg", image, "image/jpeg")
            body, ctype = _multipart(fields, files)
            h["Content-Type"] = ctype
            return _request(api, body, h, 180)
        payload: dict = {"prompt": prompt}
        if "flux-1-schnell" in model:
            payload["steps"] = 4
        if include_seed:
            payload["seed"] = seed
        h["Content-Type"] = "application/json"
        return _request(api, json.dumps(payload).encode(), h, 180)

    status, resp_headers, resp = call(True)
    # Некоторые модели не поддерживают seed — повторяем без него
    if status == 400 and b"seed" in resp and b"not allowed" in resp:
        status, resp_headers, resp = call(False)

    return _parse_image_response(status, resp_headers, resp)


def _parse_image_response(status: int, resp_headers: dict, resp: bytes) -> bytes:
    if status >= 400:
        raise RuntimeError(f"Cloudflare HTTP {status}: {resp[:400].decode('utf-8', 'replace')}")

    ctype = next((v for k, v in resp_headers.items() if k.lower() == "content-type"), "")
    if "application/json" in ctype:
        data = json.loads(resp)
        if not data.get("success", True):
            raise RuntimeError(f"Cloudflare error: {json.dumps(data.get('errors'))[:400]}")
        result = data.get("result", data)
        b64 = result.get("image") if isinstance(result, dict) else None
        if not b64:
            raise RuntimeError(f"Неожиданный ответ API: {str(result)[:300]}")
        return base64.b64decode(b64)

    return resp


# ---------------------------------------------------------------- Telegram-файлы
def _pick_image_file_id(msg: dict) -> str | None:
    """Берём вариант фото не больше 512px (требование FLUX.2 для input_image)."""
    photos = msg.get("photo") or []
    if photos:
        fits = [p for p in photos if (p.get("width") or 0) <= 512]
        pick = (
            max(fits, key=lambda p: p.get("width") or 0)
            if fits
            else min(photos, key=lambda p: p.get("width") or 0)
        )
        return pick.get("file_id")
    doc = msg.get("document") or {}
    mime = doc.get("mime_type") or ""
    if mime.startswith("image/") and (doc.get("file_size") or 0) <= 512 * 1024:
        return doc.get("file_id")
    return None


def _tg_file_bytes(file_id: str) -> bytes:
    data = tg("getFile", {"file_id": file_id})
    path = (data.get("result") or {}).get("file_path")
    if not path:
        raise RuntimeError("Telegram не отдал файл (getFile)")
    status, _, body = _request(
        f"https://api.telegram.org/file/bot{TG_TOKEN}/{path}", None, {}, 120
    )
    if status >= 400 or not body:
        raise RuntimeError(f"Не удалось скачать файл из Telegram (HTTP {status})")
    return body


def _friendly_error(exc: Exception) -> str:
    text = str(exc)
    low = text.lower()
    if "incompleteread" in low or "connection" in low or "timed out" in low or "eof" in low:
        return "Сервер оборвал соединение при передаче картинки. Попробуйте ещё раз — обычно помогает."
    return text[:800]


# ---------------------------------------------------------------- обработка
def handle_message(msg: dict) -> None:
    chat = msg.get("chat", {})
    chat_id = chat.get("id")
    user_id = (msg.get("from") or {}).get("id")
    text = (msg.get("text") or "").strip()
    caption = (msg.get("caption") or "").strip()
    file_id = _pick_image_file_id(msg)

    if not chat_id or (not text and not file_id):
        return

    if ALLOWED_USERS and user_id not in ALLOWED_USERS:
        send_text(chat_id, "⛔ У вас нет доступа к этому боту.")
        return

    print(
        f"[msg] chat={chat_id} user={user_id} text={text[:60]!r} photo={bool(file_id)}",
        flush=True,
    )

    if text:
        low = text.lower()
        if low.startswith("/start") or low.startswith("/help") or low in {"start", "помощь"}:
            send_text(chat_id, HELP_TEXT.format(model=MODEL, edit=EDIT_MODEL))
            return
        if low.startswith("/model"):
            send_text(
                chat_id,
                f"Бэкенд: `{PROVIDER}`\n"
                f"Генерация: `{MODEL}`\n"
                f"Редактирование: `{EDIT_MODEL}`",
            )
            return

    # --- редактирование присланного фото
    if file_id:
        prompt = text or caption or "улучши это изображение, сохрани основу и детали"
        send_text(chat_id, "🖌 Редактирую изображение, подождите…")
        try:
            source = _tg_file_bytes(file_id)
            image = generate(prompt[:2000], image=source)
        except Exception as exc:  # noqa: BLE001
            print(f"[edit] {exc}", file=sys.stderr)
            send_text(chat_id, f"❌ Не получилось отредактировать.\n\n`{_friendly_error(exc)}`")
            return
        send_photo(chat_id, image, f"🖌 {prompt[:700]}\n\n🤖 {EDIT_MODEL}")
        return

    # --- обычная генерация по тексту
    prompt = text[:2000]
    send_text(chat_id, "🎨 Генерирую изображение, подождите…")
    try:
        image = generate(prompt)
    except Exception as exc:  # noqa: BLE001
        print(f"[gen] {exc}", file=sys.stderr)
        send_text(chat_id, f"❌ Не получилось сгенерировать.\n\n`{_friendly_error(exc)}`")
        return

    send_photo(chat_id, image, f"🖼 {prompt[:800]}\n\n🤖 {BACKEND_LABEL}")


def poll_once(offset: int, timeout: int = 25) -> tuple[int, int]:
    data = tg("getUpdates", {
        "offset": offset,
        "timeout": timeout,
        "allowed_updates": ["message"],
    }, timeout=timeout + 15, attempts=1)
    updates = data.get("result") or []
    for upd in updates:
        offset = upd["update_id"] + 1
        save_offset(offset)
        try:
            handle_message(upd.get("message") or {})
        except Exception as exc:  # noqa: BLE001
            print(f"[handle] {exc}", file=sys.stderr)
    return offset, len(updates)


def main() -> int:
    missing = [name for name, val in (("TELEGRAM_BOT_TOKEN", TG_TOKEN),) if not val]
    if PROVIDER == "cloudflare":
        missing += [
            name for name, val in (
                ("CLOUDFLARE_ACCOUNT_ID", CF_ACCOUNT),
                ("CLOUDFLARE_API_TOKEN", CF_TOKEN),
            ) if not val
        ]
    if missing:
        print("Не заданы переменные окружения: " + ", ".join(missing), file=sys.stderr)
        return 1

    # На всякий случай снимаем webhook — он мешает getUpdates.
    tg("deleteWebhook", {"drop_pending_updates": False})

    offset = load_offset()
    deadline = time.time() + RUN_SECONDS
    print(f"Старт: бэкенд={PROVIDER}, генерация={MODEL}, редактирование={EDIT_MODEL}, offset={offset}, лимит={RUN_SECONDS}s")

    while time.time() < deadline:
        remaining = max(1, int(deadline - time.time()))
        try:
            offset, n = poll_once(offset, timeout=min(25, remaining))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"[poll] сеть: {exc}", file=sys.stderr)
            time.sleep(3)
            continue
        if n == 0:
            time.sleep(1)

    print("Сессия завершена.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())