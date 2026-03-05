import aiosqlite
from typing import List, Optional, Tuple

from config import DB_PATH


async def init_db() -> None:
    """Создание таблиц, если их ещё нет."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id     INTEGER PRIMARY KEY,
                username    TEXT,
                full_name   TEXT,
                phone       TEXT,
                is_subscribed INTEGER DEFAULT 0
            );
            """
        )

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS working_days (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                date       TEXT UNIQUE,
                is_closed  INTEGER DEFAULT 0
            );
            """
        )

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS time_slots (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                day_id     INTEGER NOT NULL,
                time       TEXT NOT NULL,
                is_booked  INTEGER DEFAULT 0,
                FOREIGN KEY(day_id) REFERENCES working_days(id) ON DELETE CASCADE
            );
            """
        )

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS bookings (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id          INTEGER NOT NULL,
                username         TEXT,
                full_name        TEXT,
                phone            TEXT,
                date             TEXT NOT NULL,
                time             TEXT NOT NULL,
                status           TEXT DEFAULT 'active',
                reminder_job_id  TEXT,
                reminder_sent    INTEGER DEFAULT 0
            );
            """
        )

        await db.commit()


async def upsert_user(
    user_id: int,
    username: Optional[str],
    full_name: Optional[str],
) -> None:
    """Создаёт или обновляет пользователя в БД (без телефона)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO users (user_id, username, full_name)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username=excluded.username,
                full_name=excluded.full_name;
            """,
            (user_id, username, full_name),
        )
        await db.commit()


async def update_user_phone(user_id: int, phone: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET phone = ? WHERE user_id = ?;",
            (phone, user_id),
        )
        await db.commit()


async def set_user_subscription(user_id: int, is_subscribed: bool) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO users (user_id, is_subscribed)
            VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                is_subscribed=excluded.is_subscribed;
            """,
            (user_id, int(is_subscribed)),
        )
        await db.commit()


async def is_user_subscribed_db(user_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT is_subscribed FROM users WHERE user_id = ?;",
            (user_id,),
        ) as cursor:
            row = await cursor.fetchone()
            if row is None:
                return False
            return bool(row[0])


async def add_working_day(date_str: str) -> None:
    """Добавить рабочий день (если уже есть, просто игнорируем)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO working_days (date) VALUES (?);",
            (date_str,),
        )
        await db.commit()


async def close_working_day(date_str: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE working_days SET is_closed = 1 WHERE date = ?;",
            (date_str,),
        )
        await db.commit()


async def get_working_day_id(date_str: str) -> Optional[int]:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id FROM working_days WHERE date = ?;",
            (date_str,),
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else None


async def add_time_slot(date_str: str, time_str: str) -> None:
    """Добавить слот ко дню (автоматически создаёт день при необходимости)."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO working_days (date) VALUES (?);",
            (date_str,),
        )
        async with db.execute(
            "SELECT id FROM working_days WHERE date = ?;",
            (date_str,),
        ) as cursor:
            row = await cursor.fetchone()
            if row is None:
                return
            day_id = row[0]

        await db.execute(
            """
            INSERT INTO time_slots (day_id, time)
            VALUES (?, ?);
            """,
            (day_id, time_str),
        )
        await db.commit()


async def delete_time_slot(slot_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM time_slots WHERE id = ?;", (slot_id,))
        await db.commit()


async def get_available_dates(next_days: int = 30) -> List[str]:
    """
    Даты с доступными слотами в ближайшие next_days.
    Возвращает список строк 'YYYY-MM-DD'.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            """
            SELECT DISTINCT wd.date
            FROM working_days wd
            JOIN time_slots ts ON ts.day_id = wd.id
            WHERE wd.is_closed = 0
              AND ts.is_booked = 0
              AND date(wd.date) >= date('now')
              AND date(wd.date) <= date('now', ?);
            """,
            (f"+{next_days} day",),
        ) as cursor:
            rows = await cursor.fetchall()
            return [r[0] for r in rows]


async def get_available_time_slots(date_str: str) -> List[Tuple[int, str]]:
    """
    Доступные слоты времени для указанной даты.
    Возвращает список кортежей (slot_id, time_str).
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            """
            SELECT ts.id, ts.time
            FROM time_slots ts
            JOIN working_days wd ON ts.day_id = wd.id
            WHERE wd.date = ?
              AND wd.is_closed = 0
              AND ts.is_booked = 0
            ORDER BY ts.time;
            """,
            (date_str,),
        ) as cursor:
            rows = await cursor.fetchall()
            return [(r[0], r[1]) for r in rows]


async def user_has_active_booking(user_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            """
            SELECT COUNT(1)
            FROM bookings
            WHERE user_id = ? AND status = 'active';
            """,
            (user_id,),
        ) as cursor:
            row = await cursor.fetchone()
            return bool(row[0]) if row else False


async def create_booking(
    user_id: int,
    username: Optional[str],
    full_name: str,
    phone: str,
    date_str: str,
    time_str: str,
) -> Optional[int]:
    """
    Создаёт запись и помечает слот как занятый.
    Возвращает ID брони или None, если слот уже занят.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN;")
        try:
            # Проверяем, что слот ещё свободен
            async with db.execute(
                """
                SELECT ts.id
                FROM time_slots ts
                JOIN working_days wd ON ts.day_id = wd.id
                WHERE wd.date = ? AND ts.time = ? AND ts.is_booked = 0
                LIMIT 1;
                """,
                (date_str, time_str),
            ) as cursor:
                slot = await cursor.fetchone()
                if slot is None:
                    await db.execute("ROLLBACK;")
                    return None
                slot_id = slot[0]

            await db.execute(
                "UPDATE time_slots SET is_booked = 1 WHERE id = ?;",
                (slot_id,),
            )

            cursor = await db.execute(
                """
                INSERT INTO bookings (user_id, username, full_name, phone, date, time)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (user_id, username, full_name, phone, date_str, time_str),
            )
            booking_id = cursor.lastrowid

            await db.commit()
            return booking_id
        except Exception:
            await db.execute("ROLLBACK;")
            raise


