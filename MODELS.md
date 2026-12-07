# Модели text-to-image в Cloudflare Workers AI

Актуально на декабрь 2026. Полный каталог: <https://developers.cloudflare.com/workers-ai/models/>

## Доступные модели

| № | Модель (ID) | Автор | Что это | Формат запроса |
|---|-------------|-------|---------|----------------|
| 1 | `@cf/black-forest-labs/flux-1-schnell` | Black Forest Labs | 12B, быстрая и дешёвая, 4 шага. **Рекомендую для старта** | JSON `{prompt, seed, steps}` → `image` (base64 JPEG) |
| 2 | `@cf/black-forest-labs/flux-2-klein-4b` | Black Forest Labs | Новейшая ультра-быстрая, генерит и редактирует | multipart `{prompt, seed}` → `image` (base64) |
| 3 | `@cf/black-forest-labs/flux-2-klein-9b` | Black Forest Labs | 9B, качественнее klein-4b | multipart `{prompt, seed}` → `image` (base64) |
| 4 | `@cf/black-forest-labs/flux-2-dev` | Black Forest Labs | Максимальное качество/реализм, мульти-референс | multipart `{prompt, seed}` → `image` (base64) |
| 5 | `@cf/leonardo/lucid-origin` | Leonardo.AI | Отлично следует промпту, рисует текст на картинке, дизайн | JSON `{prompt, width, height, guidance, ...}` |
| 6 | `@cf/leonardo/phoenix-1.0` | Leonardo.AI | Точное следование промпту, аккуратный текст | JSON `{prompt, ...}` |

## Устаревшие (скоро удалят — не выбирайте)
Согласно changelog Cloudflare (2026-11-05) эти модели выводятся из эксплуатации,
замена — `@cf/black-forest-labs/flux-2-klein-9b`:

- `@cf/lykon/dreamshaper-8-lcm`
- `@cf/runwayml/stable-diffusion-v1-5-inpainting`
- `@cf/stabilityai/stable-diffusion-xl-base-1.0`
- `@cf/bytedance/stable-diffusion-xl-lightning`

## Сколько картинок в сутки на бесплатном плане

Бесплатный лимит Cloudflare — **10 000 нейронов в сутки** (сброс в 00:00 UTC).
Оценка для картинки 1024×1024 при стандартных шагах:

| Модель | ≈ нейронов на картинку | ≈ картинок в сутки бесплатно |
|---|---|---|
| `flux-1-schnell` | ~45–60 | **≈ 170–230** |
| `flux-2-klein-4b` | ~125 | ≈ 80 |
| `flux-2-dev` | ~900 | ≈ 11 |
| `flux-2-klein-9b` | ~1360 | ≈ 7 |
| `phoenix-1.0` | ~2160 | ≈ 4 |
| `lucid-origin` | ~2600 | ≈ 3–4 |

Вывод: для бесплатного тарифа однозначно `flux-1-schnell`.

## Быстрая шпаргалка выбора

- **Просто чтобы работало и дешево** → `flux-1-schnell`
- **Скорость + современное качество** → `flux-2-klein-4b`
- **Лучшее качество в рамках FLUX.2** → `flux-2-klein-9b` / `flux-2-dev`
- **Дизайн, надписи на картинке** → `lucid-origin`
- **Точное следование сложному промпту** → `phoenix-1.0`

Смена модели: задайте переменную `IMAGE_MODEL` (в GitHub → Settings → Variables,
или в `.env` на сервере). Код менять не нужно.