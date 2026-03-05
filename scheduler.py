from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.date import DateTrigger

from config import TIMEZONE
from database import (
    get_active_bookings_for_reminders,
    mark_reminder_sent,
    set_booking_reminder_job,
)


def create_scheduler() -> AsyncIOScheduler:
    """Создаёт и возвращает экземпляр планировщика."""
    scheduler = AsyncIOScheduler(timezone=TIMEZONE)
    return scheduler


async def reminder_job(bot: Bot, booking_id: int, user_id: int, time_str: str) -> None:
    """
    Задача напоминания пользователю.
    """
    await bot.send_message(
        chat_id=user_id,
        text=(
            f"Напоминаем, что вы записаны на наращивание ресниц завтра в {time_str}.\n"
            f"Ждём вас ❤️"
        ),
    )
    await mark_reminder_sent(booking_id)


async def schedule_reminder_for_booking(
    scheduler: AsyncIOScheduler,
    bot: Bot,
    booking_id: int,
    user_id: int,
    date_str: str,
    time_str: str,
) -> Optional[str]:
    """
    Планирует напоминание за 24 часа до записи.
    Если до записи < 24 часов, напоминание не создаётся.
    Возвращает ID задачи или None.
    """
    appointment_dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
    reminder_dt = appointment_dt - timedelta(hours=24)
    now = datetime.now(tz=scheduler.timezone)

    # Если запись создана менее чем за 24 часа до визита — не создаём напоминание
    if reminder_dt <= now:
        return None

    trigger = DateTrigger(
        run_date=reminder_dt.astimezone(scheduler.timezone),
        timezone=scheduler.timezone,
    )

    job = scheduler.add_job(
        reminder_job,
        trigger=trigger,
        args=(bot, booking_id, user_id, time_str),
    )
    await set_booking_reminder_job(booking_id, job.id)
    return job.id


def cancel_reminder_job(scheduler: AsyncIOScheduler, job_id: Optional[str]) -> None:
    """Удаляет задачу напоминания, если она существует."""
    if not job_id:
        return
    try:
        scheduler.remove_job(job_id)
    except Exception:
        # Задача могла уже выполниться или быть отсутствующей — игнорируем
        pass


async def restore_reminders(scheduler: AsyncIOScheduler, bot: Bot) -> None:
    """
    Восстанавливает напоминания при старте бота
    из активных записей в БД.
    """
    bookings = await get_active_bookings_for_reminders()
    now = datetime.now(tz=scheduler.timezone)

    for booking_id, user_id, date_str, time_str, reminder_sent in bookings:
        appointment_dt = datetime.strptime(
            f"{date_str} {time_str}", "%Y-%m-%d %H:%M"
        )
        reminder_dt = appointment_dt - timedelta(hours=24)

        # Если напоминание уже было отправлено или момент напоминания в прошлом — пропускаем
        if reminder_sent or reminder_dt <= now:
            continue

        trigger = DateTrigger(
            run_date=reminder_dt.astimezone(scheduler.timezone),
            timezone=scheduler.timezone,
        )

        job = scheduler.add_job(
            reminder_job,
            trigger=trigger,
            args=(bot, booking_id, user_id, time_str),
        )
        await set_booking_reminder_job(booking_id, job.id)

