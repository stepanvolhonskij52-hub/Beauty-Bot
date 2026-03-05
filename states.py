from aiogram.fsm.state import State, StatesGroup


class BookingStates(StatesGroup):
    choosing_date = State()
    choosing_time = State()
    entering_name = State()
    entering_phone = State()
    confirming = State()


class AdminStates(StatesGroup):
    choosing_action = State()
    entering_day_for_add = State()
    entering_day_for_slots = State()
    entering_time_for_slot_add = State()
    entering_day_for_view = State()
    entering_booking_id_for_cancel = State()
    entering_day_for_close = State()

