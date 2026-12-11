import os

TELEGRAM_BOT_TOKEN   = os.getenv("TELEGRAM_BOT_TOKEN", "")
WEBHOOK_SECRET       = os.getenv("WEBHOOK_SECRET", "")  # Used to secure Telegram Webhook endpoint
WEBHOOK_URL          = os.getenv("WEBHOOK_URL", "")  # Base URL for callbacks (e.g., https://your-domain.vercel.app)
KIE_API_KEY          = os.getenv("KIE_API_KEY", "")
OPENROUTER_API_KEY   = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_MODEL     = os.getenv("OPENROUTER_MODEL", "anthropic/claude-haiku-4-5:free")

# AI-провайдер Provod.ai
PROVOD_BASE_URL      = os.getenv("PROVOD_BASE_URL", "https://api.provod.ai/v1")
PROVOD_API_KEY       = os.getenv("PROVOD_API_KEY", "")
PROVOD_MODEL         = os.getenv("PROVOD_MODEL", "gpt-6-luna")
PROVOD_IMAGE_MODEL   = os.getenv("PROVOD_IMAGE_MODEL", "black-forest-labs/flux-3-image")
YUKASSA_TOKEN        = os.getenv("YUKASSA_PROVIDER_TOKEN", "")
_admin_id_str        = os.getenv("ADMIN_ID", "")
try:
    ADMIN_ID = int(_admin_id_str)
except (ValueError, TypeError):
    ADMIN_ID = 0  # 0 = admin commands disabled

FREE_CREDITS = 3
MAX_CUSTOM_TEXT_LENGTH = 300  # Maximum characters allowed for custom greeting text

# Команды в меню бота Telegram (кнопка «Меню» слева от поля ввода).
# Применяются через Bot.set_my_commands в api/index.py (lifespan)
# и вручную — scripts/set_bot_commands.py.
# Порядок здесь = порядок в меню. Сюда попадают только пользовательские
# команды; админские (/stats, /broadcast и т.д.) в меню не добавляем.
BOT_COMMANDS: list[tuple[str, str]] = [
    ("start", "🎂 Создать открытку"),
    ("mycards", "🖼 Мои открытки"),
    ("balance", "💰 Баланс кредитов"),
    ("referral", "👥 Пригласить друзей"),
]

PACKAGES = {
    3:  {"rub": 90,  "amount": 9000,  "label": "Пакет: 3 открытки"},
    5:  {"rub": 100, "amount": 10000, "label": "Пакет: 5 открыток"},
    10: {"rub": 150, "amount": 15000, "label": "Пакет: 10 открыток"},
}

OCCASIONS = [
    "🎂 День рождения",
    "💍 Свадьба",
    "👶 Рождение ребёнка",
    "☃️ Новый год!",
    "🎓 Завершение учёбы",
    "✏️ Свой повод",
]

STYLES = [
    "Акварель",
    "Масло",
    "Неон",
    "Пастель",
    "Винтаж",
    "Минимализм",
]

FONTS_LIST = [
    "Lobster",
    "Caveat",
    "Pacifico",
    "Comfortaa",
]

FONTS_FILES = {
    "Lobster":    "fonts/Lobster-Regular.ttf",
    "Caveat":     "fonts/Caveat-Regular.ttf",
    "Pacifico":   "fonts/Pacifico-Regular.ttf",
    "Comfortaa":  "fonts/Comfortaa-Regular.ttf",
}

# Map EXACTLY the strings from OCCASIONS list (with emojis) to the prompt themes
OCCASION_TEXT_MAP = {
    "🎂 День рождения": "день рождения",
    "💍 Свадьба":            "свадьбу",
    "👶 Рождение ребёнка":  "рождение ребёнка",
    "☃️ Новый год!":        "новый год",
    "🎓 Завершение учёбы":  "завершение учёбы",
}

