import os
import asyncio
import json
import urllib.parse
import logging
import re
import traceback
import random
from io import BytesIO

import aiohttp
from PIL import Image, ImageDraw, ImageFont
from aiogram import Bot, types
from aiogram.types import BufferedInputFile

from bot.config import (
    KIE_API_KEY,
    WEBHOOK_URL,
    OPENROUTER_API_KEY,
    OPENROUTER_MODEL,
    PROVOD_BASE_URL,
    PROVOD_API_KEY,
    PROVOD_MODEL,
    PROVOD_IMAGE_MODEL,
    STYLE_PROMPT_MAP,
    FONTS_FILES,
    OCCASION_TEXT_MAP,
    TEMPLATE_POSTCARDS,
)
from bot.database import (
    increment_generations,
    get_credits,
    add_credits,
    set_user_state,
    save_postcard,
    save_pending_image_task,
    get_template_file_id,
)
from bot.keyboards import build_postcard_actions_keyboard

logger = logging.getLogger(__name__)

CUSTOM_OCCASION_PREFIX = "✏️ "


def _strip_addressee_from_caption(caption: str, addressee: str) -> str:
    """Remove 'Addressee, ' from both beginning and end of caption if present (AI may include it)."""
    if not caption or not addressee:
        return caption
    addressee_clean = addressee.strip()
    # Match at beginning: "Addressee, " or "Addressee,  " (case-insensitive, unicode-safe)
    pattern_start = re.compile(rf"^\s*{re.escape(addressee_clean)}\s*,\s*", re.IGNORECASE)
    result = pattern_start.sub("", caption).strip()
    # Match at end: ", Addressee" or ", Addressee!" or " Addressee!" (case-insensitive, unicode-safe)
    pattern_end = re.compile(rf",?\s*{re.escape(addressee_clean)}\s*!?$", re.IGNORECASE)
    result = pattern_end.sub("", result).strip()
    return result

_OCCASION_DISPLAY_MAP: dict[str, str] = {
    # Явный перенос: на открытке «с Днём» и «Рождения!» — в две строки.
    "день рождения": "с Днём\nРождения",
    "свадьбу": "с Днём Свадьбы",
    "рождение ребёнка": "с Новорожденным",
    "новый год": "с Новым годом",
    "завершение учёбы": "с Выпуском",
}

_OCCASION_CAPTION_FALLBACK: dict[str, str] = {
    "день рождения": "желаю счастья, здоровья и всего самого лучшего!",
    "свадьбу": "желаю любви, гармонии и семейного счастья!",
    "рождение ребёнка": "пусть малыш радует и растёт здоровым и любимым!",
    "новый год": "желаю счастья, здоровья и исполнения желаний в новом году!",
    "завершение учёбы": "желаю яркого будущего и больших успехов!",
}

_FONT_SIZE_MULTIPLIER: dict[str, float] = {
    "Caveat": 1.22,
}

# Map occasion text to template postcard IDs
_OCCASION_TO_TEMPLATE: dict[str, list[str]] = {
    "день рождения": ["template-4"],
    "новый год": ["template-1", "template-2", "template-3"],
    "свадьбу": [],
    "рождение ребёнка": [],
    "завершение учёбы": [],
}


async def fetch_with_retry(
    url: str,
    session: aiohttp.ClientSession,
    retries: int = 3,
    delay: int = 2,
) -> aiohttp.ClientResponse:
    for attempt in range(retries):
        try:
            resp = await session.get(url)
            if resp.status == 200:
                return resp
            logger.warning(f"Attempt {attempt + 1}: status {resp.status}")
        except Exception as e:
            logger.warning(f"Attempt {attempt + 1}: {type(e).__name__}: {e}")
            logger.warning(traceback.format_exc())
        if attempt < retries - 1:
            await asyncio.sleep(delay)
    raise Exception(f"Failed to fetch after {retries} attempts")


