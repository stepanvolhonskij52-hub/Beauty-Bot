from __future__ import annotations

from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import ADMIN_ID, CHANNEL_ID, CHANNEL_LINK
from database import (
    add_time_slot,
    add_working_day,
    cancel_booking_by_id,
    cancel_booking_by_user,
    create_booking,
    get_available_dates,
    get_available_time_slots,
    get_bookings_for_date,
    get_slots_for_date,
    get_user_active_booking,
    is_user_subscribed_db,
    set_user_subscription,
    upsert_user,
    user_has_active_booking,
    update_user_phone,
)
from keyboards import (
    admin_menu_kb,
    confirm_booking_kb,
    dates_keyboard,
    main_menu_kb,
    subscription_check_kb,
    time_slots_keyboard,
)
from scheduler import cancel_reminder_job, schedule_reminder_for_booking
from states import AdminStates, BookingStates

router = Router()


async def check_subscription(bot: Bot, user_id: int) -> bool:
    """
    Проверка подписки через getChatMember и кэширование в БД.
    """
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        status = member.status
        is_sub = status in ("member", "administrator", "creator")
    except Exception:
        # Если что-то пошло не так, считаем, что пользователь НЕ подписан
        is_sub = False

    await set_user_subscription(user_id, is_sub)
    return is_sub


async def ensure_subscribed(bot: Bot, message_or_call, user_id: int):
    """
    Универсальная проверка подписки.
    При отсутствии подписки выводит сообщение и возвращает False.
    """
    if await is_user_subscribed_db(user_id):
        return True

    # Перепроверяем через API
    if await check_subscription(bot, user_id):
        return True

    text = (
        "Для записи необходимо подписаться на канал.\n\n"
        "После подписки нажмите кнопку <b>«Проверить подписку»</b>."
    )
    kb = subscription_check_kb(CHANNEL_LINK)

    if isinstance(message_or_call, Message):
        await message_or_call.answer(text, reply_markup=kb)
    else:
        await message_or_call.message.answer(text, reply_markup=kb)
    return False


@router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot) -> None:
    """
    /start: приветствие, главное меню, сохранение пользователя.
    """
    await upsert_user(
        user_id=message.from_user.id,
        username=message.from_user.username,
        full_name=message.from_user.full_name,
    )

    is_admin = message.from_user.id == ADMIN_ID
    kb = main_menu_kb(is_admin=is_admin)

    text = (
        "<b>Привет!</b> ✨\n\n"
        "Я бот мастера по маникюру.\n"
        "Через меня вы можете удобно записаться на процедуру, "
        "посмотреть свою запись и узнать цены."
    )
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "back_to_menu")
async def back_to_menu(call: CallbackQuery) -> None:
    is_admin = call.from_user.id == ADMIN_ID
    kb = main_menu_kb(is_admin=is_admin)
    await call.message.edit_text(
        "Главное меню:", reply_markup=kb, parse_mode="HTML"
    )
    await call.answer()


# ---------- ПРОВЕРКА ПОДПИСКИ ----------


@router.callback_query(F.data == "check_subscription")
async def cb_check_subscription(call: CallbackQuery, bot: Bot) -> None:
    user_id = call.from_user.id
    if await check_subscription(bot, user_id):
        is_admin = user_id == ADMIN_ID
        kb = main_menu_kb(is_admin=is_admin)
        await call.message.edit_text(
            "Спасибо за подписку! Теперь вы можете записаться на приём 💅",
            reply_markup=kb,
            parse_mode="HTML",
        )
    else:
        kb = subscription_check_kb(CHANNEL_LINK)
        await call.message.edit_text(
            "К сожалению, подписка не обнаружена.\n"
            "Пожалуйста, подпишитесь на канал и попробуйте ещё раз.",
            reply_markup=kb,
            parse_mode="HTML",
        )
    await call.answer()


# ---------- КНОПКА «ПРАЙСЫ» (БЕЗ FSM) ----------


