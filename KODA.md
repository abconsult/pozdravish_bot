# Pozdravish_bot — правила проекта

## Деплой и окружение

- Прод: Vercel, проект `pozdravish_bot`, scope `abconsults-projects`
  (https://vercel.com/abconsults-projects/pozdravish_bot, домен pozdravishbot.vercel.app).
- GitHub-репозиторий: https://github.com/abconsult/pozdravish_bot
- Все секреты хранятся в `.env` (в git не коммитить). `VERCEL_TOKEN` — в `.env`.

## Правило: синхронизация env → Vercel

**После любого изменения переменных Provod.ai / OpenRouter в `.env`
(например, `PROVOD_IMAGE_MODEL`) необходимо выполнить:**

```bash
python scripts/sync_env_to_vercel.py
```

- Только одну переменную: `python scripts/sync_env_to_vercel.py --only PROVOD_IMAGE_MODEL`
- Предпросмотр без изменений: добавить `--dry-run`
- Скрипт: `scripts/sync_env_to_vercel.py`
- Синхронизируются переменные с префиксами `PROVOD_`, `OPENROUTER_`
  (список — константы `SYNC_PREFIXES` / `SYNC_EXACT` в скрипте).
- Переменные перезаписываются через `vercel env add --force`
  (токен из `.env`, project/scope — константы по умолчанию или аргументы CLI).
- После обновления env на Vercel нужен редеплой, чтобы прод подхватил
  новые значения (push в main или `vercel deploy --prod`).

## AI-провайдеры

- Текст поздравлений: Provod.ai, модель `PROVOD_MODEL` (по умолчанию `gpt-6-luna`),
  эндпоинт `{PROVOD_BASE_URL}/chat/completions` (`bot/services.py`, `get_greeting_text`).
- Изображения: Provod.ai, модель `PROVOD_IMAGE_MODEL`
  (по умолчанию `black-forest-labs/flux-3-image`),
  эндпоинт `{PROVOD_BASE_URL}/images/generations`, синхронный запрос,
  `response_format=b64_json` (`bot/services.py`, `generate_image_sync`).
- Kie.ai / OpenRouter оставлены в коде как легаси-путь, не используются.