async def get_greeting_text(
    addressee: str,
    occasion: str,
    context: str | None = None,
    fallback: str = "Поздравляю!",
) -> str:
    """Generate a personalized greeting via Provod.ai (gpt-6-luna by default)."""
    prompt = (
        "Напиши короткое красивое поздравление на русском языке. "
        f"Получатель: {addressee}. "
        f"Повод: {occasion}. "
    )
    if context:
        prompt += f"Дополнительные пожелания: {context}. "
    prompt += (
        "Стиль: тёплый, искренний, 2-3 предложения максимум. "
        "Ответь ТОЛЬКО текстом поздравления, без кавычек и пояснений."
    )

    payload = {
        "model": PROVOD_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 200,
    }
    headers = {
        "Authorization": f"Bearer {PROVOD_API_KEY}",
        "Content-Type": "application/json",
    }

    logger.info(f"PROVOD TEXT: calling for '{addressee}' / '{occasion}'")
    try:
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                f"{PROVOD_BASE_URL}/chat/completions",
                json=payload,
                headers=headers,
            ) as resp:
                if resp.status != 200:
                    logger.warning(f"PROVOD TEXT: status {resp.status}")
                    return fallback
                raw = await resp.text()

        logger.info(f"PROVOD TEXT: raw='{raw[:200]}'")
        result = json.loads(raw)
        text = result["choices"][0]["message"]["content"].strip()
        final = text or fallback
        logger.info(f"PROVOD TEXT: result='{final[:80]}'")
        return final

    except Exception as e:
        logger.info(f"PROVOD TEXT ERROR: {type(e).__name__}: {e}")
        return fallback


async def safe_greeting(
    addressee: str,
    occasion_text: str,
    context: str | None,
    timeout_secs: float = 15.0,
) -> str:
    local_fallback = _OCCASION_CAPTION_FALLBACK.get(
        occasion_text.lower(),
        "поздравляю с праздником!",
    )
    try:
        result = await asyncio.wait_for(
            get_greeting_text(
                addressee=addressee,
                occasion=occasion_text,
                context=context,
                fallback=local_fallback,
            ),
            timeout=timeout_secs,
        )
        return result
    except asyncio.TimeoutError:
        logger.info(f"PROTALK TEXT: timeout {timeout_secs}s — using local fallback")
        return local_fallback


def _image_model_params(model: str) -> dict:
    """Возвращает параметры генерации, специфичные для конкретной image-модели Provod.ai.

    Разные модели принимают разные опции (size vs aspect_ratio/resolution).
    Неправильное сочетание даёт 400 IMAGE_VARIANT_NOT_AVAILABLE /
    MODEL_PARAMETER_COMBINATION_INVALID.
    """
    m = (model or "").lower()
    # Модели, принимающие только size=1024x1024 (flux-3-image, qwen-image-3)
    if any(k in m for k in ("flux", "qwen")):
        return {"size": "1024x1024", "response_format": "b64_json"}
    # Gemini image-модели: size=1024x1024 (квадрат), как у Flux
    if "gemini" in m:
        return {"size": "1024x1024", "response_format": "b64_json"}
    # OpenAI gpt-image-*: aspect_ratio
    if "gpt-image" in m:
        return {"aspect_ratio": "3:4", "response_format": "b64_json"}
    # dall-e-3: size
    if "dall-e" in m:
        return {"size": "1024x1024", "response_format": "b64_json"}
    # По умолчанию — безопасный aspect_ratio
    return {"aspect_ratio": "1:1", "response_format": "b64_json"}