@router.callback_query(F.data == "menu_prices")
async def cb_prices(call: CallbackQuery) -> None:
    """
    Отправка прайса без использования FSM.
    """
    text = (
        "<b>Прайс на маникюр</b> 💅\n\n"
        "Френч — <b>1000₽</b>\n"
        "Квадрат — <b>500₽</b>"
    )
    await call.message.edit_text(text, parse_mode="HTML")
    await call.answer()


# ---------- КНОПКА «ПОРТФОЛИО» ----------


@router.callback_query(F.data == "menu_portfolio")
async def cb_portfolio(call: CallbackQuery) -> None:
    """
    Отправка ссылки на портфолио (inline-кнопка).
    """
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Смотреть портфолио",
                    url="https://ru.pinterest.com/crystalwithluv/_created/",
                )
            ],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="back_to_menu")],
        ]
    )
    await call.message.edit_text(
        "<b>Портфолио работ</b> ✨", reply_markup=kb, parse_mode="HTML"
    )
    await call.answer()


# ---------- ЗАПИСЬ ПОЛЬЗОВАТЕЛЯ: ВЫБОР ДАТЫ ----------


@router.callback_query(F.data == "menu_book")
async def cb_menu_book(call: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    """
    Начало процесса записи: проверка подписки, выбор даты.
    """
    user_id = call.from_user.id
    if not await ensure_subscribed(bot, call, user_id):
        await call.answer()
        return

    if await user_has_active_booking(user_id):
        active = await get_user_active_booking(user_id)
        if active:
            _, date_str, time_str = active
            await call.message.edit_text(
                (
                    "У вас уже есть активная запись:\n\n"
                    f"<b>Дата:</b> {date_str}\n"
                    f"<b>Время:</b> {time_str}\n\n"
                    "Сначала отмените текущую запись, чтобы записаться на другую дату."
                ),
                parse_mode="HTML",
            )
            await call.answer()
            return

    dates = await get_available_dates()
    if not dates:
        await call.message.edit_text(
            "К сожалению, на ближайший месяц нет доступных слотов для записи.",
            parse_mode="HTML",
        )
        await call.answer()
        return

    kb = dates_keyboard(dates)
    await state.set_state(BookingStates.choosing_date)
    await call.message.edit_text(
        "<b>Выберите дату для записи:</b>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(
    BookingStates.choosing_date,
    F.data.startswith("pick_date:"),
)
async def cb_pick_date(call: CallbackQuery, state: FSMContext) -> None:
    date_str = call.data.split(":", 1)[1]
    slots = await get_available_time_slots(date_str)
    if not slots:
        await call.message.edit_text(
            "На выбранную дату пока нет свободных слотов. Выберите другую дату.",
            parse_mode="HTML",
        )
        await call.answer()
        return

    await state.update_data(date=date_str)
    kb = time_slots_keyboard(slots)
    await state.set_state(BookingStates.choosing_time)
    await call.message.edit_text(
        f"<b>Вы выбрали дату:</b> {date_str}\n\n"
        f"Теперь выберите время:",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(
    BookingStates.choosing_time,
    F.data == "back_to_dates",
)
async def cb_back_to_dates_from_time(
    call: CallbackQuery, state: FSMContext
) -> None:
    dates = await get_available_dates()
    if not dates:
        await call.message.edit_text(
            "К сожалению, на ближайший месяц нет доступных слотов для записи.",
            parse_mode="HTML",
        )
        await call.answer()
        return

    kb = dates_keyboard(dates)
    await state.set_state(BookingStates.choosing_date)
    await call.message.edit_text(
        "<b>Выберите дату для записи:</b>",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(
    BookingStates.choosing_date,
    F.data == "back_to_menu",
)
async def cb_cancel_booking_from_dates(
    call: CallbackQuery, state: FSMContext
) -> None:
    await state.clear()
    is_admin = call.from_user.id == ADMIN_ID
    kb = main_menu_kb(is_admin=is_admin)
    await call.message.edit_text("Главное меню:", reply_markup=kb)
    await call.answer()


# ---------- ВЫБОР ВРЕМЕНИ, ВВОД ИМЕНИ И ТЕЛЕФОНА ----------


@router.callback_query(
    BookingStates.choosing_time,
    F.data.startswith("pick_time:"),
)
async def cb_pick_time(call: CallbackQuery, state: FSMContext) -> None:
    slot_id_str = call.data.split(":", 1)[1]
    await state.update_data(slot_id=int(slot_id_str))

    data = await state.get_data()
    date_str = data.get("date")

    # Для отображения времени найдём слот
    slots = await get_available_time_slots(date_str)
    time_str = None
    for s_id, t in slots:
        if s_id == int(slot_id_str):
            time_str = t
            break

    if time_str is None:
        await call.message.edit_text(
            "К сожалению, этот слот уже занят. Попробуйте выбрать другое время.",
            parse_mode="HTML",
        )
        await call.answer()
        return

    await state.update_data(time=time_str)
    await state.set_state(BookingStates.entering_name)

    await call.message.edit_text(
        f"<b>Вы выбрали:</b>\n"
        f"Дата: <b>{date_str}</b>\n"
        f"Время: <b>{time_str}</b>\n\n"
        "Пожалуйста, введите ваше <b>имя</b> сообщением.",
        parse_mode="HTML",
    )
    await call.answer()


@router.message(BookingStates.entering_name)
async def booking_enter_name(message: Message, state: FSMContext) -> None:
    name = message.text.strip()
    await state.update_data(name=name)
    await state.set_state(BookingStates.entering_phone)

    await message.answer(
        "Спасибо!\nТеперь отправьте, пожалуйста, ваш <b>номер телефона</b>.",
        parse_mode="HTML",
    )


@router.message(BookingStates.entering_phone)
async def booking_enter_phone(message: Message, state: FSMContext) -> None:
    phone = message.text.strip()
    await state.update_data(phone=phone)

    data = await state.get_data()
    date_str = data.get("date")
    time_str = data.get("time")
    name = data.get("name")

    await state.set_state(BookingStates.confirming)

    await message.answer(
        "<b>Проверьте данные записи:</b>\n\n"
        f"<b>Имя:</b> {name}\n"
        f"<b>Телефон:</b> {phone}\n"
        f"<b>Дата:</b> {date_str}\n"
        f"<b>Время:</b> {time_str}\n\n"
        "Если всё верно — подтвердите запись.",
        reply_markup=confirm_booking_kb(),
        parse_mode="HTML",
    )


@router.callback_query(
    BookingStates.confirming,
    F.data == "cancel_booking_flow",
)
async def cb_cancel_booking_flow(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    is_admin = call.from_user.id == ADMIN_ID
    kb = main_menu_kb(is_admin=is_admin)
    await call.message.edit_text("Запись отменена. Вы в главном меню.", reply_markup=kb)
    await call.answer()


@router.callback_query(
    BookingStates.confirming,
    F.data == "confirm_booking",
)
async def cb_confirm_booking(
    call: CallbackQuery, state: FSMContext, bot: Bot
) -> None:
    user = call.from_user
    data = await state.get_data()

    date_str = data.get("date")
    time_str = data.get("time")
    name = data.get("name")
    phone = data.get("phone")

    # Сохраняем телефон пользователя
    await update_user_phone(user.id, phone)

    # Проверяем, нет ли уже активной записи
    if await user_has_active_booking(user.id):
        active = await get_user_active_booking(user.id)
        if active:
            _, a_date, a_time = active
            await call.message.edit_text(
                (
                    "У вас уже есть активная запись:\n\n"
                    f"<b>Дата:</b> {a_date}\n"
                    f"<b>Время:</b> {a_time}\n\n"
                    "Сначала отмените текущую запись, чтобы сделать новую."
                ),
                parse_mode="HTML",
            )
            await state.clear()
            await call.answer()
            return

    # Создаём запись
    booking_id = await create_booking(
        user_id=user.id,
        username=user.username,
        full_name=name,
        phone=phone,
        date_str=date_str,
        time_str=time_str,
    )

    if booking_id is None:
        await call.message.edit_text(
            "К сожалению, выбранный слот уже был занят. Попробуйте выбрать другое время.",
            parse_mode="HTML",
        )
        await state.clear()
        await call.answer()
        return

    # Планируем напоминание
    await schedule_reminder_for_booking(
        scheduler=call.bot["scheduler"],
        bot=bot,
        booking_id=booking_id,
        user_id=user.id,
        date_str=date_str,
        time_str=time_str,
    )

    # Уведомляем владельца/админа
    admin_text = (
        "<b>Новая запись!</b>\n\n"
        f"<b>ID клиента:</b> <code>{user.id}</code>\n"
        f"<b>Имя:</b> {name}\n"
        f"<b>Телефон:</b> {phone}\n"
        f"<b>Дата:</b> {date_str}\n"
        f"<b>Время:</b> {time_str}"
    )
    await bot.send_message(ADMIN_ID, admin_text, parse_mode="HTML")

    # Сообщение в канал с расписанием
    schedule_text = (
        "<b>Новая запись в расписании</b>\n\n"
        f"<b>Дата:</b> {date_str}\n"
        f"<b>Время:</b> {time_str}\n"
        f"<b>Клиент:</b> {name}\n"
        f"<b>Телефон:</b> {phone}"
    )
    try:
        await bot.send_message(CHANNEL_ID, schedule_text, parse_mode="HTML")
    except Exception:
        # Если нет прав на отправку в канал — просто игнорируем
        pass

    # Сообщение пользователю
    await call.message.edit_text(
        "<b>Запись успешно создана!</b> 💅\n\n"
        f"Дата: <b>{date_str}</b>\n"
        f"Время: <b>{time_str}</b>\n\n"
        "Спасибо, что выбрали нас ❤",
        parse_mode="HTML",
    )
    await state.clear()
    await call.answer()


# ---------- МОЯ ЗАПИСЬ / ОТМЕНА ----------


@router.callback_query(F.data == "menu_my_booking")
async def cb_my_booking(call: CallbackQuery, bot: Bot) -> None:
    user_id = call.from_user.id
    if not await ensure_subscribed(bot, call, user_id):
        await call.answer()
        return

    booking = await get_user_active_booking(user_id)
    if not booking:
        await call.message.edit_text(
            "У вас нет активных записей.",
            parse_mode="HTML",
        )
        await call.answer()
        return

    booking_id, date_str, time_str = booking

    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="❌ Отменить запись",
                    callback_data="user_cancel_booking",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ В меню",
                    callback_data="back_to_menu",
                )
            ],
        ]
    )
    await call.message.edit_text(
        "<b>Ваша активная запись:</b>\n\n"
        f"<b>Дата:</b> {date_str}\n"
        f"<b>Время:</b> {time_str}",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data == "user_cancel_booking")