STYLE_PROMPT_MAP = {
    "Акварель": (
        "Акварельный фон для дизайна. Тематика: подарки на {occasion}. "
        "По краям холста акварельные детализированные тематические элементы, символизирующие {occasion}. "
        "В самом центре большое абсолютно пустое пространство с фоном как фактура рисовальной бумаги. "
        "Без букв, без слов, без текста. Empty center, watercolor background, pure empty space, no text."
    ),
    "Масло": (
        "Классическая живопись маслом на холсте, фон для дизайна. Тематика: подарки на {occasion}. "
        "По краям холста детализированные тематические элементы, символизирующие {occasion}. "
        "Богатая текстура мазков, выразительные цвета. "
        "В центре - большой однотонный пустой участок фона с фактурой холста."
        "Строго без надписей и букв, без физических рамок для картин."
        "Oil painting background, blank empty center, no words, zero text, no picture frames, borderless."
    ),
    "Неон": (
        "Киберпанк неоновый фон. Тематика: подарки на {occasion}. "
        "По краям холста тематические элементы, символизирующие {occasion}. "
        "Светящиеся элементы по контуру фигурок на тёмном фоне. "
        "В центре - абсолютно тёмная пустая зона без элементов. "
        "Никаких неоновых вывесок, никаких букв и символов. Neon background, blank dark center, no text."
    ),
    "Пастель": (
        "Фон нарисованный сухой пастелью, мягкие мелки. Тематика: подарки на {occasion}. "
        "По краям холста детализированные тематические элементы, символизирующие {occasion}. "
        "Мягкие переходы цвета по краям изображения."
        "В центре полностью пустая светлая область с фактурой бумаги. "
        "Никакого текста. Pastel drawing background, blank paper center, no text, no words."
    ),
    "Винтаж": (
        "Старинный винтажный фон в стиле советских почтовых открыток. Тематика: подарки на {occasion}. "
        "По краям холста детализированные тематические элементы, символизирующие {occasion}. "
        "В центре - пустое место с нейтральным однотонным фоном. "
        "Без каллиграфии, без букв. Vintage retro background, empty blank center, no text, no letters."
    ),
    "Минимализм": (
        "Ультра-минималистичный фон. Тематика: подарки на {occasion}. "
        "По краям холста тематические элементы, символизирующие {occasion}. "
        "Очень мало деталей, много пустого пространства. "
        "Только пара аккуратных тематических элементов по краям и лаконичные геометрические линии. "
        "Строго без текста, чистый фон. Minimalist background, lots of negative space, no text."
    ),
}

# ---------------------------------------------------------------------------
# Template postcards — 3 permanent cards always available in inline mode.
#
# Как заполнить file_id:
#   1. Отправьте готовое изображение в чат с ботом @Pozdravish_bot.
#   2. Перешлите изображение из чата боту @JsonDumpBot
#   3. Скопируйте file_id из JSON-ответа бота и вставьте вместо заглушки "".
#
# Формат caption: начинается со строчной буквы — inline-обработчик
# подставляет имя адресата перед ним:
#   есть имя  →  "Маша, {caption}"
#   нет имени →  "..., {caption}"
# ---------------------------------------------------------------------------
TEMPLATE_POSTCARDS = [
    {
        "id":      "template-1",
        "title":   "🌸 Шаблон 1",
        "file_id": "",
        "caption": "поздравляю с праздником! Желаю счастья и радости! 🎂",
    },
    {
        "id":      "template-2",
        "title":   "🎨 Шаблон 2",
        "file_id": "",
        "caption": "поздравляю! Пусть каждый день приносит улыбки! 🌸",
    },
    {
        "id":      "template-3",
        "title":   "🎉 Шаблон 3",
        "file_id": "",
        "caption": "поздравляю с прекрасным поводом! Удачи и вдохновения! 🎉",
    },
    {
        "id":      "template-4",
        "title":   "🎂 Шаблон 4",
        "file_id": "",
        "caption": "поздравляю с Днём Рождения! Здоровья, счастья, любви! 🎉",
    },
]
