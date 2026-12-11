import json
from upstash_redis import Redis
from bot.config import FREE_CREDITS

# We assume Upstash Redis REST URL and token are in environment variables
# UPSTASH_REDIS_REST_URL
# UPSTASH_REDIS_REST_TOKEN
kv = Redis.from_env()


# ---------------------------------------------------------------------------
# Key helpers
# ---------------------------------------------------------------------------

def credits_key(user_id: int) -> str:
    return f"user:{user_id}:credits"

def state_key(user_id: int) -> str:
    return f"user:{user_id}:state"

def pending_key(user_id: int) -> str:
    return f"user:{user_id}:pending_generation"

def postcards_key(user_id: int) -> str:
    return f"user:{user_id}:postcards"

def editing_postcard_key(user_id: int) -> str:
    return f"user:{user_id}:editing_postcard"

def regen_postcard_key(user_id: int) -> str:
    return f"user:{user_id}:regen_postcard"

# Saved postcard metadata for AI regeneration.
# Stored alongside each postcard (as a JSON sub‑object) so that the
# "re‑generate with AI" feature can produce a fresh caption without
# asking the user for extra details.
def postcard_metadata_key(file_id: str) -> str:
    return f"postcard_meta:{file_id}"


def save_postcard(user_id: int, file_id: str, caption: str,
                  occasion: str | None = None,
                  addressee: str | None = None,
                  context: str | None = None,
                  text_mode: str | None = None) -> None:
    """Saves a generated postcard to the user's personal gallery (max 5).

    Optional metadata fields are stored so that the AI can later re‑generate
    the caption without asking the user for extra information.
    """
    key = postcards_key(user_id)
    existing = kv.get(key)

    if existing:
        if isinstance(existing, str):
            try:
                cards = json.loads(existing)
            except Exception:
                cards = []
        else:
            cards = cards = []
    else:
        cards = []

    # Build the new card entry (newest first).
    card = {
        "file_id": file_id,
        "caption": caption,
    }
    if occasion is not None:
        card["occasion"] = occasion
    if addressee is not None:
        card["addressee"] = addressee
    if context is not None:
        card["context"] = context
    if text_mode is not None:
        card["text_mode"] = text_mode

    cards.insert(0, card)
    cards = cards[:5]  # Keep only the most recent 5
    kv.set(key, json.dumps(cards, ensure_ascii=False))


def get_postcards(user_id: int) -> list:
    """Returns the user's saved postcards (newest first, max 5).

    Each card dict may contain the optional fields:
        occasion, addressee, context, text_mode
    in addition to ``file_id`` and ``caption``.
    """
    key = postcards_key(user_id)
    val = kv.get(key)
    if val:
        if isinstance(val, str):
            try:
                return json.loads(val)
            except Exception:
                return []
        return val
    return []


def update_postcard_caption(user_id: int, file_id: str, new_caption: str) -> bool:
    """Replace caption of a saved postcard identified by file_id.

    file_id (а не индекс в списке) — стабильный идентификатор: индексы
    сдвигаются, когда появляется новая открытка.
    """
    cards = get_postcards(user_id)
    for card in cards:
        if card.get("file_id") == file_id:
            card["caption"] = new_caption
            kv.set(postcards_key(user_id), json.dumps(cards, ensure_ascii=False))
            return True
    return False

def template_file_id_key(template_id: str) -> str:
    """Global Redis key for a template's Telegram file_id."""
    return f"template:file_id:{template_id}"

def pending_image_key(task_id: str) -> str:
    """Redis key for storing pending image generation task data."""
    return f"pending_image:{task_id}"

def paid_charge_key(telegram_payment_charge_id: str) -> str:
    """Redis key marking a Telegram payment as processed (idempotency)."""
    return f"paid_charge:{telegram_payment_charge_id}"


# ---------------------------------------------------------------------------
# Credits
# ---------------------------------------------------------------------------

def get_credits(user_id: int) -> int:
    val = kv.get(credits_key(user_id))
    if val is None:
        kv.set(credits_key(user_id), FREE_CREDITS)
        return FREE_CREDITS
    return int(val)

def add_credits(user_id: int, amount: int) -> int:
    key = credits_key(user_id)
    # Ensure key exists before atomic INCRBY (new users initialised by get_credits)
    if kv.get(key) is None:
        kv.set(key, FREE_CREDITS)
    new_val = int(kv.incrby(key, amount))
    if new_val < 0:
        # Roll back below-zero result to 0
        kv.incrby(key, -new_val)
        return 0
    return new_val


# ---------------------------------------------------------------------------
# User state (FSM stored in Redis — survives Vercel cold starts)
# ---------------------------------------------------------------------------

def set_user_state(user_id: int, state: dict):
    kv.set(state_key(user_id), json.dumps(state))

def get_user_state(user_id: int) -> dict:
    val = kv.get(state_key(user_id))
    if not val:
        return {}
    if isinstance(val, str):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return {}
    if isinstance(val, dict):
        return val
    return {}