async def generate_image_sync(image_prompt: str) -> bytes:
    """
    Generate image synchronously via Provod.ai Images API.
    Returns image bytes directly.

    Пробует основную модель; при недоступности upstream (5xx) переключается
    на резервные модели, чтобы пользователь получил открытку даже если
    одна модель лежит.
    """
    headers = {
        "Authorization": f"Bearer {PROVOD_API_KEY}",
        "Content-Type": "application/json",
    }

    # Кандидаты: основная модель + резервные (если основная недоступна)
    # Порядок: основная -> gemini -> gpt-image -> dall-e-3 -> flux (если не основная)
    models = [PROVOD_IMAGE_MODEL]
    fallbacks = ["gemini-3.1-flash-image", "gpt-image-2", "dall-e-3", "black-forest-labs/flux-3-image"]
    for fallback in fallbacks:
        if fallback not in models:
            models.append(fallback)

    timeout = aiohttp.ClientTimeout(total=120)
    last_error: Exception | None = None

    async with aiohttp.ClientSession(timeout=timeout) as session:
        for model in models:
            request_payload = {
                "model": model,
                "prompt": image_prompt,
                "n": 1,
            }
            request_payload.update(_image_model_params(model))

            logger.info(f"PROVOD IMAGE SYNC: generating with {model}")
            
            # Retry logic with exponential backoff for each model
            max_retries = 2
            for attempt in range(max_retries + 1):
                try:
                    async with session.post(
                        f"{PROVOD_BASE_URL}/images/generations",
                        headers=headers,
                        json=request_payload,
                    ) as resp:
                        if resp.status != 200:
                            error_text = await resp.text()
                            logger.error(f"PROVOD IMAGE SYNC: {model} failed {resp.status}: {error_text}")
                            # Preserve the actual error response for better debugging
                            last_error = Exception(f"Provod.ai API returned {resp.status}: {error_text}")
                            
                            # If it's a 5xx error, retry with backoff
                            if 500 <= resp.status < 600 and attempt < max_retries:
                                wait_time = (2 ** attempt) + random.uniform(0, 1)
                                logger.info(f"PROVOD IMAGE SYNC: Retrying {model} in {wait_time:.1f}s (attempt {attempt + 1}/{max_retries})")
                                await asyncio.sleep(wait_time)
                                continue
                            # For 429 (rate limit) or 400 with specific messages, retry once
                            if resp.status == 429 and attempt < max_retries:
                                wait_time = (2 ** attempt) + random.uniform(0, 1)
                                logger.info(f"PROVOD IMAGE SYNC: Rate limited, retrying {model} in {wait_time:.1f}s (attempt {attempt + 1}/{max_retries})")
                                await asyncio.sleep(wait_time)
                                continue
                            # For other 4xx or max retries reached, try next model
                            break
                        result = await resp.json()
                        
                        # Извлекаем base64 изображения из ответа
                        data = result.get("data", [])
                        if not data or not data[0].get("b64_json"):
                            logger.error(f"PROVOD IMAGE SYNC: no image in {model} response: {result}")
                            last_error = Exception("No image data in Provod.ai response")
                            break

                        import base64
                        image_bytes = base64.b64decode(data[0]["b64_json"])

                        logger.info(f"PROVOD IMAGE SYNC: generated successfully with {model}, size={len(image_bytes)} bytes")
                        return image_bytes
                        
                except asyncio.TimeoutError:
                    last_error = Exception("Request timeout")
                    if attempt < max_retries:
                        wait_time = (2 ** attempt) + random.uniform(0, 1)
                        logger.info(f"PROVOD IMAGE SYNC: Timeout, retrying {model} in {wait_time:.1f}s (attempt {attempt + 1}/{max_retries})")
                        await asyncio.sleep(wait_time)
                        continue
                    break
                except Exception as e:
                    logger.error(f"PROVOD IMAGE SYNC: {model} error: {e}")
                    last_error = e
                    if attempt < max_retries:
                        wait_time = (2 ** attempt) + random.uniform(0, 1)
                        logger.info(f"PROVOD IMAGE SYNC: Error, retrying {model} in {wait_time:.1f}s (attempt {attempt + 1}/{max_retries})")
                        await asyncio.sleep(wait_time)
                        continue
                    break

    # Все модели исчерпаны
    if last_error is None:
        last_error = Exception("Provod.ai image generation failed")
    raise last_error