async def cb_user_cancel_booking(call: CallbackQuery) -> None:
    user_id = call.from_user.id
    result = await cancel_booking_by_user(user_id)
    if not result:
        await call.message.edit_text(
            "У вас нет активных записей.",
            parse_mode="HTML",
        )
        await call.answer()
        return

    booking_id, date_str, time_str, job_id = result
    cancel_reminder_job(call.bot["scheduler"], job_id)

    await call.message.edit_text(
        "<b>Ваша запись отменена.</b>\n\n"
        f"Дата: <b>{date_str}</b>\n"
        f"Время: <b>{time_str}</b>",
        parse_mode="HTML",
    )
    await call.answer()


# ---------- АДМИН-ПАНЕЛЬ ----------


def is_admin(user_id: int) -> bool:
    return user_id == ADMIN_ID


@router.callback_query(F.data == "menu_admin")
async def cb_menu_admin(call: CallbackQuery, state: FSMContext) -> None:
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    await state.set_state(AdminStates.choosing_action)
    await call.message.edit_text(
        "<b>Админ-панель</b>\n\nВыберите действие:",
        reply_markup=admin_menu_kb(),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(AdminStates.choosing_action, F.data == "admin_add_day")
async def cb_admin_add_day(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.entering_day_for_add)
    await call.message.edit_text(
        "Введите дату рабочего дня в формате <b>ГГГГ-ММ-ДД</b>.\n\n"
        "Например: <code>2026-03-10</code>",
        parse_mode="HTML",
    )
    await call.answer()


@router.message(AdminStates.entering_day_for_add)
async def admin_enter_day_for_add(message: Message, state: FSMContext) -> None:
    try:
        datetime.strptime(message.text.strip(), "%Y-%m-%d")
    except ValueError:
        await message.answer(
            "Некорректный формат даты. Попробуйте ещё раз в формате <b>ГГГГ-ММ-ДД</b>.",
            parse_mode="HTML",
        )
        return

    await add_working_day(message.text.strip())
    await message.answer(
        f"Рабочий день <b>{message.text.strip()}</b> добавлен.",
        parse_mode="HTML",
    )
    await state.set_state(AdminStates.choosing_action)
    await message.answer(
        "Админ-панель:", reply_markup=admin_menu_kb(), parse_mode="HTML"
    )


@router.callback_query(AdminStates.choosing_action, F.data == "admin_add_slot")
async def cb_admin_add_slot(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.entering_day_for_slots)
    await call.message.edit_text(
        "Введите дату для добавления слота в формате <b>ГГГГ-ММ-ДД</b>.",
        parse_mode="HTML",
    )
    await call.answer()


@router.message(AdminStates.entering_day_for_slots)
async def admin_enter_day_for_slots(message: Message, state: FSMContext) -> None:
    try:
        datetime.strptime(message.text.strip(), "%Y-%m-%d")
    except ValueError:
        await message.answer(
            "Некорректный формат даты. Попробуйте ещё раз в формате <b>ГГГГ-ММ-ДД</b>.",
            parse_mode="HTML",
        )
        return

    await state.update_data(admin_day_for_slot=message.text.strip())
    await state.set_state(AdminStates.entering_time_for_slot_add)
    await message.answer(
        "Введите время слота в формате <b>ЧЧ:ММ</b> (24-часовой формат).\n\n"
        "Например: <code>14:30</code>",
        parse_mode="HTML",
    )


@router.message(AdminStates.entering_time_for_slot_add)
async def admin_enter_time_for_slot_add(message: Message, state: FSMContext) -> None:
    try:
        datetime.strptime(message.text.strip(), "%H:%M")
    except ValueError:
        await message.answer(
            "Некорректный формат времени. Попробуйте ещё раз в формате <b>ЧЧ:ММ</b>.",
            parse_mode="HTML",
        )
        return

    data = await state.get_data()
    date_str = data.get("admin_day_for_slot")
    time_str = message.text.strip()

    await add_time_slot(date_str, time_str)
    await message.answer(
        f"Слот <b>{date_str} {time_str}</b> добавлен.", parse_mode="HTML"
    )
    await state.set_state(AdminStates.choosing_action)
    await message.answer(
        "Админ-панель:", reply_markup=admin_menu_kb(), parse_mode="HTML"
    )


@router.callback_query(AdminStates.choosing_action, F.data == "admin_delete_slot")
async def cb_admin_delete_slot(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.entering_day_for_view)
    await call.message.edit_text(
        "Введите дату для удаления слота в формате <b>ГГГГ-ММ-ДД</b>.",
        parse_mode="HTML",
    )
    await call.answer()


@router.message(AdminStates.entering_day_for_view)
async def admin_enter_day_for_view(message: Message, state: FSMContext) -> None:
    """
    Универсальный ввод даты: и для просмотра, и для удаления слота —
    в зависимости от предыдущего действия админа.
    """
    try:
        datetime.strptime(message.text.strip(), "%Y-%m-%d")
    except ValueError:
        await message.answer(
            "Некорректный формат даты. Попробуйте ещё раз в формате <b>ГГГГ-ММ-ДД</b>.",
            parse_mode="HTML",
        )
        return

    date_str = message.text.strip()
    await state.update_data(admin_view_day=date_str)

    slots = await get_slots_for_date(date_str)
    if not slots:
        await message.answer(
            f"На дату <b>{date_str}</b> слотов не найдено.",
            parse_mode="HTML",
        )
    else:
        text_lines = [f"<b>Слоты на {date_str}:</b>"]
        for slot_id, time_str, is_booked in slots:
            status = "занят" if is_booked else "свободен"
            text_lines.append(f"ID {slot_id}: {time_str} — <b>{status}</b>")
        text_lines.append(
            "\nЧтобы <b>удалить слот</b>, введите его ID числом.\n"
            "Если удалять ничего не нужно — введите 0."
        )
        await message.answer("\n".join(text_lines), parse_mode="HTML")

    await state.set_state(AdminStates.choosing_action)


@router.callback_query(AdminStates.choosing_action, F.data == "admin_close_day")
async def cb_admin_close_day(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.entering_day_for_close)
    await call.message.edit_text(
        "Введите дату дня, который нужно полностью закрыть, "
        "в формате <b>ГГГГ-ММ-ДД</b>.",
        parse_mode="HTML",
    )
    await call.answer()


from database import close_working_day, delete_time_slot


@router.message(AdminStates.entering_day_for_close)
async def admin_enter_day_for_close(message: Message, state: FSMContext) -> None:
    try:
        datetime.strptime(message.text.strip(), "%Y-%m-%d")
    except ValueError:
        await message.answer(
            "Некорректный формат даты. Попробуйте ещё раз в формате <b>ГГГГ-ММ-ДД</b>.",
            parse_mode="HTML",
        )
        return

    date_str = message.text.strip()
    await close_working_day(date_str)
    await message.answer(
        f"День <b>{date_str}</b> закрыт для записи.",
        parse_mode="HTML",
    )
    await state.set_state(AdminStates.choosing_action)
    await message.answer(
        "Админ-панель:", reply_markup=admin_menu_kb(), parse_mode="HTML"
    )


@router.callback_query(AdminStates.choosing_action, F.data == "admin_view_day")
async def cb_admin_view_day(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.entering_day_for_view)
    await call.message.edit_text(
        "Введите дату для просмотра расписания в формате <b>ГГГГ-ММ-ДД</b>.",
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(
    AdminStates.choosing_action,
    F.data == "admin_cancel_booking",
)
async def cb_admin_cancel_booking(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminStates.entering_booking_id_for_cancel)
    await call.message.edit_text(
        "Введите <b>ID записи</b>, которую нужно отменить.",
        parse_mode="HTML",
    )
    await call.answer()


@router.message(AdminStates.entering_booking_id_for_cancel)
async def admin_enter_booking_id_for_cancel(
    message: Message, state: FSMContext
) -> None:
    from database import cancel_booking_by_id

    try:
        booking_id = int(message.text.strip())
    except ValueError:
        await message.answer(
            "ID должен быть числом. Попробуйте ещё раз.",
            parse_mode="HTML",
        )
        return

    result = await cancel_booking_by_id(booking_id)
    if not result:
        await message.answer(
            "Активная запись с таким ID не найдена.",
            parse_mode="HTML",
        )
        return

    b_id, user_id, date_str, time_str, job_id = result
    cancel_reminder_job(message.bot["scheduler"], job_id)

    await message.answer(
        f"Запись ID <b>{b_id}</b> отменена.\n\n"
        f"Клиент ID: <code>{user_id}</code>\n"
        f"Дата: <b>{date_str}</b>\n"
        f"Время: <b>{time_str}</b>",
        parse_mode="HTML",
    )
    await state.set_state(AdminStates.choosing_action)
    await message.answer(
        "Админ-панель:", reply_markup=admin_menu_kb(), parse_mode="HTML"
    )


@router.message()
async def fallback_message(message: Message) -> None:
    """
    Ответ по умолчанию на непонятные сообщения.
    """
    is_admin = message.from_user.id == ADMIN_ID
    kb = main_menu_kb(is_admin=is_admin)
    await message.answer(
        "Пожалуйста, используйте кнопки меню ниже 😊",
        reply_markup=kb,
    )

