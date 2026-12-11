import io
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from PIL import Image, ImageDraw, ImageFont

from bot.services import (
    format_image_text,
    apply_text_to_image,
    wrap_text,
    get_greeting_text,
)
from bot.config import OCCASION_TEXT_MAP


# ── helpers ────────────────────────────────────────────────────────────────────
def _patched_session(response_text: str):
    """Return a context manager that patches aiohttp.ClientSession.

    The ProTalk client uses ``async with session.post(...) as resp``, so we
    wire up mock_resp as an async context manager and attach it to .post().
    """
    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_resp.text = AsyncMock(return_value=response_text)
    mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_resp.__aexit__ = AsyncMock(return_value=False)

    mock_session = MagicMock()
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=False)
    mock_session.post = MagicMock(return_value=mock_resp)

    return patch("bot.services.aiohttp.ClientSession", return_value=mock_session)


# ── format_image_text ───────────────────────────────────────────────────────────
def test_format_image_text_custom():
    """Custom occasion always returns generic greeting."""
    assert format_image_text("Иван", "кастомный повод", is_custom=True) == "Иван, поздравляю!"


def test_format_image_text_standard():
    """Standard occasions are mapped to localised greeting strings.

    Spaces inside the display phrase are replaced with non-breaking spaces
    (\u00a0) except for the explicit newline after «Днём» in the birthday
    phrase, which must produce two lines on the postcard.
    """
    assert format_image_text("Мария", "день рождения", is_custom=False) == "Мария, с\u00a0Днём\nРождения!"
    assert format_image_text("Алексей", "свадьбу", is_custom=False) == "Алексей, с\u00a0Днём\u00a0Свадьбы!"


def test_format_image_text_fallback():
    """Unknown occasion falls back to generic greeting."""
    assert format_image_text("Анна", "неизвестный праздник", is_custom=False) == "Анна, поздравляю!"


def test_format_image_text_all_standard_occasions():
    """All occasions in _OCCASION_DISPLAY_MAP are handled correctly."""
    # Spaces inside display phrases are non-breaking (\u00a0), except the
    # birthday phrase which ends with an explicit newline (two lines).
    cases = {
        "день рождения": "с\u00a0Днём\nРождения",
        "свадьбу": "с\u00a0Днём\u00a0Свадьбы",
        "рождение ребёнка": "с\u00a0Новорожденным",
        "новый год": "с\u00a0Новым\u00a0годом",
        "завершение учёбы": "с\u00a0Выпуском",
    }
    for occasion, expected_suffix in cases.items():
        result = format_image_text("Тест", occasion, is_custom=False)
        assert result == f"Тест, {expected_suffix}!", f"Failed for '{occasion}'"


# ── OCCASION_TEXT_MAP integrity ──────────────────────────────────────────────────
def test_occasion_map_integrity():
    """Ensure OCCASION_TEXT_MAP keys and values are consistent."""
    assert "🎂 День рождения" in OCCASION_TEXT_MAP
    assert OCCASION_TEXT_MAP["🎂 День рождения"] == "день рождения"


def test_occasion_map_all_values_are_strings():
    """Every key and value in OCCASION_TEXT_MAP must be a non-empty string."""
    for key, value in OCCASION_TEXT_MAP.items():
        assert isinstance(key, str) and key, f"Key is empty: {key!r}"
        assert isinstance(value, str) and value, f"Value is empty for key {key!r}"


# ── apply_text_to_image ───────────────────────────────────────────────────────────
def test_apply_text_to_image_returns_valid_jpeg(sample_image_bytes):
    """apply_text_to_image must return valid JPEG bytes of the same dimensions."""
    result = apply_text_to_image(sample_image_bytes, "С Днём Рождения!", "Comfortaa")
    assert isinstance(result, bytes) and len(result) > 0
    img = Image.open(io.BytesIO(result))
    assert img.format == "JPEG"
    assert img.size == (400, 300)


def test_apply_text_to_image_unknown_font_fallback(sample_image_bytes):
    """apply_text_to_image must not raise even if the requested font is missing."""
    result = apply_text_to_image(sample_image_bytes, "Тест", "НесуществующийШрифт")
    assert isinstance(result, bytes) and len(result) > 0


def test_apply_text_to_image_multiline(sample_image_bytes):
    """apply_text_to_image handles multiline text without raising."""
    result = apply_text_to_image(sample_image_bytes, "Строка 1\nСтрока 2", "Comfortaa")
    assert isinstance(result, bytes) and len(result) > 0


