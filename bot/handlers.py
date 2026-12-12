import os
import html
import asyncio
import logging
import traceback as tb
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, CommandStart
from aiogram.types import LabeledPrice, PreCheckoutQuery, CallbackQuery, BufferedInputFile, InlineQueryResultCachedPhoto
from aiogram.utils.deep_linking import create_start_link

from bot.config import ADMIN_ID, OCCASIONS, STYLES, FONTS_LIST, PACKAGES, YUKASSA_TOKEN, MAX_CUSTOM_TEXT_LENGTH, TEMPLATE_POSTCARDS
from bot.database import (
    kv, credits_key, get_credits, set_user_state, get_user_state,
    add_credits, pending_key, pop_pending, save_pending,
    record_new_user, get_total_users, get_total_generations,
    get_total_revenue, record_payment, get_all_users, is_user_exists,
    get_postcards, claim_payment_charge, release_payment_charge,
    update_postcard_caption, delete_postcard, set_editing_postcard, get_editing_postcard,
    clear_editing_postcard,
    set_regen_postcard, get_regen_postcard, clear_regen_postcard
)
from bot.keyboards import (
    build_occasion_keyboard, build_style_keyboard,
    build_font_keyboard, build_packages_keyboard, build_text_mode_keyboard,
    build_edit_caption_keyboard, build_regenerate_ai_keyboard,
    build_postcard_caption_actions_keyboard,
    build_saved_postcard_actions_keyboard
)
from bot.services import generate_postcard, safe_greeting, _strip_addressee_from_caption

logger = logging.getLogger(__name__)

REFERRAL_BONUS_INVITER = 2
REFERRAL_BONUS_INVITEE = 1

DEFAULT_STATE = {
    "occasion": None,
    "style": None,
    "font": None,
    "text_mode": None,
    "ai_context": None,
    "addressee": None,
}