# ---------------------------------------------------------------------------
# Pending generation (saved when user runs out of credits mid-flow)
# ---------------------------------------------------------------------------

def save_pending(user_id: int, payload: dict):
    kv.set(pending_key(user_id), json.dumps(payload))

def pop_pending(user_id: int) -> dict:
    val = kv.get(pending_key(user_id))
    if val:
        kv.delete(pending_key(user_id))
        if isinstance(val, str):
            try:
                return json.loads(val)
            except Exception:
                pass
        if isinstance(val, dict):
            return val
    return None


# ---------------------------------------------------------------------------
# Statistics & Analytics
# ---------------------------------------------------------------------------

def record_new_user(user_id: int):
    kv.sadd("stats:users", user_id)

def get_all_users() -> list:
    """Returns a list of all user IDs that have started the bot."""
    return [int(uid) for uid in kv.smembers("stats:users")]

def is_user_exists(user_id: int) -> bool:
    return kv.sismember("stats:users", user_id)

def get_total_users() -> int:
    return kv.scard("stats:users")

def increment_generations():
    kv.incr("stats:generations")

def get_total_generations() -> int:
    val = kv.get("stats:generations")
    return int(val) if val else 0

def record_payment(amount_rub: int):
    kv.incrby("stats:revenue", amount_rub)

def get_total_revenue() -> int:
    val = kv.get("stats:revenue")
    return int(val) if val else 0


# ---------------------------------------------------------------------------
# Payment idempotency
#
# Telegram may redeliver the same `successful_payment` update (webhook retries,
# Vercel cold starts, user re-sent update). `telegram_payment_charge_id` is
# unique per successful payment, so we use it as the idempotency key.
# SET NX is atomic: only the first delivery gets True and credits the user.
# ---------------------------------------------------------------------------

def claim_payment_charge(telegram_payment_charge_id: str, ttl: int = 30 * 24 * 3600) -> bool:
    """Atomically claim a payment charge.

    Returns:
        True  — charge is new and now marked as processed (proceed with crediting).
        False — charge was already processed before (skip crediting).
    """
    if not telegram_payment_charge_id:
        # Without a charge id we cannot deduplicate; process as before.
        return True
    key = paid_charge_key(telegram_payment_charge_id)
    # upstash-redis returns "OK" on success or None when NX did not apply.
    result = kv.set(key, "1", nx=True, ex=ttl)
    return result is not None


def release_payment_charge(telegram_payment_charge_id: str) -> None:
    """Release a claimed charge so a later retry can be processed again.

    Used if crediting fails after the claim, to avoid losing a paid purchase.
    """
    if telegram_payment_charge_id:
        kv.delete(paid_charge_key(telegram_payment_charge_id))


# ---------------------------------------------------------------------------
# User inline-mode postcards (personal gallery, max 5)
# ---------------------------------------------------------------------------

def save_postcard(user_id: int, file_id: str, caption: str,
                  occasion: str | None = None,
                  addressee: str | None = None,
                  context: str | None = None,
                  text_mode: str | None = None) -> None:
    """Saves a generated postcard to the user's personal gallery (max 5).

    Optional metadata fields are stored so that the AI can later re‑generate
    the caption without asking the user for extra information.
    """
    key = postcards_key(user_id)
    existing = kv.get(key)

    if existing:
        if isinstance(existing, str):
            try:
                cards = json.loads(existing)
            except Exception:
                cards = []
        else:
            cards = existing
    else:
        cards = []

    # Build the new card entry (newest first).
    card = {
        "file_id": file_id,
        "caption": caption,
    }
    if occasion is not None:
        card["occasion"] = occasion
    if addressee is not None:
        card["addressee"] = addressee
    if context is not None:
        card["context"] = context
    if text_mode is not None:
        card["text_mode"] = text_mode

    cards.insert(0, card)
    cards = cards[:5]  # Keep only the most recent 5
    kv.set(key, json.dumps(cards, ensure_ascii=False))

def get_postcards(user_id: int) -> list:
    """Returns the user's saved postcards (newest first, max 5)."""
    key = postcards_key(user_id)
    val = kv.get(key)
    if val:
        if isinstance(val, str):
            try:
                return json.loads(val)
            except Exception:
                return []
        return val
    return []


def update_postcard_caption(user_id: int, file_id: str, new_caption: str) -> bool:
    """Replace caption of a saved postcard identified by file_id.

    file_id (а не индекс в списке) — стабильный идентификатор: индексы
    сдвигаются, когда появляется новая открытка.
    """
    cards = get_postcards(user_id)
    for card in cards:
        if card.get("file_id") == file_id:
            card["caption"] = new_caption
            kv.set(postcards_key(user_id), json.dumps(cards, ensure_ascii=False))
            return True
    return False


def delete_postcard(user_id: int, file_id: str) -> bool:
    """Удаляет сохранённую открытку пользователя по file_id.

    Возвращает True, если открытка найдена и удалена. Кредиты при удалении
    не возвращаются: открытка уже была сгенерирована и использована.
    """
    cards = get_postcards(user_id)
    remaining = [card for card in cards if card.get("file_id") != file_id]
    if len(remaining) == len(cards):
        return False

    if remaining:
        kv.set(postcards_key(user_id), json.dumps(remaining, ensure_ascii=False))
    else:
        kv.delete(postcards_key(user_id))
    return True