async def set_booking_reminder_job(booking_id: int, job_id: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE bookings SET reminder_job_id = ? WHERE id = ?;",
            (job_id, booking_id),
        )
        await db.commit()


async def mark_reminder_sent(booking_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE bookings SET reminder_sent = 1 WHERE id = ?;",
            (booking_id,),
        )
        await db.commit()


async def cancel_booking_by_user(user_id: int) -> Optional[Tuple[int, str, str, Optional[str]]]:
    """
    Отменяет активную запись пользователя.
    Возвращает (booking_id, date, time, reminder_job_id) или None.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN;")
        try:
            async with db.execute(
                """
                SELECT id, date, time, reminder_job_id
                FROM bookings
                WHERE user_id = ? AND status = 'active'
                ORDER BY date, time
                LIMIT 1;
                """,
                (user_id,),
            ) as cursor:
                row = await cursor.fetchone()
                if row is None:
                    await db.execute("ROLLBACK;")
                    return None
                booking_id, date_str, time_str, job_id = row

            # Освобождаем слот
            await db.execute(
                """
                UPDATE time_slots
                SET is_booked = 0
                WHERE id IN (
                    SELECT ts.id
                    FROM time_slots ts
                    JOIN working_days wd ON ts.day_id = wd.id
                    WHERE wd.date = ? AND ts.time = ?
                );
                """,
                (date_str, time_str),
            )

            await db.execute(
                "UPDATE bookings SET status = 'cancelled' WHERE id = ?;",
                (booking_id,),
            )
            await db.commit()
            return booking_id, date_str, time_str, job_id
        except Exception:
            await db.execute("ROLLBACK;")
            raise


async def cancel_booking_by_id(booking_id: int) -> Optional[Tuple[int, int, str, str, Optional[str]]]:
    """
    Отмена записи по ID (для администратора).
    Возвращает (booking_id, user_id, date, time, reminder_job_id) или None.
    """
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN;")
        try:
            async with db.execute(
                """
                SELECT id, user_id, date, time, reminder_job_id
                FROM bookings
                WHERE id = ? AND status = 'active'
                LIMIT 1;
                """,
                (booking_id,),
            ) as cursor:
                row = await cursor.fetchone()
                if row is None:
                    await db.execute("ROLLBACK;")
                    return None
                b_id, user_id, date_str, time_str, job_id = row

            await db.execute(
                """
                UPDATE time_slots
                SET is_booked = 0
                WHERE id IN (
                    SELECT ts.id
                    FROM time_slots ts
                    JOIN working_days wd ON ts.day_id = wd.id
                    WHERE wd.date = ? AND ts.time = ?
                );
                """,
                (date_str, time_str),
            )

            await db.execute(
                "UPDATE bookings SET status = 'cancelled' WHERE id = ?;",
                (b_id,),
            )
            await db.commit()
            return b_id, user_id, date_str, time_str, job_id
        except Exception:
            await db.execute("ROLLBACK;")
            raise


async def get_user_active_booking(user_id: int) -> Optional[Tuple[int, str, str]]:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            """
            SELECT id, date, time
            FROM bookings
            WHERE user_id = ? AND status = 'active'
            ORDER BY date, time
            LIMIT 1;
            """,
            (user_id,),
        ) as cursor:
            row = await cursor.fetchone()
            if row is None:
                return None
            return row[0], row[1], row[2]


async def get_bookings_for_date(date_str: str) -> List[Tuple[int, int, str, str, str]]:
    """
    Записи на конкретную дату.
    Возвращает (id, user_id, full_name, phone, time).
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            """
            SELECT id, user_id, full_name, phone, time
            FROM bookings
            WHERE date = ? AND status = 'active'
            ORDER BY time;
            """,
            (date_str,),
        ) as cursor:
            rows = await cursor.fetchall()
            return [(r[0], r[1], r[2], r[3], r[4]) for r in rows]


async def get_slots_for_date(date_str: str) -> List[Tuple[int, str, int]]:
    """
    Все слоты для даты (для админа).
    Возвращает (slot_id, time, is_booked).
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            """
            SELECT ts.id, ts.time, ts.is_booked
            FROM time_slots ts
            JOIN working_days wd ON ts.day_id = wd.id
            WHERE wd.date = ?
            ORDER BY ts.time;
            """,
            (date_str,),
        ) as cursor:
            rows = await cursor.fetchall()
            return [(r[0], r[1], r[2]) for r in rows]


async def get_active_bookings_for_reminders() -> List[Tuple[int, int, str, str, int]]:
    """
    Получить активные записи для восстановления напоминаний.
    Возвращает (booking_id, user_id, date, time, reminder_sent).
    """
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            """
            SELECT id, user_id, date, time, reminder_sent
            FROM bookings
            WHERE status = 'active';
            """,
            (),
        ) as cursor:
            rows = await cursor.fetchall()
            return [(r[0], r[1], r[2], r[3], r[4]) for r in rows]

