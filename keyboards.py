from datetime import date, timedelta
from typing import List, Tuple

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from config import ADMIN_ID


def main_menu_kb(is_admin: bool = False) -> InlineKeyboardMarkup:
    """Главное меню бота."""
    buttons = [
        [
            InlineKeyboardButton(text="💅 Записаться", callback_data="menu_book"),
        ],
        [
            InlineKeyboardButton(text="📅 Моя запись", callback_data="menu_my_booking"),
        ],
        [
            InlineKeyboardButton(text="💸 Прайсы", callback_data="menu_prices"),
        ],
        [
            InlineKeyboardButton(text="📷 Портфолио", callback_data="menu_portfolio"),
        ],
    ]

    if is_admin:
        buttons.append(
            [
                InlineKeyboardButton(
                    text="⚙️ Админ-панель", callback_data="menu_admin"
                )
            ]
        )

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def subscription_check_kb(channel_link: str) -> InlineKeyboardMarkup:
    """Кнопки для проверки подписки."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📲 Подписаться", url=channel_link
                )
            ],
            [
                InlineKeyboardButton(
                    text="✅ Проверить подписку",
                    callback_data="check_subscription",
                )
            ],
        ]
    )


def dates_keyboard(dates: List[str]) -> InlineKeyboardMarkup:
    """
    Календарь на 1 месяц вперёд в виде inline-кнопок.
    Ожидает список строк 'YYYY-MM-DD'.
    """
    buttons: List[List[InlineKeyboardButton]] = []
    row: List[InlineKeyboardButton] = []

    for idx, date_str in enumerate(sorted(dates)):
        d = date.fromisoformat(date_str)
        text = d.strftime("%d.%m (%a)")
        row.append(
            InlineKeyboardButton(
                text=text,
                callback_data=f"pick_date:{date_str}",
            )
        )
        if (idx + 1) % 3 == 0:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    buttons.append(
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_to_menu")]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def time_slots_keyboard(slots: List[Tuple[int, str]]) -> InlineKeyboardMarkup:
    """Кнопки для выбора времени."""
    buttons: List[List[InlineKeyboardButton]] = []
    row: List[InlineKeyboardButton] = []

    for idx, (slot_id, time_str) in enumerate(slots):
        row.append(
            InlineKeyboardButton(
                text=time_str,
                callback_data=f"pick_time:{slot_id}",
            )
        )
        if (idx + 1) % 3 == 0:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    buttons.append(
        [InlineKeyboardButton(text="⬅️ Назад к датам", callback_data="back_to_dates")]
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def confirm_booking_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Подтвердить", callback_data="confirm_booking"
                ),
                InlineKeyboardButton(
                    text="❌ Отменить", callback_data="cancel_booking_flow"
                ),
            ]
        ]
    )


def admin_menu_kb() -> InlineKeyboardMarkup:
    """Кнопки админ-панели."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ Добавить рабочий день",
                    callback_data="admin_add_day",
                )
            ],
            [
                InlineKeyboardButton(
                    text="➕ Добавить слот", callback_data="admin_add_slot"
                )
            ],
            [
                InlineKeyboardButton(
                    text="➖ Удалить слот", callback_data="admin_delete_slot"
                )
            ],
            [
                InlineKeyboardButton(
                    text="🚫 Закрыть день", callback_data="admin_close_day"
                )
            ],
            [
                InlineKeyboardButton(
                    text="📋 Расписание на дату",
                    callback_data="admin_view_day",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отменить запись",
                    callback_data="admin_cancel_booking",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ В меню", callback_data="back_to_menu"
                )
            ],
        ]
    )