async def create_image_task_async(
    image_prompt: str,
    chat_id: int,
    message_id: int,
    payload: dict,
    caption: str,
) -> str:
    """
    Create async image generation task via Provod.ai Images API.
    Returns task_id, saves context to DB for callback processing.
    """
    if not WEBHOOK_URL:
        raise Exception("WEBHOOK_URL not configured")
    
    headers = {
        "Authorization": f"Bearer {PROVOD_API_KEY}",
        "Content-Type": "application/json",
    }
    
    callback_url = f"{WEBHOOK_URL}/api/provod-callback"
    
    request_payload = {
        "model": PROVOD_IMAGE_MODEL,
        "prompt": image_prompt,
        "response_format": "url",
        "n": 1,
    }

    logger.info(f"PROVOD IMAGE: creating task with {PROVOD_IMAGE_MODEL}")
    
    timeout = aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            f"{PROVOD_BASE_URL}/images/generations",
            headers=headers,
            json=request_payload,
        ) as resp:
            if resp.status != 200:
                error_text = await resp.text()
                logger.error(f"PROVOD IMAGE: generation failed {resp.status}: {error_text}")
                raise Exception(f"Provod.ai API returned {resp.status}: {error_text}")
            result = await resp.json()
    
    # Извлекаем URL изображения из ответа
    data = result.get("data", [])
    if not data or not data[0].get("url"):
        logger.error(f"PROVOD IMAGE: no image URL in response: {result}")
        raise Exception("No image URL in Provod.ai response")
    
    image_url = data[0]["url"]
    task_id = f"provod_{result.get('created', '')}_{chat_id}_{message_id}"
    
    logger.info(f"PROVOD IMAGE: generated, URL={image_url[:80]}")
    
    # Сохраняем контекст для обработки результата
    save_pending_image_task(
        task_id=task_id,
        data={
            "chat_id": chat_id,
            "message_id": message_id,
            "payload": payload,
            "caption_for_db": caption,
            "image_url": image_url,
            "source": "provod",
        },
        ttl=300,  # 5 minutes
    )
    
    return task_id


async def download_image(image_url: str) -> bytes:
    """Download image from URL."""
    timeout = aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        resp = await fetch_with_retry(image_url, session, retries=2, delay=1)
        return await resp.read()


def format_image_text(name: str, occasion: str = "", is_custom: bool = False) -> str:
    if not is_custom:
        display = _OCCASION_DISPLAY_MAP.get(occasion.lower())
        if display:
            display = display.replace(" ", "\u00a0")
            return f"{name}, {display}!"
    return f"{name}, поздравляю!"


def _pick_text_colors(image: Image.Image) -> tuple[tuple, tuple]:
    """Analyse centre 40% of image; return (text_color, stroke_color)."""
    w, h = image.size
    margin = 0.3
    crop = image.crop((
        int(w * margin), int(h * margin),
        int(w * (1 - margin)), int(h * (1 - margin)),
    ))
    r, g, b = crop.resize((1, 1), Image.LANCZOS).convert("RGB").getpixel((0, 0))
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    logger.info(f"IMAGE LUMINANCE: {luminance:.1f} (r={r} g={g} b={b})")
    if luminance > 140:
        return (30, 30, 30), (255, 255, 255)
    else:
        return (255, 255, 255), (30, 30, 30)


def wrap_text(
    text: str, font: ImageFont.FreeTypeFont, max_width: int, draw: ImageDraw.Draw
) -> str:
    lines = []
    for block in text.split("\n"):
        # Split only by regular spaces so non-breaking spaces stay in one token.
        words = [word for word in block.split(" ") if word]
        if not words:
            lines.append("")
            continue
        current_line = words[0]
        for word in words[1:]:
            test_line = current_line + " " + word
            bbox = draw.textbbox((0, 0), test_line, font=font)
            if bbox[2] - bbox[0] <= max_width:
                current_line = test_line
            else:
                lines.append(current_line)
                current_line = word
        lines.append(current_line)
    return "\n".join(lines)


def _mojibake_score(text: str) -> int:
    # Typical mojibake chunks for UTF-8 decoded as cp1251.
    return len(re.findall(r"[РС][\u0400-\u04FF]", text)) + text.count("�")