# ---------------------------------------------------------------------------
# Editing a saved postcard caption
#
# Когда пользователь нажал «Изменить текст», мы запоминаем, какую открытку
# (по file_id) он редактирует и в каком сообщении бота она показана —
# текст хранится отдельно от FSM создания открытки, чтобы не ломать flow.
# TTL 10 минут: если пользователь ушёл, состояние само истечёт.
# ---------------------------------------------------------------------------

def set_editing_postcard(user_id: int, file_id: str, chat_id: int | None = None,
                         message_id: int | None = None, source_caption: str | None = None,
                         source_message_caption: str | None = None,
                         ttl: int = 600) -> None:
    kv.setex(editing_postcard_key(user_id), ttl, json.dumps({
        "file_id": file_id,
        "chat_id": chat_id,
        "message_id": message_id,
        "source_caption": source_caption,
        "source_message_caption": source_message_caption,
    }, ensure_ascii=False))


def get_editing_postcard(user_id: int) -> dict | None:
    """Return {'file_id', 'chat_id', 'message_id', 'source_caption'} or None."""
    val = kv.get(editing_postcard_key(user_id))
    if isinstance(val, bytes):
        val = val.decode("utf-8", errors="ignore")
    if not val:
        return None
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return None
    if isinstance(val, dict):
        return val
    return None


def clear_editing_postcard(user_id: int) -> None:
    kv.delete(editing_postcard_key(user_id))


def set_regen_postcard(user_id: int, file_id: str) -> None:
    """Запоминает открытку, для которой запрошена перегенерация текста через ИИ."""
    kv.set(regen_postcard_key(user_id), json.dumps({
        "file_id": file_id,
    }))


def get_regen_postcard(user_id: int) -> dict | None:
    """Return {'file_id'} or None."""
    val = kv.get(regen_postcard_key(user_id))
    if isinstance(val, bytes):
        val = val.decode("utf-8", errors="ignore")
    if not val:
        return None
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return None
    if isinstance(val, dict):
        return val
    return None


def clear_regen_postcard(user_id: int) -> None:
    kv.delete(regen_postcard_key(user_id))


# ---------------------------------------------------------------------------
# Template postcards — global, not per-user
#
# Telegram file_ids for the 4 permanent template images are stored once
# (via /upload_templates admin command) and reused indefinitely.
# Key format:  template:file_id:{template_id}
#              e.g.  template:file_id:template-1
# ---------------------------------------------------------------------------

def set_template_file_id(template_id: str, file_id: str) -> None:
    """Persist a Telegram file_id for a template image.

    Called once by the /upload_templates admin command after the image
    is uploaded to Telegram.  The file_id is stable and never expires.
    """
    kv.set(template_file_id_key(template_id), file_id)


def get_template_file_id(template_id: str) -> str | None:
    """Return the stored Telegram file_id for a template, or None if not uploaded yet."""
    val = kv.get(template_file_id_key(template_id))
    # Upstash may return bytes or str depending on client version
    if isinstance(val, bytes):
        return val.decode()
    return val  # str or None


def get_all_template_file_ids() -> dict[str, str | None]:
    """Return a mapping of template_id → file_id for all templates.

    Useful for the /upload_templates status report and health checks.
    Values are None for templates that haven't been uploaded yet.
    """
    from bot.config import TEMPLATE_POSTCARDS
    return {
        tmpl["id"]: get_template_file_id(tmpl["id"])
        for tmpl in TEMPLATE_POSTCARDS
    }


def templates_are_ready() -> bool:
    """Return True only if all template file_ids are present in Redis.

    Used by the inline handler to decide whether to show templates or
    fall back to the switch_pm prompt.
    """
    return all(get_all_template_file_ids().values())


# ---------------------------------------------------------------------------
# Pending image generation tasks (async callback workflow)
# ---------------------------------------------------------------------------

def save_pending_image_task(task_id: str, data: dict, ttl: int = 900) -> None:
    """Save pending image generation task data.

    Args:
        task_id: Kie.ai task ID
        data: Dictionary containing:
            - chat_id: Telegram chat ID
            - message_id: ID of the waiting message
            - payload: Generation parameters (occasion, style, font, etc.)
            - caption_for_db: Generated or user-provided caption
        ttl: Time to live in seconds (default 15 minutes)
    """
    key = pending_image_key(task_id)
    kv.setex(key, ttl, json.dumps(data))


def get_pending_image_task(task_id: str) -> dict | None:
    """Retrieve and delete pending image generation task data.
    
    Returns:
        Dictionary with task data or None if not found
    """
    key = pending_image_key(task_id)
    val = kv.get(key)
    if val:
        kv.delete(key)
        if isinstance(val, str):
            try:
                return json.loads(val)
            except Exception:
                return None
        if isinstance(val, dict):
            return val
    return None
