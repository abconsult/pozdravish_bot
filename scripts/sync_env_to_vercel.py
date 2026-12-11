"""
Синхронизация переменных окружения из .env в Vercel.

Читает .env, берёт переменные с нужными префиксами и обновляет их
в проекте Vercel через Vercel CLI (--force перезаписывает существующие).

Использование:
    python scripts/sync_env_to_vercel.py
    python scripts/sync_env_to_vercel.py --environment production
    python scripts/sync_env_to_vercel.py --only PROVOD_IMAGE_MODEL
    python scripts/sync_env_to_vercel.py --dry-run

Настройки проекта берутся из констант ниже или из аргументов CLI.
Токен и параметры подключения (VERCEL_TOKEN, VERCEL_SCOPE, VERCEL_PROJECT)
читаются из .env, если не заданы аргументами.
"""

import argparse
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Значения по умолчанию (переопределяются аргументами или .env)
DEFAULT_PROJECT = "pozdravish_bot"
DEFAULT_SCOPE = "abconsults-projects"
DEFAULT_ENVIRONMENT = "production"

# Переменные для синхронизации: точное имя или префикс
SYNC_PREFIXES = (
    "PROVOD_",
    "OPENROUTER_",
)
SYNC_EXACT = {
    "PROVOD_IMAGE_MODEL",
    "PROVOD_MODEL",
    "PROVOD_API_KEY",
    "PROVOD_BASE_URL",
    # Платежи (ЮКасса): без этого токена send_invoice падает и покупка молчит
    "YUKASSA_PROVIDER_TOKEN",
}


def load_dotenv(env_path: Path) -> dict[str, str]:
    """Загружает пары ключ=значение из файла .env."""
    if not env_path.exists():
        print(f"ОШИБКА: файл {env_path} не найден")
        sys.exit(1)

    result: dict[str, str] = {}
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        result[key.strip()] = value.strip()
    return result


def should_sync(key: str) -> bool:
    """Нужно ли синхронизировать переменную."""
    if key in SYNC_EXACT:
        return True
    return any(key.startswith(prefix) for prefix in SYNC_PREFIXES)


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    """Запуск команды, вывод которой показываем в консоли."""
    print("  $ " + " ".join(cmd[:6]) + (" ..." if len(cmd) > 6 else ""))
    # На Windows vercel — это .cmd-обёртка, поэтому нужен shell=True.
    # Значения экранируются через список -> строку, чтобы спецсимволы
    # внутри значений переменных не сломали команду.
    if sys.platform == "win32":
        cmd_str = " ".join(_quote(c) for c in cmd)
        return subprocess.run(
            cmd_str, capture_output=True, text=True,
            encoding="utf-8", shell=True,
        )
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")


def _quote(value: str) -> str:
    """Экранирование аргумента для cmd.exe."""
    if value == "" or any(c in value for c in ' "^&|<>%'):
        escaped = value.replace('"', '""')
        return f'"{escaped}"'
    return value


def upsert_env(
    name: str,
    value: str,
    project: str,
    scope: str,
    token: str,
    environment: str,
) -> bool:
    """Создаёт или перезаписывает переменную окружения в Vercel."""
    cmd = [
        "vercel", "env", "add", name,
        "--value", value,
        "--force",
        "--environment", environment,
        "--project", project,
        "--scope", scope,
        "--token", token,
        "--yes",
    ]
    result = run(cmd)
    if result.returncode != 0:
        stderr = (result.stderr or "").strip()
        stdout = (result.stdout or "").strip()
        print(f"  ОШИБКА: {stderr or stdout}")
        return False
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Синхронизация .env -> Vercel")
    parser.add_argument("--env-file", default=".env", help="Путь к .env")
    parser.add_argument("--project", help="Имя/ID проекта Vercel")
    parser.add_argument("--scope", help="Команда (scope) Vercel")
    parser.add_argument(
        "--environment", default=DEFAULT_ENVIRONMENT,
        help="Окружение Vercel (production/preview/development)",
    )
    parser.add_argument(
        "--only", action="append", default=None,
        help="Синхронизировать только указанную переменную (можно несколько раз)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Показать, что будет обновлено, без изменений",
    )
    args = parser.parse_args()

    env_path = Path(args.env_file)
    if not env_path.is_absolute():
        env_path = PROJECT_ROOT / env_path

    print(f"Читаю .env: {env_path}")
    dotenv = load_dotenv(env_path)

    token = dotenv.get("VERCEL_TOKEN", "")
    if not token and not args.dry_run:
        print("ОШИБКА: VERCEL_TOKEN не найден в .env")
        sys.exit(1)

    project = args.project or dotenv.get("VERCEL_PROJECT", DEFAULT_PROJECT)
    scope = args.scope or dotenv.get("VERCEL_SCOPE", DEFAULT_SCOPE)

    # Отбираем переменные для синхронизации
    if args.only:
        to_sync = {k: dotenv[k] for k in args.only if k in dotenv}
        missing = [k for k in args.only if k not in dotenv]
        if missing:
            print(f"ОШИБКА: не найдены в .env: {', '.join(missing)}")
            sys.exit(1)
    else:
        to_sync = {k: v for k, v in dotenv.items() if should_sync(k)}

    if not to_sync:
        print("Нет переменных для синхронизации.")
        return

    print(f"Проект: {project} | Scope: {scope} | Environment: {args.environment}")
    print(f"Переменных к обновлению: {len(to_sync)}")
    print("-" * 60)

    ok = 0
    fail = 0
    for name, value in sorted(to_sync.items()):
        masked = value[:12] + "..." if len(value) > 12 else value
        print(f"{name} = {masked}")
        if args.dry_run:
            print("  (dry-run: пропущено)")
            ok += 1
            continue
        if upsert_env(name, value, project, scope, token, args.environment):
            print("  OK")
            ok += 1
        else:
            fail += 1

    print("-" * 60)
    print(f"Готово: {ok} успешно, {fail} с ошибками")
    if fail:
        sys.exit(1)


if __name__ == "__main__":
    main()
