from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from bot.config import OCCASIONS, FONTS_LIST, STYLES, PACKAGES

def build_occasion_keyboard() -> ReplyKeyboardMarkup:
    buttons = [
        [KeyboardButton(text=OCCASIONS[0]), KeyboardButton(text=OCCASIONS[1])],
        [KeyboardButton(text=OCCASIONS[2]), KeyboardButton(text=OCCASIONS[3])],
        [KeyboardButton(text=OCCASIONS[4]), KeyboardButton(text=OCCASIONS[5])],
    ]
    return ReplyKeyboardMarkup(
        keyboard=buttons,
        resize_keyboard=True,
        one_time_keyboard=True,
        input_field_placeholder="Выберите повод",
    )

def build_font_keyboard() -> ReplyKeyboardMarkup:
    buttons = [
        [KeyboardButton(text=FONTS_LIST[0]), KeyboardButton(text=FONTS_LIST[1])],
        [KeyboardButton(text=FONTS_LIST[2]), KeyboardButton(text=FONTS_LIST[3])]
    ]
    return ReplyKeyboardMarkup(
        keyboard=buttons,
        resize_keyboard=True,
        one_time_keyboard=True,
        input_field_placeholder="Выберите шрифт",
    )

def build_style_keyboard() -> ReplyKeyboardMarkup:
    buttons = [
        [KeyboardButton(text=STYLES[0]), KeyboardButton(text=STYLES[1])],
        [KeyboardButton(text=STYLES[2]), KeyboardButton(text=STYLES[3])],
        [KeyboardButton(text=STYLES[4]), KeyboardButton(text=STYLES[5])]
    ]
    return ReplyKeyboardMarkup(
        keyboard=buttons,
        resize_keyboard=True,
        one_time_keyboard=True,
        input_field_placeholder="Выберите стиль",
    )

def build_packages_keyboard() -> InlineKeyboardMarkup:
    buttons = []
    for n in (3, 5, 10):
        p = PACKAGES[n]
        word = "открытки" if n == 3 else "открыток"
        buttons.append([InlineKeyboardButton(
            text=f"{n} {word} — {p['rub']} руб.",
            callback_data=f"buy:{n}",
        )])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def build_text_mode_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="✨ Сгенерировать ИИ")],
            [KeyboardButton(text="✏️ Написать свой текст")]
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )

def build_share_keyboard(addressee: str = "") -> InlineKeyboardMarkup:
    """Inline-кнопка «Отправить в чат» через switch_inline_query.

    Telegram сам открывает выбор чата и подставляет в поле ввода
    `@Pozdravish_bot <addressee>` — пользователю не нужно вручную
    набирать имя бота на латинице.
    """
    query = addressee.strip()
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="📤 Отправить в чат",
                switch_inline_query=query,
            )]
        ]
    )


def build_edit_caption_keyboard(postcard_index: int) -> InlineKeyboardMarkup:
    """Кнопка «Изменить текст» для сохранённой открытки.

    В callback_data идёт индекс, а не file_id: лимит callback_data — 64 байта,
    file_id длиннее. Индекс разрешается в handlers при нажатии.
    """
    return InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(
                text="✏️ Изменить текст",
                callback_data=f"edit_caption:{postcard_index}",
            )
        ]]
    )


def build_regenerate_ai_keyboard(postcard_index: int) -> InlineKeyboardMarkup:
    """Кнопка «Перегенерировать ИИ» для сохранённой открытки."""
    return InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(
                text="✨ Перегенерировать ИИ",
                callback_data=f"regen_caption:{postcard_index}",
            )
        ]]
    )


def build_postcard_caption_actions_keyboard(postcard_index: int) -> InlineKeyboardMarkup:
    """Под сохранённой открыткой: изменить текст, перегенерировать ИИ, удалить."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="✏️ Изменить текст",
                callback_data=f"edit_caption:{postcard_index}",
            )],
            [InlineKeyboardButton(
                text="✨ Перегенерировать ИИ",
                callback_data=f"regen_caption:{postcard_index}",
            )],
            [InlineKeyboardButton(
                text="🗑 Удалить",
                callback_data=f"delete_caption:{postcard_index}",
            )],
        ]
    )



def build_postcard_actions_keyboard(addressee: str = "", postcard_index: int = 0) -> InlineKeyboardMarkup:
    """Кнопки под свежей открыткой: отправить в чат + изменить текст подписи
    + перегенерировать подпись ИИ (новой открытке метаданные известны,
    регенерация работает сразу).
    """
    share = build_share_keyboard(addressee)
    edit = build_postcard_caption_actions_keyboard(postcard_index)
    return InlineKeyboardMarkup(
        inline_keyboard=share.inline_keyboard + edit.inline_keyboard
    )


def build_saved_postcard_actions_keyboard(addressee: str = "", postcard_index: int = 0) -> InlineKeyboardMarkup:
    """Кнопки под сохранённой открыткой в /mycards: отправить в чат + изменить/перегенерировать/удалить."""
    share = build_share_keyboard(addressee)
    edit = build_postcard_caption_actions_keyboard(postcard_index)
    return InlineKeyboardMarkup(
        inline_keyboard=share.inline_keyboard + edit.inline_keyboard
    )
