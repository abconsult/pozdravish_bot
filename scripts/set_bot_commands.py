"""
Установка команд в меню бота Telegram (кнопка «Меню»).

Список команд задаётся константой BOT_COMMANDS в bot/config.py.
Этот скрипт применяет его немедленно через Bot.set_my_commands —
удобно, когда не хочется ждать холодного старта на Vercel
(lifespan в api/index.py применяет те же команды автоматически).

Использование:
    python scripts/set_bot_commands.py

Токен читается из .env (TELEGRAM_BOT_TOKEN). После установки
скрипт запрашивает актуальный список (get_my_commands) и печатает его
для проверки.
"""

import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def load_dotenv_value(env_path: Path, key: str) -> str:
    """Весьма минимальный парсер .env: возвращает значение ключа или ''."""
    if not env_path.exists():
        return ""
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        if name.strip() == key:
            return value.strip()
    return ""


async def main() -> int:
    from aiogram import Bot
    from aiogram.types import BotCommand

    from bot.config import BOT_COMMANDS

    token = load_dotenv_value(PROJECT_ROOT / ".env", "TELEGRAM_BOT_TOKEN")
    if not token:
        print("ОШИБКА: TELEGRAM_BOT_TOKEN не найден в .env")
        return 1

    commands = [BotCommand(command=c, description=d) for c, d in BOT_COMMANDS]
    bot = Bot(token=token)
    try:
        await bot.set_my_commands(commands=commands)
        actual = await bot.get_my_commands()
    finally:
        await bot.session.close()

    print("Команды меню бота установлены:")
    for cmd in actual:
        print(f"  /{cmd.command} — {cmd.description}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