def _normalize_cyrillic_text(text: str) -> str:
    cleaned = (text or "").replace("\r\n", "\n").strip()
    if not cleaned:
        return ""

    # Fast path: already readable enough, skip risky recoding.
    if _mojibake_score(cleaned) == 0:
        return cleaned

    for codec in ("cp1251", "koi8_r"):
        try:
            fixed = cleaned.encode(codec).decode("utf-8")
        except UnicodeError:
            continue
        if fixed and _mojibake_score(fixed) < _mojibake_score(cleaned):
            return fixed
    return cleaned


def _load_font(font_path: str, fallback_path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(font_path, size)
    except Exception:
        logger.warning(f"Font not found or broken: {font_path}, fallback to {fallback_path}")
        try:
            return ImageFont.truetype(fallback_path, size)
        except Exception:
            logger.warning("Fallback font not found, using Pillow default bitmap font")
            return ImageFont.load_default()


def _fit_font_and_wrap(
    draw: ImageDraw.Draw,
    text: str,
    primary_font_path: str,
    fallback_font_path: str,
    font_name: str,
    width: int,
    height: int,
) -> tuple[ImageFont.FreeTypeFont, str]:
    multiplier = _FONT_SIZE_MULTIPLIER.get(font_name, 1.0)
    start_size = max(36, int(height * 0.16 * multiplier))
    min_size = 28
    max_width = int(width * 0.60)
    max_height = int(height * 0.40)

    for size in range(start_size, min_size - 1, -2):
        font = _load_font(primary_font_path, fallback_font_path, size)
        wrapped = wrap_text(text, font, max_width, draw)
        bbox = draw.textbbox((0, 0), wrapped, font=font, align="center")
        text_w = bbox[2] - bbox[0]
        text_h = bbox[3] - bbox[1]
        if text_w <= max_width and text_h <= max_height:
            return font, wrapped

    font = _load_font(primary_font_path, fallback_font_path, min_size)
    return font, wrap_text(text, font, max_width, draw)


def apply_text_to_image(img_bytes: bytes, text: str, font_name: str) -> bytes:
    image = Image.open(BytesIO(img_bytes)).convert("RGBA")
    width, height = image.size

    text_color, stroke_color = _pick_text_colors(image)

    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    requested_font_path = os.path.join(
        os.path.dirname(__file__),
        "..",
        FONTS_FILES.get(font_name, FONTS_FILES["Comfortaa"]),
    )
    fallback_font_path = os.path.join(
        os.path.dirname(__file__),
        "..",
        FONTS_FILES["Comfortaa"],
    )
    safe_text = _normalize_cyrillic_text(text)
    font, wrapped = _fit_font_and_wrap(
        draw=draw,
        text=safe_text,
        primary_font_path=requested_font_path,
        fallback_font_path=fallback_font_path,
        font_name=font_name,
        width=width,
        height=height,
    )

    bbox = draw.textbbox((0, 0), wrapped, font=font, align="center")
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    x = (width - text_w) / 2
    y = (height - text_h) / 2

    draw.multiline_text(
        (x, y),
        wrapped,
        font=font,
        fill=text_color,
        align="center",
        stroke_width=2,
        stroke_fill=stroke_color,
    )

    result_image = Image.alpha_composite(image, overlay).convert("RGB")
    output = BytesIO()
    result_image.save(output, format="JPEG", quality=92)
    return output.getvalue()


async def _keep_uploading(bot: Bot, chat_id: int, stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        try:
            await bot.send_chat_action(chat_id=chat_id, action="upload_photo")
        except Exception:
            pass
        try:
            await asyncio.wait_for(asyncio.shield(stop_event.wait()), timeout=4.0)
        except asyncio.TimeoutError:
            pass


def _friendly_error(e: Exception) -> str:
    """Return a short user-friendly error description without internal URLs or paths."""
    msg = str(e)
    # Handle 503 Service Unavailable specifically
    if "503" in msg or "Service Unavailable" in msg:
        return "Сервис генерации временно недоступен (503)"
    # Handle 400 Bad Request specifically
    if "400" in msg or "Bad Request" in msg:
        return "Неверный запрос к нейросети (400). Попробуйте другой стиль или повторите позже."
    # Hide any URL (starts with http)
    if "http" in msg:
        return "Нейросеть не ответила вовремя"
    # Timeout errors
    if "timeout" in msg.lower() or "TimeoutError" in type(e).__name__:
        return "Превышен лимит ожидания"
    # Connection errors
    if "connect" in msg.lower() or "ClientConnector" in type(e).__name__:
        return "Ошибка соединения"
    # Generic fallback — show short message without URLs
    clean = msg.split("\n")[0][:80]
    return clean if clean else "Неизвестная ошибка"


async def _try_get_template_postcard(occasion_text: str, addressee: str, bot: Bot) -> bytes | None:
    """
    Try to get a template postcard for the given occasion.
    Returns image bytes if successful, None otherwise.
    """
    occasion_lower = occasion_text.lower()
    template_ids = _OCCASION_TO_TEMPLATE.get(occasion_lower, [])
    
    if not template_ids:
        return None
    
    # Try each template ID until one works
    for template_id in template_ids:
        try:
            file_id = get_template_file_id(template_id)
            if not file_id:
                logger.warning(f"Template {template_id} not uploaded yet")
                continue
            
            # Get file info from Telegram
            file_info = await bot.get_file(file_id)
            if not file_info or not file_info.file_path:
                logger.warning(f"Failed to get file info for template {template_id}")
                continue
            
            # Download the file
            file_url = f"https://api.telegram.org/file/bot{bot.token}/{file_info.file_path}"
            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(file_url) as resp:
                    if resp.status == 200:
                        image_bytes = await resp.read()
                        logger.info(f"Successfully loaded template postcard {template_id}")
                        return image_bytes
                    else:
                        logger.warning(f"Failed to download template {template_id}: HTTP {resp.status}")
        except Exception as e:
            logger.error(f"Error loading template {template_id}: {e}")
            continue
    
    return None


async def _apply_template_text(image_bytes: bytes, addressee: str, occasion_text: str, font_name: str, is_custom: bool) -> bytes:
    """Apply text overlay to a template postcard."""
    text_to_draw = format_image_text(addressee, occasion_text, is_custom)
    return apply_text_to_image(image_bytes, text_to_draw, font_name)


async def generate_postcard(
    chat_id: int, message: types.Message, payload: dict, bot: Bot
):
    """Generate postcard synchronously using Provod.ai API with template fallback."""
    occasion = payload["occasion"]
    style = payload["style"]
    font_name = payload.get("font", "Comfortaa")
    text_mode = payload.get("text_mode", "ai")
    text_input = payload["text_input"]
    addressee = payload.get("addressee", text_input)

    caption_for_db = text_input.strip()

    wait_msg = await message.answer(
        "⏳ Генерирую открытку... Пожалуйста, подождите."
    )

    try:
        is_custom = occasion.startswith(CUSTOM_OCCASION_PREFIX)
        occasion_text = (
            occasion[len(CUSTOM_OCCASION_PREFIX):].strip()
            if is_custom
            else next(
                (v for k, v in OCCASION_TEXT_MAP.items() if k in occasion), "праздник"
            )
        )

        logger.info(f"POSTCARD: mode={text_mode} occasion='{occasion_text}' addressee='{addressee}'")

        prompt_template = STYLE_PROMPT_MAP.get(style, STYLE_PROMPT_MAP["Минимализм"])
        image_prompt = prompt_template.format(occasion=occasion_text)

        # Generate caption if needed
        if text_mode == "ai":
            caption_for_db = await safe_greeting(
                addressee=addressee,
                occasion_text=occasion_text,
                context=text_input,
                timeout_secs=15.0,
            )
            # AI может включить имя адресата в текст, тогда инлайн подставит его дважды
            caption_for_db = _strip_addressee_from_caption(caption_for_db, addressee)
            logger.info(f"POSTCARD: caption='{caption_for_db[:80]}'")
            # Сохраняем метаданные, чтобы ИИ мог перегенерировать текст позже
            card_meta = {
                "occasion": occasion_text,
                "addressee": addressee,
                "context": text_input,
                "text_mode": text_mode,
            }
        else:
            caption_for_db = text_input.strip()
            card_meta = {
                "occasion": occasion_text,
                "addressee": addressee,
                "context": text_input,
                "text_mode": text_mode,
            }

        # Try to generate image with AI
        image_bytes = None
        used_template = False
        try:
            image_bytes = await generate_image_sync(image_prompt)
        except Exception as e:
            logger.warning(f"AI image generation failed, trying template fallback: {e}")
            # Try to get a template postcard as fallback
            template_bytes = await _try_get_template_postcard(occasion_text, addressee, bot)
            if template_bytes:
                image_bytes = await _apply_template_text(template_bytes, addressee, occasion_text, font_name, is_custom)
                used_template = True
                logger.info("Successfully used template postcard as fallback")
            else:
                # Re-raise the original error if no template available
                raise
        
        if image_bytes is None:
            raise Exception("Failed to generate or retrieve any image")
        
        # Apply text overlay if not already done (for AI-generated images)
        if not used_template:
            text_to_draw = format_image_text(addressee, occasion_text, is_custom)
            logger.info(f"POSTCARD: applying text '{text_to_draw}'")
            final_img_bytes = apply_text_to_image(image_bytes, text_to_draw, font_name)
        else:
            final_img_bytes = image_bytes
        
        # Delete waiting message
        try:
            await bot.delete_message(chat_id=chat_id, message_id=wait_msg.message_id)
        except Exception:
            pass
        
        # Send postcard
        if used_template:
            pm_caption = (
                f"..., {caption_for_db}\n\n"
                f"\U0001f4a1 <b>Открытка готова!</b> (использован шаблон)\n"
                f"Нажмите кнопку ниже, чтобы отправить её в любой чат "
                f"без набора имени бота."
            )
        else:
            pm_caption = (
                f"..., {caption_for_db}\n\n"
                f"\U0001f4a1 <b>Открытка готова!</b>\n"
                f"Нажмите кнопку ниже, чтобы отправить её в любой чат "
                f"без набора имени бота."
            )
        
        msg = await bot.send_photo(
            chat_id=chat_id,
            photo=BufferedInputFile(final_img_bytes, filename="postcard.jpg"),
            caption=pm_caption,
            parse_mode="HTML",
            reply_markup=build_postcard_actions_keyboard(addressee, postcard_index=0),
        )
        
        if msg and msg.photo:
            save_postcard(chat_id, msg.photo[-1].file_id, caption_for_db, **card_meta)
        
        increment_generations()
        add_credits(chat_id, -1)
        
        credits = get_credits(chat_id)
        await bot.send_message(
            chat_id=chat_id,
            text=f"Осталось бесплатных открыток: <b>{credits}</b>",
            parse_mode="HTML",
        )
        
        logger.info(f"POSTCARD: sent successfully to chat_id={chat_id} (template={used_template})")

    except Exception as e:
        logger.error(f"generate_postcard error: {e}", exc_info=True)
        friendly = _friendly_error(e)
        await wait_msg.edit_text(
            f"\U0001f614 Не удалось создать открытку.\n"
            f"<b>Причина:</b> {friendly}\n"
            f"Ваш кредит <b>не списан</b>. Попробуйте ещё раз.",
            parse_mode="HTML",
        )
        set_user_state(
            chat_id,
            {"occasion": None, "style": None, "font": None, "text_mode": None,
             "ai_context": None, "addressee": None},
        )


async def process_kie_callback(
    task_id: str,
    state: str,
    result_json: dict,
    fail_msg: str | None,
    bot: Bot,
) -> bool:
    """Process Kie.ai callback and send postcard to user.
    
    Returns:
        True if processed successfully, False otherwise
    """
    from bot.database import get_pending_image_task
    
    # Get saved context
    task_data = get_pending_image_task(task_id)
    if not task_data:
        logger.warning(f"KIE CALLBACK: no data found for taskId={task_id}")
        return False
    
    chat_id = task_data["chat_id"]
    message_id = task_data["message_id"]
    payload = task_data["payload"]
    caption_for_db = task_data["caption_for_db"]
    
    logger.info(f"KIE CALLBACK: processing taskId={task_id}, state={state}, chat_id={chat_id}")
    
    try:
        if state == "success":
            result_urls = result_json.get("resultUrls", [])
            if not result_urls:
                logger.error(f"KIE CALLBACK: no resultUrls in response")
                await bot.edit_message_text(
                    "❌ Ошибка: нет URL изображения",
                    chat_id=chat_id,
                    message_id=message_id,
                )
                return False
            
            image_url = result_urls[0]
            logger.info(f"KIE CALLBACK: downloading image from {image_url}")
            
            # Download image
            image_bytes = await download_image(image_url)
            
            # Apply text overlay
            addressee = payload.get("addressee", payload["text_input"])
            occasion = payload["occasion"]
            font_name = payload.get("font", "Comfortaa")
            
            is_custom = occasion.startswith(CUSTOM_OCCASION_PREFIX)
            occasion_text = (
                occasion[len(CUSTOM_OCCASION_PREFIX):].strip()
                if is_custom
                else next(
                    (v for k, v in OCCASION_TEXT_MAP.items() if k in occasion), "праздник"
                )
            )
            
            text_to_draw = format_image_text(addressee, occasion_text, is_custom)
            logger.info(f"KIE CALLBACK: applying text '{text_to_draw}'")
            final_img_bytes = apply_text_to_image(image_bytes, text_to_draw, font_name)
            
            # Delete waiting message
            try:
                await bot.delete_message(chat_id=chat_id, message_id=message_id)
            except Exception:
                pass
            
            # Send postcard
            pm_caption = (
                f"..., {caption_for_db}\n\n"
                f"\U0001f4a1 <b>Открытка готова!</b>\n"
                f"Чтобы отправить её с именем, напишите в любом чате:\n"
                f"<code>@pozdravish_bot Имя</code>"
            )
            
            msg = await bot.send_photo(
                chat_id=chat_id,
                photo=BufferedInputFile(final_img_bytes, filename="postcard.jpg"),
                caption=pm_caption,
                parse_mode="HTML",
            )
            
            if msg and msg.photo:
                save_postcard(chat_id, msg.photo[-1].file_id, caption_for_db,
                              occasion=occasion_text, addressee=addressee,
                              context=payload.get('text_input'),
                              text_mode=payload.get('text_mode', 'ai'))
            
            increment_generations()
            add_credits(chat_id, -1)
            
            credits = get_credits(chat_id)
            await bot.send_message(
                chat_id=chat_id,
                text=f"Осталось бесплатных открыток: <b>{credits}</b>",
                parse_mode="HTML",
            )
            
            logger.info(f"KIE CALLBACK: postcard sent successfully to chat_id={chat_id}")
            return True
            
        elif state == "fail":
            logger.error(f"KIE CALLBACK: generation failed: {fail_msg}")
            await bot.edit_message_text(
                f"\U0001f614 Нейросеть не смогла сгенерировать открытку.\n"
                f"Ваш кредит <b>не списан</b>. Попробуйте ещё раз.",
                chat_id=chat_id,
                message_id=message_id,
                parse_mode="HTML",
            )
            return False
        
        else:
            logger.warning(f"KIE CALLBACK: unexpected state={state}")
            return False
            
    except Exception as e:
        logger.error(f"KIE CALLBACK: error processing callback: {e}", exc_info=True)
        try:
            await bot.edit_message_text(
                f"\U0001f614 Ошибка при обработке результата.\n"
                f"Ваш кредит <b>не списан</b>.",
                chat_id=chat_id,
                message_id=message_id,
                parse_mode="HTML",
            )
        except Exception:
            pass
        return False