# ── wrap_text ─────────────────────────────────────────────────────────────────────
def test_wrap_text_short_line_no_wrap():
    """A short line that fits in max_width is returned unchanged."""
    img = Image.new("RGB", (400, 100))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()
    assert wrap_text("Hi", font, 400, draw) == "Hi"


def test_wrap_text_forces_newline():
    """Long text is split into multiple lines when max_width is small."""
    img = Image.new("RGB", (400, 100))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()
    long_text = "один два три четыре пять шесть семь восемь"
    result = wrap_text(long_text, font, 40, draw)
    assert "\n" in result


# ── get_greeting_text (OpenRouter) ───────────────────────────────────────────────
def _openrouter_response(text: str) -> str:
    """Build a minimal OpenAI-compatible Chat Completions JSON response."""
    import json as _json
    return _json.dumps({
        "choices": [{"message": {"content": text}}]
    })


@pytest.mark.asyncio
async def test_get_greeting_text_fallback_on_network_error():
    """Returns fallback string when network raises an exception."""
    with patch("bot.services.aiohttp.ClientSession") as MockSession:
        instance = MagicMock()
        instance.__aenter__ = AsyncMock(side_effect=Exception("Network unreachable"))
        instance.__aexit__ = AsyncMock(return_value=False)
        MockSession.return_value = instance
        result = await get_greeting_text(
            "Иван", "день рождения", fallback="Поздравляю!"
        )
        assert result == "Поздравляю!"


@pytest.mark.asyncio
async def test_get_greeting_text_success():
    """Correctly extracts text from OpenRouter Chat Completions response."""
    with _patched_session(_openrouter_response("Желаю счастья и здоровья!")):
        result = await get_greeting_text("Мария", "свадьбу")
        assert result == "Желаю счастья и здоровья!"


@pytest.mark.asyncio
async def test_get_greeting_text_fallback_on_non_200():
    """Returns fallback when OpenRouter responds with non-200 status."""
    mock_resp = MagicMock()
    mock_resp.status = 429
    mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_resp.__aexit__ = AsyncMock(return_value=False)
    mock_session = MagicMock()
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=False)
    mock_session.post = MagicMock(return_value=mock_resp)
    with patch("bot.services.aiohttp.ClientSession", return_value=mock_session):
        result = await get_greeting_text("Олег", "8 марта", fallback="Поздравляю!")
        assert result == "Поздравляю!"


# ── Редактирование подписи сохранённой открытки ──────────────────────────────────
class _FakeKV:
    """Минимальный dict-backed двойник Upstash Redis для database-тестов."""

    def __init__(self):
        self.store = {}

    def get(self, key):
        return self.store.get(key)

    def set(self, key, value, **kwargs):
        self.store[key] = value
        return "OK"

    def setex(self, key, ttl, value):
        self.store[key] = value
        return "OK"

    def delete(self, key):
        self.store.pop(key, None)
        return 1


@pytest.fixture
def fake_kv(monkeypatch):
    import bot.database as db
    fake = _FakeKV()
    monkeypatch.setattr(db, "kv", fake)
    return fake


async def test_regen_caption_with_metadata(fake_kv):
    """Перегенерация подписи при наличии метаданных работает сразу."""
    from bot.database import (save_postcard, update_postcard_caption,
                              set_regen_postcard, get_regen_postcard,
                              get_postcards, clear_regen_postcard)
    from bot.services import safe_greeting, _strip_addressee_from_caption

    save_postcard(42, "file_1", "старый текст",
                  occasion="день рождения", addressee="Анна", text_mode="ai")
    set_regen_postcard(42, "file_1")

    new_caption = await safe_greeting(
        addressee="Анна",
        occasion_text="с Днём\nРождения",
        context=None,
        timeout_secs=15.0,
    )
    assert update_postcard_caption(42, "file_1", new_caption)
    clear_regen_postcard(42)
    assert get_regen_postcard(42) is None
    cards = get_postcards(42)
    assert cards[0]["caption"] == new_caption


def test_regen_caption_no_metadata_asks_user(fake_kv):
    """Если у открытки нет метаданных — просим пользователя ввести «Имя, повод»."""
    from bot.database import save_postcard, set_regen_postcard, get_regen_postcard

    save_postcard(42, "file_2", "текст без метаданных")
    set_regen_postcard(42, "file_2")

    # Здесь в реальности вызовется другой путь в text_input_and_route,
    # но мы проверяем, что состояние set оставляется для последующего
    state = get_regen_postcard(42)
    assert state is not None
    assert state["file_id"] == "file_2"


