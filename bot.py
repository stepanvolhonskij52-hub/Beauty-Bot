import asyncio

from aiogram import Bot, Dispatcher
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from config import BOT_TOKEN
from database import init_db
from handlers import router
from scheduler import create_scheduler, restore_reminders


async def main() -> None:
    """Точка входа в бота."""
    await init_db()

    bot = Bot(token=BOT_TOKEN, parse_mode=ParseMode.HTML)
    storage = MemoryStorage()
    dp = Dispatcher(storage=storage)

    # Планировщик напоминаний
    scheduler = create_scheduler()
    bot["scheduler"] = scheduler

    # Роутеры
    dp.include_router(router)

    # Запуск планировщика и восстановление задач
    scheduler.start()
    await restore_reminders(scheduler, bot)

    # Запуск бота
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