def register_handlers(dp: Dispatcher, bot: Bot):

    # ---------------- GLOBAL ERROR HANDLER ----------------

    @dp.error()
    async def global_error_handler(event: types.ErrorEvent):
        logger.error(
            f"Handler error on update {event.update.update_id}: "
            f"{type(event.exception).__name__}: {event.exception}",
            exc_info=event.exception,
        )

    # ---------------- ADMIN PANEL ----------------

    @dp.message(Command("stats"))
    async def admin_stats(message: types.Message):
        if message.chat.id != ADMIN_ID:
            return
        users = get_total_users()
        generations = get_total_generations()
        revenue = get_total_revenue()
        text = (
            f"📊 <b>Статистика проекта:</b>\n\n"
            f"👥 Всего пользователей: <b>{users}</b>\n"
            f"🖼 Сгенерировано открыток: <b>{generations}</b>\n"
            f"💰 Общая выручка: <b>{revenue} руб.</b>"
        )
        await message.answer(text, parse_mode="HTML")

    @dp.message(Command("broadcast"))
    async def admin_broadcast(message: types.Message):
        if message.chat.id != ADMIN_ID:
            return
        text_to_send = message.text.replace("/broadcast", "").strip()
        if not text_to_send:
            await message.answer("Использование: `/broadcast Ваш текст для рассылки`", parse_mode="Markdown")
            return
        users = get_all_users()
        if not users:
            await message.answer("В базе нет пользователей для рассылки.")
            return
        await message.answer(f"⏳ Начинаю рассылку для {len(users)} пользователей...")
        success, failed = 0, 0
        for uid in users:
            try:
                await bot.send_message(uid, text_to_send, parse_mode=None)
                success += 1
                await asyncio.sleep(0.05)
            except Exception as e:
                failed += 1
                logger.warning(f"Failed to send broadcast to {uid}: {e}")
        await message.answer(
            f"✅ <b>Рассылка завершена!</b>\n\nУспешно: {success}\nОшибок: {failed}",
            parse_mode="HTML"
        )

    @dp.message(Command("reset"))
    async def reset_credits(message: types.Message):
        if message.chat.id != ADMIN_ID:
            return
        kv.delete(credits_key(message.chat.id))
        await message.answer("🔄 Счетчик сброшен! Теперь снова доступно 3 бесплатные открытки.")

    @dp.message(Command("clear_state"))
    async def clear_user_state(message: types.Message):
        chat_id = message.chat.id
        set_user_state(chat_id, DEFAULT_STATE.copy())
        await message.answer("🧹 Состояние очищено. Начните заново с /start")

    @dp.message(Command("upload_templates"))
    async def upload_templates(message: types.Message):
        """Admin command to upload template postcard images and save their file_ids.

        Usage:
        1. Send a photo with caption matching template id: template-1, template-2, template-3, or template-4
        2. Bot saves file_id to Redis and confirms.
        3. After all 4 are uploaded, templates appear in inline mode.
        """
        if message.chat.id != ADMIN_ID:
            return

        if not message.photo:
            # Show current status
            from bot.database import get_all_template_file_ids
            status = get_all_template_file_ids()
            text = "📋 <b>Статус шаблонов:</b>\n\n"
            for tid, fid in status.items():
                text += f"{tid}: {'✅ ' + fid[:30] + '...' if fid else '❌ не загружен'}\n"
            text += "\n<b>Как загрузить:</b> отправьте фото с подписью (caption) = id шаблона:\n"
            text += "<code>template-1</code>, <code>template-2</code>, <code>template-3</code>, <code>template-4</code>"
            await message.answer(text, parse_mode="HTML")
            return

        # Get template_id from caption
        template_id = (message.caption or "").strip()
        valid_ids = {"template-1", "template-2", "template-3", "template-4"}
        if template_id not in valid_ids:
            await message.answer(
                f"❌ Неверный template_id: <code>{template_id}</code>\n"
                f"Допустимые: {', '.join(valid_ids)}",
                parse_mode="HTML"
            )
            return

        # Get largest photo file_id
        file_id = message.photo[-1].file_id

        # Save to Redis
        from bot.database import set_template_file_id
        set_template_file_id(template_id, file_id)

        await message.answer(
            f"✅ <b>Шаблон сохранён!</b>\n"
            f"ID: <code>{template_id}</code>\n"
            f"file_id: <code>{file_id[:40]}...</code>",
            parse_mode="HTML"
        )

    # ---------------- INLINE MODE ----------------

    @dp.inline_query()
    async def inline_query_handler(inline_query: types.InlineQuery):
        try:
            name = inline_query.query.strip()
            user_id = inline_query.from_user.id
            logger.info(f"INLINE QUERY: user_id={user_id}, query='{name}'")

            results = []
            logger.info(f"INLINE: TEMPLATE_POSTCARDS count={len(TEMPLATE_POSTCARDS)}")
            for idx, tmpl in enumerate(TEMPLATE_POSTCARDS):
                # Get file_id from Redis (uploaded via /upload_templates)
                from bot.database import get_template_file_id
                file_id = get_template_file_id(tmpl["id"]) or ""
                logger.info(f"INLINE: tmpl[{idx}] id={tmpl.get('id')} file_id_len={len(file_id)}")
                if not file_id:
                    continue
                base_caption = (tmpl.get("caption") or "").strip()
                # При пустом запросе не подставляем «...,» — отдаём открытку как есть,
                # чтобы панель @-результатов выглядела аккуратно.
                if name:
                    final_caption = f"{name}, {base_caption}"
                else:
                    final_caption = base_caption
                results.append(
                    InlineQueryResultCachedPhoto(
                        id=f"tmpl-{idx}",
                        photo_file_id=file_id,
                        caption=final_caption,
                    )
                )
                logger.info(f"INLINE: added tmpl-{idx} ok")

            logger.info(f"INLINE: fetching postcards for user_id={user_id}")
            postcards = get_postcards(user_id)
            logger.info(f"INLINE: postcards count={len(postcards)}")
            
            # Фильтруем битые file_id (пустые или слишком короткие)
            valid_postcards = []
            for pc in postcards:
                fid = pc.get("file_id", "")
                if fid and len(fid) > 50:  # реальные file_id длиннее 50 символов
                    valid_postcards.append(pc)
                else:
                    logger.warning(f"INLINE: skipping invalid file_id={fid!r} for user {user_id}")
            
            if len(valid_postcards) != len(postcards):
                logger.info(f"INLINE: filtered {len(postcards) - len(valid_postcards)} invalid postcards")
                # Обновляем Redis, сохраняя только валидные
                from bot.database import kv
                key = f"user:{user_id}:postcards"
                import json
                kv.set(key, json.dumps(valid_postcards, ensure_ascii=False))
            
            postcards = valid_postcards
            for idx, pc in enumerate(postcards):
                caption_text = (pc.get("caption") or "").strip()
                if name:
                    final_caption = f"{name}, {caption_text}"
                else:
                    final_caption = caption_text
                results.append(
                    InlineQueryResultCachedPhoto(
                        id=f"user-{idx}",
                        photo_file_id=pc["file_id"],
                        caption=final_caption,
                    )
                )

            logger.info(f"INLINE RESULTS: {len(results)} items total")

            if not results:
                await inline_query.answer(
                    results=[],
                    cache_time=1,
                    is_personal=True,
                    switch_pm_text="✨ Создать открытку",
                    switch_pm_parameter="create",
                )
                return

            await inline_query.answer(
                results,
                cache_time=1,
                is_personal=True,
                switch_pm_text="➕ Создать ещё",
                switch_pm_parameter="create",
            )
            logger.info("INLINE: answer sent successfully")

        except Exception:
            logger.info(f"INLINE ERROR:\n{tb.format_exc()}")
            try:
                await inline_query.answer(
                    results=[],
                    cache_time=1,
                    is_personal=True,
                    switch_pm_text="✨ Создать открытку",
                    switch_pm_parameter="create",
                )
            except Exception:
                pass

    # ---------------- USER FLOW ----------------

    @dp.message(CommandStart())
    async def start(message: types.Message):
        chat_id = message.chat.id
        args = message.text.split()
        referral_text = ""
        if not is_user_exists(chat_id):
            record_new_user(chat_id)
            if len(args) > 1 and args[1].isdigit():
                inviter_id = int(args[1])
                if inviter_id != chat_id:
                    add_credits(chat_id, REFERRAL_BONUS_INVITEE)
                    referral_text = (
                        f"🎉 <b>Вы перешли по приглашению!</b>\n"
                        f"Вам начислен дополнительный <b>+{REFERRAL_BONUS_INVITEE} кредит</b>.\n\n"
                    )
                    try:
                        add_credits(inviter_id, REFERRAL_BONUS_INVITER)
                        await bot.send_message(
                            inviter_id,
                            f"🎁 <b>По вашей ссылке зарегистрировался друг!</b>\n"
                            f"Вам начислено <b>+{REFERRAL_BONUS_INVITER} кредита</b>.",
                            parse_mode="HTML",
                        )
                    except Exception as e:
                        logger.error(f"Failed to notify inviter {inviter_id}: {e}")
        set_user_state(chat_id, DEFAULT_STATE.copy())
        clear_editing_postcard(chat_id)
        credits = get_credits(chat_id)
        welcome_text = (
            f"Привет! Я делаю поздравления с ИИ 😃🙌🏼\n\n"
            f"{referral_text}"
            f"🎁 Вам доступно <b>{credits}</b> бесплатных открыток.\n"
            f"Выберите повод:"
        )
        await message.answer(welcome_text, reply_markup=build_occasion_keyboard(), parse_mode="HTML")

    @dp.message(Command("referral"))
    async def get_referral_link(message: types.Message):
        chat_id = message.chat.id
        link = await create_start_link(bot, str(chat_id), encode=False)
        text = (
            f"🤝 <b>Приглашайте друзей и получайте бесплатные открытки!</b>\n\n"
            f"За каждого нового друга, который запустит бота по вашей ссылке, "
            f"вы получите <b>+{REFERRAL_BONUS_INVITER} кредита</b>, "
            f"а ваш друг — <b>+{REFERRAL_BONUS_INVITEE} бонусный кредит</b>.\n\n"
            f"Ваша ссылка для приглашений:\n{link}"
        )
        await message.answer(text, parse_mode="HTML")

    @dp.message(Command("balance"))
    async def balance(message: types.Message):
        chat_id = message.chat.id
        credits = get_credits(chat_id)
        await message.answer(
            f"Осталось кредитов: <b>{credits}</b>\n\n"
            f"💡 Получить бесплатные кредиты можно пригласив друзей через команду /referral",
            parse_mode="HTML",
        )

    @dp.message(Command("mycards"))
    async def my_postcards(message: types.Message):
        """Список сохранённых открыток; под каждой — кнопки редактирования и отправки в чат."""
        chat_id = message.chat.id
        cards = get_postcards(chat_id)
        if not cards:
            await message.answer(
                "У вас пока нет сохранённых открыток. Создайте первую через /start."
            )
            return
        await message.answer("Ваши открытки (под каждой — кнопки «📤 Отправить в чат», «✏️ Изменить текст», «✨ Перегенерировать ИИ» и «🗑 Удалить»):")
        for idx, card in enumerate(cards):
            caption = (card.get("caption") or "").strip()
            shown = caption[:120] + ("…" if len(caption) > 120 else "")
            addressee = card.get("addressee", "")
            try:
                await message.answer_photo(
                    photo=card.get("file_id", ""),
                    caption=f"{idx + 1}. {shown}" if shown else f"{idx + 1}.",
                    reply_markup=build_saved_postcard_actions_keyboard(addressee, idx),
                )
            except Exception as e:
                logger.warning(f"mycards: failed to send card {idx} for {chat_id}: {e}")

    @dp.callback_query(F.data.startswith("edit_caption:"))
    async def edit_caption_start(query: CallbackQuery):
        """Нажата «Изменить текст»: запомнить открытку и попросить новый текст."""
        chat_id = query.message.chat.id
        try:
            idx = int(query.data.split(":", 1)[1])
        except (ValueError, IndexError):
            await query.answer("Некорректная кнопка.", show_alert=True)
            return
        cards = get_postcards(chat_id)
        if idx < 0 or idx >= len(cards):
            await query.answer(
                "Открытка не найдена. Откройте список командой /mycards.",
                show_alert=True,
            )
            return
        card = cards[idx]
        # Индексы сдвигаются при появлении новых открыток: подпись исходного
        # сообщения содержит caption именно той открытки, под которой кнопка, —
        # сверяемся с ней и при несовпадении ищем нужную карточку по тексту.
        msg_caption = query.message.caption or ""
        card_caption = card.get("caption") or ""
        if card_caption and msg_caption and card_caption not in msg_caption:
            for j, other in enumerate(cards):
                other_caption = other.get("caption") or ""
                if other_caption and other_caption in msg_caption:
                    idx, card = j, other
                    break
        set_editing_postcard(
            chat_id,
            card.get("file_id", ""),
            chat_id=chat_id,
            message_id=query.message.message_id,
            source_caption=card.get("caption") or "",
            source_message_caption=query.message.caption or "",
        )
        await query.answer()
        current = (card.get("caption") or "").strip()
        text = "✏️ <b>Изменить текст открытки</b>\n\n"
        if current:
            text += f"Текущий текст:\n<i>{html.escape(current)}</i>\n\n"
        text += (
            "Напишите новый текст одним сообщением (до 500 символов).\n\n"
            "⚠️ Пишите <b>без имени адресата</b> — при отправке в чат имя "
            "подставится автоматически, текст на самой картинке не меняется."
        )
        await query.message.answer(text, parse_mode="HTML")

    @dp.callback_query(F.data.startswith("regen_caption:"))
    async def regen_caption_start(query: CallbackQuery):
        """Нажата «Перегенерировать ИИ»: запомнить открытку и сгенерировать новый текст."""
        chat_id = query.message.chat.id
        try:
            idx = int(query.data.split(":", 1)[1])
        except (ValueError, IndexError):
            await query.answer("Некорректная кнопка.", show_alert=True)
            return
        cards = get_postcards(chat_id)
        if idx < 0 or idx >= len(cards):
            await query.answer(
                "Открытка не найдена. Откройте список командой /mycards.",
                show_alert=True,
            )
            return
        card = cards[idx]
        msg_caption = query.message.caption or ""
        card_caption = card.get("caption") or ""
        if card_caption and msg_caption and card_caption not in msg_caption:
            for j, other in enumerate(cards):
                other_caption = other.get("caption") or ""
                if other_caption and other_caption in msg_caption:
                    idx, card = j, other
                    break

        file_id = card.get("file_id", "")
        set_regen_postcard(chat_id, file_id)

        # Проверяем наличие метаданных для полной автогенерации
        occasion = card.get("occasion")
        addressee = card.get("addressee")
        context = card.get("context")
        text_mode = card.get("text_mode")

        if occasion and addressee and text_mode == "ai":
            # Метаданные есть — сразу генерируем
            await query.answer("✨ Генерирую новый текст...")
            try:
                new_caption = await safe_greeting(
                    addressee=addressee,
                    occasion_text=occasion,
                    context=context,
                    timeout_secs=15.0,
                )
                new_caption = _strip_addressee_from_caption(new_caption, addressee)
                if update_postcard_caption(chat_id, file_id, new_caption):
                    clear_regen_postcard(chat_id)
                    # Обновить подпись исходного сообщения
                    src_full = msg_caption
                    if card_caption and card_caption in src_full:
                        new_full = src_full.replace(card_caption, html.escape(new_caption), 1)
                    else:
                        new_full = f"..., {html.escape(new_caption)}"
                    try:
                        await bot.edit_message_caption(
                            chat_id=chat_id,
                            message_id=query.message.message_id,
                            caption=new_full,
                            parse_mode="HTML",
                        )
                    except Exception as e:
                        logger.warning(f"regen caption: failed to update source message: {e}")
                    await query.message.answer(
                        f"✅ Текст перегенерирован ИИ:\n<i>{html.escape(new_caption)}</i>\n\n"
                        f"Новый текст будет подставлен при отправке через @-панель.",
                        parse_mode="HTML",
                    )
                else:
                    clear_regen_postcard(chat_id)
                    await query.answer("Не удалось обновить открытку.", show_alert=True)
            except Exception as e:
                clear_regen_postcard(chat_id)
                logger.error(f"regen caption error: {e}")
                await query.answer("Ошибка генерации. Попробуйте ещё раз.", show_alert=True)
        else:
            # Нет метаданных — просим пользователя ввести «Имя, повод»
            clear_regen_postcard(chat_id)
            await query.answer()
            await query.message.answer(
                "ℹ️ Для этой открытки нет сохранённых данных (она создана до обновления бота).\n\n"
                "Напишите одной строкой: <b>Имя, повод</b> (например: <i>Мария, день рождения</i>).\n"
                "ИИ сгенерирует новый текст.",
                parse_mode="HTML",
            )

    @dp.callback_query(F.data.startswith("delete_caption:"))
    async def delete_caption_start(query: CallbackQuery):
        """Нажата «Удалить»: удалить именно эту сохранённую открытку."""
        chat_id = query.message.chat.id
        try:
            idx = int(query.data.split(":", 1)[1])
        except (ValueError, IndexError):
            await query.answer("Некорректная кнопка.", show_alert=True)
            return

        cards = get_postcards(chat_id)
        if idx < 0 or idx >= len(cards):
            await query.answer(
                "Открытка не найдена. Откройте список командой /mycards.",
                show_alert=True,
            )
            return

        card = cards[idx]
        # Индексы могут сдвинуться после появления новых открыток. Подпись
        # исходного сообщения в /mycards содержит порядковый номер и
        # caption, но caption может повторяться, поэтому сверяемся с ним
        # как с дополнительной подсказкой, а удаляем уже по file_id.
        msg_caption = query.message.caption or ""
        card_caption = card.get("caption") or ""
        if card_caption and msg_caption and card_caption not in msg_caption:
            for other in cards:
                other_caption = other.get("caption") or ""
                if other_caption and other_caption in msg_caption:
                    card = other
                    break

        file_id = card.get("file_id", "")
        if not delete_postcard(chat_id, file_id):
            await query.answer("Не удалось удалить открытку.", show_alert=True)
            return

        await query.answer("🗑 Открытка удалена")
        try:
            await query.message.delete()
        except Exception as e:
            logger.warning(f"delete caption: failed to delete source message: {e}")

    @dp.message(F.text.in_(OCCASIONS))
    async def choose_occasion(message: types.Message):
        chat_id = message.chat.id
        if message.text == "✏️ Свой повод":
            st = DEFAULT_STATE.copy()
            st.update({"occasion": "WAITING_CUSTOM_OCCASION"})
            set_user_state(chat_id, st)
            await message.answer(
                "Пожалуйста, напишите свой повод (например: День программиста):",
                reply_markup=types.ReplyKeyboardRemove()
            )
            return
        st = DEFAULT_STATE.copy()
        st.update({"occasion": message.text})
        set_user_state(chat_id, st)
        await message.answer("Теперь выберите стиль:", reply_markup=build_style_keyboard())

    @dp.message(F.text.in_(STYLES))
    async def choose_style(message: types.Message):
        try:
            logger.info(f"===> user selected style: {message.text}")
            chat_id = message.chat.id
            st = get_user_state(chat_id)
            logger.info(f"===> current state: {st}")
            if not st.get("occasion") or st.get("occasion") == "WAITING_CUSTOM_OCCASION":
                await message.answer("Сначала выберите повод:", reply_markup=build_occasion_keyboard())
                return
            st["style"] = message.text
            st["font"] = None
            st["text_mode"] = None
            st["ai_context"] = None
            st["addressee"] = None
            set_user_state(chat_id, st)
            preview_path = os.path.join(os.path.dirname(__file__), "..", "fonts", "fonts_preview.jpg")
            try:
                with open(preview_path, "rb") as f:
                    preview_bytes = f.read()
                await message.answer_photo(
                    photo=BufferedInputFile(preview_bytes, filename="fonts_preview.jpg"),
                    caption="Отлично! Теперь выберите шрифт для надписи кнопками внизу экрана (на картинке образцы шрифтов):",
                    reply_markup=build_font_keyboard()
                )
            except Exception as e:
                logger.warning(f"Failed to send font preview image: {e}")
                await message.answer("Отлично! Теперь выберите шрифт для надписи кнопками внизу экрана (на картинке образцы шрифтов):", reply_markup=build_font_keyboard())
        except Exception as e:
            logger.error(f"CRITICAL ERROR in choose_style: {e}")
            logger.error(tb.format_exc())
            try:
                await message.answer(f"Произошла ошибка: {str(e)[:50]}. Напишите /start.")
            except Exception:
                pass

    @dp.message(F.text.in_(FONTS_LIST))
    async def choose_font(message: types.Message):
        chat_id = message.chat.id
        st = get_user_state(chat_id)
        if not st.get("style"):
            await message.answer("Сначала выберите стиль:", reply_markup=build_style_keyboard())
            return
        st["font"] = message.text
        st["text_mode"] = None
        st["ai_context"] = None
        st["addressee"] = None
        set_user_state(chat_id, st)
        await message.answer("Как напишем поздравление - с помощью ИИ или свой текст? Нажмите кнопку внизу экрана 👇🏻", reply_markup=build_text_mode_keyboard())

    @dp.message(F.text.in_(["✨ Сгенерировать ИИ", "✏️ Написать свой текст"]))
    async def choose_text_mode(message: types.Message):
        chat_id = message.chat.id
        st = get_user_state(chat_id)
        if not st.get("font"):
            await message.answer("Сначала выберите шрифт:", reply_markup=build_font_keyboard())
            return
        mode = "ai" if message.text == "✨ Сгенерировать ИИ" else "custom"
        st["text_mode"] = mode
        # Для AI шаг контекста пропускаем: "" — маркер «пропущено»
        # (None означал бы «ждём ввод текста», как в custom-режиме).
        st["ai_context"] = "" if mode == "ai" else None
        st["addressee"] = None
        set_user_state(chat_id, st)
        if mode == "ai":
            # Пропускаем шаг контекста — ИИ напишет поздравление сам по поводу и имени
            await message.answer(
                "Теперь напишите <b>имя адресата</b> (как его вывести на открытке):",
                parse_mode="HTML",
                reply_markup=types.ReplyKeyboardRemove(),
            )
        else:
            prompt = "Напишите свой текст поздравления."
            await message.answer(prompt, reply_markup=types.ReplyKeyboardRemove(), parse_mode="HTML")

    @dp.callback_query(F.data.startswith("buy:"))
    async def buy_package(query: CallbackQuery):
        chat_id = query.message.chat.id
        _, n_str = query.data.split(":")
        n = int(n_str)
        if n not in PACKAGES:
            await query.answer("Неверный пакет", show_alert=True)
            return
        pending = kv.get(pending_key(chat_id))
        if not pending:
            await query.answer("Нет активного запроса. Начните с /start", show_alert=True)
            return
        pkg = PACKAGES[n]
        payload = f"pkg:{n}:{chat_id}"
        await query.answer()
        await bot.send_invoice(
            chat_id=chat_id,
            title=pkg["label"],
            description=f"Покупка {n} кредитов на генерацию открыток.",
            payload=payload,
            provider_token=YUKASSA_TOKEN,
            currency="RUB",
            prices=[LabeledPrice(label=pkg["label"], amount=pkg["amount"])],
        )

    @dp.pre_checkout_query()
    async def pre_checkout(q: PreCheckoutQuery):
        """Validate invoice payload and answer pre-checkout."""
        try:
            parts = q.invoice_payload.split(":")
            if len(parts) != 3 or parts[0] != "pkg":
                raise ValueError("bad payload")
            n = int(parts[1])
            if n not in PACKAGES:
                raise ValueError("unknown package")
            if q.currency != "RUB":
                raise ValueError("wrong currency")
            expected = PACKAGES[n]["amount"]
            if q.total_amount != expected:
                raise ValueError("wrong amount")
        except Exception:
            await q.answer(ok=False, error_message="Некорректная оплата. Попробуйте ещё раз.")
            return
        await q.answer(ok=True)

    @dp.message(F.successful_payment)
    async def paid(message: types.Message):
        chat_id = message.chat.id
        invoice_payload = message.successful_payment.invoice_payload
        charge_id = message.successful_payment.telegram_payment_charge_id
        try:
            prefix, n_str, _ = invoice_payload.split(":")
            if prefix != "pkg":
                raise ValueError("bad payload")
            n = int(n_str)
            if n not in PACKAGES:
                raise ValueError("unknown package")
        except Exception:
            await message.answer("Оплата прошла, но пакет не распознан. Напишите /start.")
            return

        # Idempotency: skip if this charge was already processed
        if not claim_payment_charge(charge_id):
            logger.warning(f"DUPLICATE payment charge {charge_id} for chat {chat_id} — skipping")
            # Still try to process pending generation if any
            pending = pop_pending(chat_id)
            if pending:
                await generate_postcard(chat_id, message, pending, bot)
            return

        try:
            record_payment(PACKAGES[n]["rub"])
            new_credits = add_credits(chat_id, n)
            await message.answer(f"✅ Оплата успешна! Начислено {n} кредитов. Теперь доступно: {new_credits}")
            pending = pop_pending(chat_id)
            if pending:
                await generate_postcard(chat_id, message, pending, bot)
            else:
                await message.answer("Выберите повод для новой открытки:", reply_markup=build_occasion_keyboard())
        except Exception:
            # On failure, release the charge so a retry can be processed
            release_payment_charge(charge_id)
            raise

    @dp.message()
    async def text_input_and_route(message: types.Message):
        chat_id = message.chat.id
        st = get_user_state(chat_id)
        text_input = (message.text or "").strip()
        if not text_input:
            await message.answer("Пожалуйста, отправьте текст.")
            return
        if len(text_input) > 500:
            await message.answer("Текст слишком длинный (макс. 500 символов).")
            return

        # 0. Редактирование подписи сохранённой открытки (кнопка «Изменить текст»)
        # 0. Редактирование подписи сохранённой открытки (кнопка «Изменить текст»)
        editing = get_editing_postcard(chat_id)
        if editing:
            file_id = editing.get("file_id") or ""
            if not update_postcard_caption(chat_id, file_id, text_input):
                clear_editing_postcard(chat_id)
                await message.answer(
                    "Не удалось найти эту открытку. Откройте список командой /mycards."
                )
                return
            clear_editing_postcard(chat_id)

            # По возможности обновить подпись исходного сообщения с открыткой в PM
            src_chat = editing.get("chat_id") or chat_id
            src_msg = editing.get("message_id")
            src_caption = editing.get("source_caption") or ""
            src_full = editing.get("source_message_caption") or ""
            if src_msg:
                if src_full and src_caption and src_caption in src_full:
                    new_full = src_full.replace(src_caption, html.escape(text_input), 1)
                else:
                    new_full = f"..., {html.escape(text_input)}"
                try:
                    await bot.edit_message_caption(
                        chat_id=src_chat,
                        message_id=src_msg,
                        caption=new_full,
                        parse_mode="HTML",
                    )
                except Exception as e:
                    logger.warning(f"edit caption: failed to update source message: {e}")

            await message.answer(
                "✅ Текст открытки обновлён! Новый текст будет подставлен "
                "при отправке через @-панель."
            )
            return

        # 0b. Перегенерация текста для старых открыток без метаданных
        # Пользователь ввёл «Имя, повод» после нажатия «Перегенерировать ИИ»
        regen = get_regen_postcard(chat_id)
        if regen:
            file_id = regen.get("file_id") or ""
            # Парсим «Имя, повод»
            parts = [p.strip() for p in text_input.split(",", 1)]
            if len(parts) != 2 or not parts[0] or not parts[1]:
                await message.answer(
                    "❌ Формат: <b>Имя, повод</b> (например: <i>Мария, день рождения</i>).",
                    parse_mode="HTML",
                )
                return
            addressee_manual, occasion_manual = parts
            await message.answer("✨ Генерирую новый текст...")
            try:
                new_caption = await safe_greeting(
                    addressee=addressee_manual,
                    occasion_text=occasion_manual,
                    context=None,
                    timeout_secs=15.0,
                )
                new_caption = _strip_addressee_from_caption(new_caption, addressee_manual)
                if update_postcard_caption(chat_id, file_id, new_caption):
                    clear_regen_postcard(chat_id)
                    await message.answer(
                        f"✅ Текст перегенерирован ИИ:\n<i>{html.escape(new_caption)}</i>\n\n"
                        f"Новый текст будет подставлен при отправке через @-панель.",
                        parse_mode="HTML",
                    )
                else:
                    clear_regen_postcard(chat_id)
                    await message.answer("Не удалось обновить открытку. Откройте список командой /mycards.")
            except Exception as e:
                clear_regen_postcard(chat_id)
                logger.error(f"regen caption (manual) error: {e}")
                await message.answer("Ошибка генерации. Попробуйте ещё раз.")
            return

        # 1. Пользователь вводит название собственного повода
        if st.get("occasion") == "WAITING_CUSTOM_OCCASION":
            if len(text_input) > 50:
                await message.answer("Название повода слишком длинное (макс. 50 символов).")
                return
            st["occasion"] = f"✏️ {text_input}"
            set_user_state(chat_id, st)
            await message.answer("Отлично! Теперь выберите стиль:", reply_markup=build_style_keyboard())
            return

        # 2. Проверяем, что все параметры выбраны
        if not st.get("occasion") or not st.get("style") or not st.get("font") or not st.get("text_mode"):
            await message.answer("Давайте начнём заново: выберите повод.", reply_markup=build_occasion_keyboard())
            return

        # 3. Режим Custom: получаем текст поздравления (хранится в ai_context).
        # Режим AI шаг контекста пропускает: ai_context == "" (см. choose_text_mode),
        # поэтому сразу идём к шагу 4 — вводу имени адресата.
        if st["text_mode"] == "custom" and st.get("ai_context") is None:
            if len(text_input) > MAX_CUSTOM_TEXT_LENGTH:
                await message.answer(
                    f"Текст слишком длинный ({len(text_input)} символов). "
                    f"Пожалуйста, уложитесь в {MAX_CUSTOM_TEXT_LENGTH} символов."
                )
                return
            st["ai_context"] = text_input
            set_user_state(chat_id, st)
            await message.answer("Теперь напишите <b>имя адресата</b> (как его вывести на открытке):", parse_mode="HTML")
            return

        # 4. Ждём имя адресата (для обоих режимов)
        if st.get("addressee") is None:
            if len(text_input) > 50:
                await message.answer("Имя адресата слишком длинное (макс. 50 символов).")
                return
            st["addressee"] = text_input
            set_user_state(chat_id, st)

            payload = {
                "occasion": st["occasion"],
                "style": st["style"],
                "font": st["font"],
                "text_mode": st["text_mode"],
                # для ai — контекст ("" = пропущен), для custom — текст;
                # or "" страхует от старого состояния ai_context=None
                "text_input": st.get("ai_context") or "",
                "addressee": text_input,
            }
            set_user_state(chat_id, DEFAULT_STATE.copy())
            credits = get_credits(chat_id)
            if credits > 0:
                await generate_postcard(chat_id, message, payload, bot)
            else:
                save_pending(chat_id, payload)
                await message.answer(
                    "У вас закончились бесплатные открытки.\n"
                    "Выберите пакет для продолжения или пригласите друга через /referral:",
                    reply_markup=build_packages_keyboard(),
                )
            return

        # 5. Fallback
        await message.answer("Я запутался в диалоге. Давайте начнём заново с /start.")