def test_regen_postcard_actions_keyboard_has_buttons():
    """Под сохранённой открыткой есть кнопки «Изменить текст» и «Перегенерировать ИИ»."""
    from bot.keyboards import build_postcard_caption_actions_keyboard

    kb = build_postcard_caption_actions_keyboard(postcard_index=0)
    callbacks = [
        btn.callback_data
        for row in kb.inline_keyboard for btn in row
        if btn.callback_data
    ]
    assert "edit_caption:0" in callbacks
    assert "regen_caption:0" in callbacks
    assert "delete_caption:0" in callbacks


def test_regen_caption_unknown_file_returns_false(fake_kv):
    """update_postcard_caption возвращает False для неизвестного file_id."""
    from bot.database import update_postcard_caption

    assert update_postcard_caption(42, "нет_такого", "x") is False
def test_update_postcard_caption_by_file_id(fake_kv):
    """Caption обновляется у карточки с нужным file_id, остальные не тронуты."""
    from bot.database import save_postcard, get_postcards, update_postcard_caption

    save_postcard(42, "file_old", "старый текст")
    save_postcard(42, "file_new", "новый текст")  # встанет первой (insert 0)

    assert update_postcard_caption(42, "file_old", "отредактирован")

    cards = {c["file_id"]: c["caption"] for c in get_postcards(42)}
    assert cards["file_old"] == "отредактирован"
    assert cards["file_new"] == "новый текст"


def test_update_postcard_caption_unknown_file_returns_false(fake_kv):
    from bot.database import save_postcard, update_postcard_caption

    save_postcard(42, "file_1", "текст")
    assert update_postcard_caption(42, "нет_такого", "x") is False


def test_editing_postcard_state_roundtrip(fake_kv):
    """set/get/clear состояния редактирования открытки."""
    from bot.database import (
        set_editing_postcard, get_editing_postcard, clear_editing_postcard,
    )

    assert get_editing_postcard(42) is None
    set_editing_postcard(42, "file_1", chat_id=42, message_id=7,
                         source_caption="старый",
                         source_message_caption="..., старый")
    state = get_editing_postcard(42)
    assert state["file_id"] == "file_1"
    assert state["message_id"] == 7
    assert state["source_message_caption"] == "..., старый"

    clear_editing_postcard(42)
    assert get_editing_postcard(42) is None


def test_postcard_actions_keyboard_has_edit_button():
    """Под свежей открыткой есть кнопки «Отправить» и «Изменить текст»."""
    from bot.keyboards import build_postcard_actions_keyboard

    kb = build_postcard_actions_keyboard("Мария", postcard_index=0)
    callbacks = [
        btn.callback_data
        for row in kb.inline_keyboard for btn in row
        if btn.callback_data
    ]
    assert "edit_caption:0" in callbacks
    assert "delete_caption:0" in callbacks
    # Кнопка отправки — switch_inline_query с именем адресата
    queries = [
        btn.switch_inline_query
        for row in kb.inline_keyboard for btn in row
        if btn.switch_inline_query
    ]
    assert queries == ["Мария"]


def test_delete_postcard_by_file_id(fake_kv):
    """Удаляется только нужная открытка, остальные остаются в галерее."""
    from bot.database import save_postcard, get_postcards, delete_postcard

    save_postcard(42, "file_old", "старая открытка")
    save_postcard(42, "file_new", "новая открытка")

    assert delete_postcard(42, "file_old")

    cards = get_postcards(42)
    assert [card["file_id"] for card in cards] == ["file_new"]


def test_delete_postcard_unknown_file_returns_false(fake_kv):
    """Несуществующая открытка не удаляется и возвращает False."""
    from bot.database import save_postcard, get_postcards, delete_postcard

    save_postcard(42, "file_1", "текст")

    assert delete_postcard(42, "нет_такого") is False
    assert [card["file_id"] for card in get_postcards(42)] == ["file_1"]


def test_delete_last_postcard_clears_gallery(fake_kv):
    """После удаления последней открытки галерея становится пустой."""
    from bot.database import save_postcard, get_postcards, delete_postcard

    save_postcard(42, "file_1", "единственная открытка")

    assert delete_postcard(42, "file_1")
    assert get_postcards(42) == []


def test_bot_commands_include_mycards():
    """Команда /mycards присутствует в меню бота среди пользовательских команд."""
    from bot.config import BOT_COMMANDS

    commands = [command for command, _description in BOT_COMMANDS]
    assert "mycards" in commands
    assert "start" in commands
    # У каждой команды есть непустое описание для меню Telegram.
    assert all(description.strip() for _command, description in BOT_COMMANDS)
