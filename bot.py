import sqlite3
import telebot
import threading
import time
import os
from datetime import datetime, timedelta, timezone
from telebot import types


# ================= НАСТРОЙКИ =================
TOKEN = os.getenv('BOT_TOKEN')
MASTER_ID = 756824935           # Telegram ID мастера
MASTER_USERNAME = '@sashad70'  # Ник мастера для сообщений клиенткам
DB_NAME = 'lash_bot.db'

MSK = timezone(timedelta(hours=3))

bot = telebot.TeleBot(TOKEN)

# ================= ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ВРЕМЕНИ =================
def now_msk():
    return datetime.now(MSK).replace(tzinfo=None)

def parse_slot_dt(dt_text):
    now = now_msk()
    dt_obj = datetime.strptime(f"{dt_text}.{now.year}", "%d.%m %H:%M.%Y")
    if dt_obj.month < now.month and (now.month - dt_obj.month) > 6:
        dt_obj = dt_obj.replace(year=now.year + 1)
    return dt_obj

def format_slot_pretty(dt_text):
    try:
        dt_obj = parse_slot_dt(dt_text)
        weekdays = ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс']
        months = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек']
        return f"{weekdays[dt_obj.weekday()]}, {dt_obj.day} {months[dt_obj.month - 1]} {dt_obj.strftime('%H:%M')}"
    except Exception:
        return dt_text

def sort_by_dt(rows, dt_index=0):
    def key_func(row):
        try:
            return parse_slot_dt(row[dt_index])
        except Exception:
            return datetime.max
    return sorted(rows, key=key_func)

# ================= БАЗА ДАННЫХ =================
def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS services (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS slots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date_time TEXT UNIQUE,
            status TEXT DEFAULT 'free'
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            slot_id INTEGER,
            client_name TEXT,
            client_username TEXT,
            client_chat_id INTEGER,
            service TEXT,
            reminded_day_before INTEGER DEFAULT 0,
            reminded_2h INTEGER DEFAULT 0,
            FOREIGN KEY(slot_id) REFERENCES slots(id)
        )
    ''')
    
    cursor.execute("SELECT COUNT(*) FROM services")
    if cursor.fetchone()[0] == 0:
        default_services = [
            ("Услуга 1 (Классика)",),
            ("Услуга 2 (1.5D)",),
            ("Услуга 3 (2D)",),
            ("Услуга 4 (3D)",),
            ("Услуга 5 (Мокрый эффект)",),
            ("Услуга 6 (Лучи / Ким)",),
            ("Услуга 7 (Снятие)",),
            ("Услуга 8 (Ламинирование)",),
            ("Услуга 9 (Коррекция)",),
        ]
        cursor.executemany("INSERT INTO services (name) VALUES (?)", default_services)
        
    conn.commit()
    conn.close()

init_db()

def update_past_slots():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT id, date_time, status FROM slots WHERE status != 'completed'")
    slots = cursor.fetchall()
    
    now = now_msk()
    for slot_id, dt_text, status in slots:
        try:
            if parse_slot_dt(dt_text) < now:
                if status in ['busy', 'pending']:
                    cursor.execute("UPDATE slots SET status = 'completed' WHERE id = ?", (slot_id,))
                elif status == 'free':
                    cursor.execute("DELETE FROM slots WHERE id = ?", (slot_id,))
        except Exception:
            pass
            
    conn.commit()
    conn.close()

# ================= КЛАВИАТУРЫ И СТАРТ =================
MASTER_BUTTONS = ["➕ Добавить окошки", "📋 Расписание", "🔄 Перенести запись", "⚙️ Услуги"]
def get_master_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(types.KeyboardButton("➕ Добавить окошки"), types.KeyboardButton("📋 Расписание"))
    kb.add(types.KeyboardButton("🔄 Перенести запись"), types.KeyboardButton("⚙️ Услуги"))
    return kb

def get_client_keyboard():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(types.KeyboardButton("🗓 Записаться"), types.KeyboardButton("✨ Мои записи"))
    return kb

@bot.message_handler(commands=['start'])
def start_cmd(message):
    if message.chat.id == MASTER_ID:
        bot.send_message(message.chat.id, "Привет! Панель управления записью на ресницы готова 👇", reply_markup=get_master_keyboard())
    else:
        bot.send_message(message.chat.id, "Привет! ✨ Добро пожаловать на запись на наращивание ресниц.", reply_markup=get_client_keyboard())
        show_services_for_client(message)

# ================= АДМИНКА: ДОБАВЛЕНИЕ ОКОШЕК =================
@bot.message_handler(func=lambda m: m.chat.id == MASTER_ID and m.text == "➕ Добавить окошки")
def ask_slot_date(message):
    msg = bot.send_message(message.chat.id, "Введите *дату* в формате ДД.ММ (например: 28.11):", parse_mode="Markdown")
    bot.register_next_step_handler(msg, ask_slot_times)

def ask_slot_times(message):
    date_text = message.text.strip()
    if date_text == '/start' or date_text in MASTER_BUTTONS:
        bot.send_message(message.chat.id, "Добавление отменено.", reply_markup=get_master_keyboard())
        return

    if len(date_text) < 4 or '.' not in date_text:
        msg = bot.send_message(message.chat.id, "❌ Неверный формат. Введите дату как 28.11:", parse_mode="Markdown")
        bot.register_next_step_handler(msg, ask_slot_times)
        return

    msg = bot.send_message(
        message.chat.id,
        f"Дата: *{date_text}*\n\nТеперь введите время окошек через запятую:\nНапример: 10:00, 12:30, 15:00, 17:30",
        parse_mode="Markdown"
    )
    bot.register_next_step_handler(msg, save_multiple_slots, date_text)

def save_multiple_slots(message, date_text):
    times_text = message.text.strip()
    if times_text == '/start' or times_text in MASTER_BUTTONS:
        bot.send_message(message.chat.id, "Добавление отменено.", reply_markup=get_master_keyboard())
        return

    times = [t.strip() for t in times_text.split(',') if t.strip()]
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    added, duplicates = [], []
    for t in times:
        if ':' not in t:
            continue
        slot_text = f"{date_text} {t}"
        try:
            cursor.execute("INSERT INTO slots (date_time) VALUES (?)", (slot_text,))
            added.append(t)
        except sqlite3.IntegrityError:
            duplicates.append(t)
            
    conn.commit()
    conn.close()

    resp = f"📅 *Итоги по дате {date_text}:*\n\n"
    if added:
        resp += "✅ Добавлены: " + ", ".join(added) + "\n"
    if duplicates:
        resp += "⚠️ Уже были: " + ", ".join(duplicates) + "\n"
    if not added and not duplicates:
        resp += "❌ Ничего не добавлено. Проверьте формат времени (10:00, 12:30).\n"

    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("➕ На другую дату", callback_data="add_more_yes"),
        types.InlineKeyboardButton("🏠 В меню", callback_data="add_more_no")
    )
    bot.send_message(message.chat.id, resp, parse_mode="Markdown", reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data in ['add_more_yes', 'add_more_no'])
def handle_add_more(call):
    bot.answer_callback_query(call.id)
    if call.data == 'add_more_yes':
        msg = bot.send_message(call.message.chat.id, "Введите *дату* в формате ДД.ММ (например: 29.11):", parse_mode="Markdown")
        bot.register_next_step_handler(msg, ask_slot_times)
    else:
        bot.send_message(call.message.chat.id, "Главное меню 👇", reply_markup=get_master_keyboard())

# ================= АДМИНКА: ИНТЕРАКТИВНОЕ РАСПИСАНИЕ =================
@bot.message_handler(func=lambda m: m.chat.id == MASTER_ID and m.text == "📋 Расписание")
def show_schedule(message):
    update_past_slots()
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT s.id, s.date_time, s.status, b.client_username, b.service, b.client_name
        FROM slots s
        LEFT JOIN bookings b ON s.id = b.slot_id
        WHERE s.status IN ('free', 'pending', 'busy')
    ''')
    rows = sort_by_dt(cursor.fetchall(), dt_index=1)
    conn.close()

    if not rows:
        bot.send_message(message.chat.id, "Расписание пока пустое.")
        return

    response = "Расписание:\n"
    kb = types.InlineKeyboardMarkup()
    buttons = []
    for slot_id, slot_time, status, username, service, client_name in rows:
        pretty = format_slot_pretty(slot_time)
        client_tag = f"@{username}" if username and username != "нет" else (client_name or "клиент")
        
        if status == 'free':
            response += f"• {pretty} — свободно\n"
            buttons.append(types.InlineKeyboardButton(f"🗑 {slot_time}", callback_data=f"delete_{slot_id}"))
        elif status == 'pending':
            response += f"• {pretty} — {service} (PENDING) — {client_tag}\n"
            buttons.append(types.InlineKeyboardButton(f"✅ {slot_time}", callback_data=f"confirm_{slot_id}"))
        elif status == 'busy':
            response += f"• {pretty} — {service} (CONFIRMED) — {client_tag}\n"
            buttons.append(types.InlineKeyboardButton(f"❌ {slot_time}", callback_data=f"cancel_{slot_id}"))

    for i in range(0, len(buttons), 2):
        if i + 1 < len(buttons):
            kb.add(buttons[i], buttons[i + 1])
        else:
            kb.add(buttons[i])

    bot.send_message(message.chat.id, response, parse_mode=None, reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith('delete_'))
def handle_delete_slot(call):
    slot_id = call.data.split('_')[1]
    bot.answer_callback_query(call.id)
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT date_time FROM slots WHERE id = ? AND status = 'free'", (slot_id,))
    slot = cursor.fetchone()
    if slot:
        cursor.execute("DELETE FROM slots WHERE id = ?", (slot_id,))
        conn.commit()
        bot.edit_message_text(f"🗑 Окошко {slot[0]} удалено.", call.message.chat.id, call.message.message_id)
        if call.message.text and "Расписание:" in call.message.text:
            show_schedule(call.message)
    conn.close()

# ================= АДМИНКА: ПЕРЕНОС ЗАПИСИ =================
@bot.message_handler(func=lambda m: m.chat.id == MASTER_ID and m.text == "🔄 Перенести запись")
def start_reschedule(message):
    update_past_slots()
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT s.id, s.date_time, b.client_name, b.service
        FROM slots s JOIN bookings b ON s.id = b.slot_id
        WHERE s.status IN ('busy', 'pending')
    ''')
    active = sort_by_dt(cursor.fetchall(), dt_index=1)
    conn.close()

    if not active:
        bot.send_message(message.chat.id, "Нет активных записей для переноса.")
        return

    kb = types.InlineKeyboardMarkup()
    for slot_id, dt, name, srv in active:
        kb.add(types.InlineKeyboardButton(f"{dt} — {name} ({srv})", callback_data=f"resched_pick_{slot_id}"))
    bot.send_message(message.chat.id, "Выберите запись, которую нужно перенести:", reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith('resched_pick_'))
def pick_new_slot_for_reschedule(call):
    old_slot_id = call.data.split('_')[2]
    bot.answer_callback_query(call.id)
    
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT id, date_time FROM slots WHERE status = 'free'")
    free_slots = sort_by_dt(cursor.fetchall(), dt_index=1)
    conn.close()

    if not free_slots:
        bot.edit_message_text("Нет свободных окошек для переноса. Сначала добавьте новое время.", call.message.chat.id, call.message.message_id)
        return

    kb = types.InlineKeyboardMarkup()
    for new_slot_id, dt in free_slots:
        kb.add(types.InlineKeyboardButton(f"➡️ {dt}", callback_data=f"resched_to_{old_slot_id}_{new_slot_id}"))
    bot.edit_message_text("Выберите новое свободное окошко:", call.message.chat.id, call.message.message_id, reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith('resched_to_'))
def execute_reschedule(call):
    _, _, old_slot_id, new_slot_id = call.data.split('_')
    bot.answer_callback_query(call.id, "Запись перенесена!")

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    cursor.execute("SELECT date_time, status FROM slots WHERE id = ?", (old_slot_id,))
    old_slot = cursor.fetchone()
    cursor.execute("SELECT date_time, status FROM slots WHERE id = ?", (new_slot_id,))
    new_slot = cursor.fetchone()
    cursor.execute("SELECT client_chat_id, client_name, service FROM bookings WHERE slot_id = ?", (old_slot_id,))
    booking = cursor.fetchone()

    if not old_slot or not new_slot or new_slot[1] != 'free' or not booking:
        bot.edit_message_text("Ошибка переноса: слот уже занят или запись не найдена.", call.message.chat.id, call.message.message_id)
        conn.close()
        return

    old_dt, old_status = old_slot
    new_dt = new_slot[0]
    client_chat_id, client_name, service = booking

    cursor.execute("UPDATE slots SET status = 'free' WHERE id = ?", (old_slot_id,))
    cursor.execute("UPDATE slots SET status = ? WHERE id = ?", (old_status, new_slot_id))
    cursor.execute("""
        UPDATE bookings 
        SET slot_id = ?, reminded_day_before = 0, reminded_2h = 0 
        WHERE slot_id = ?
    """, (new_slot_id, old_slot_id))
    conn.commit()
    conn.close()

    bot.edit_message_text(
        f"✅ Запись клиента {client_name} перенесена:\n{old_dt} ➡️ {new_dt}",
        call.message.chat.id, call.message.message_id
    )

    if client_chat_id:
        client_msg = (
            f"🔄 Ваша запись перенесена мастером!\n\n"
            f"👤 Мастер: {MASTER_USERNAME}\n"
            f"✨ Услуга: {service}\n"
            f"📅 Новое время: {format_slot_pretty(new_dt)}\n\n"
            f"Ждём вас!"
        )
        try:
            bot.send_message(client_chat_id, client_msg)
        except Exception:
            pass

# ================= АДМИНКА: УПРАВЛЕНИЕ УСЛУГАМИ =================
@bot.message_handler(func=lambda m: m.chat.id == MASTER_ID and m.text == "⚙️ Услуги")
def manage_services(message):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT id, name FROM services ORDER BY id ASC")
    services = cursor.fetchall()
    conn.close()

    kb = types.InlineKeyboardMarkup()
    for srv_id, name in services:
        kb.add(types.InlineKeyboardButton(f"🗑 {name}", callback_data=f"delsrv_{srv_id}"))
    kb.add(types.InlineKeyboardButton("➕ Добавить услугу", callback_data="addsrv"))
    
    bot.send_message(message.chat.id, "Нажмите на услугу, чтобы удалить её, или добавьте новую:", reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith('delsrv_'))
def delete_service(call):
    srv_id = call.data.split('_')[1]
    bot.answer_callback_query(call.id, "Услуга удалена")
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM services WHERE id = ?", (srv_id,))
    conn.commit()
    conn.close()
    bot.delete_message(call.message.chat.id, call.message.message_id)
    manage_services(call.message)

@bot.callback_query_handler(func=lambda c: c.data == 'addsrv')
def ask_new_service(call):
    bot.answer_callback_query(call.id)
    msg = bot.send_message(call.message.chat.id, "Введите название новой услуги (можно с ценой, например: 2D — 2500₽):", parse_mode="Markdown")
    bot.register_next_step_handler(msg, save_new_service)

def save_new_service(message):
    name = message.text.strip()
    if name == '/start' or name in MASTER_BUTTONS:
        bot.send_message(message.chat.id, "Отменено.", reply_markup=get_master_keyboard())
        return
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute("INSERT INTO services (name) VALUES (?)", (name,))
        conn.commit()
        bot.send_message(message.chat.id, f"✅ Услуга «{name}» добавлена.")
    except sqlite3.IntegrityError:
        bot.send_message(message.chat.id, "⚠️ Такая услуга уже есть.")
    conn.close()
    manage_services(message)

# ================= ИНТЕРФЕЙС КЛИЕНТКИ =================
@bot.message_handler(func=lambda m: m.text == "🗓 Записаться" and m.chat.id != MASTER_ID)
def show_services_for_client(message):
    update_past_slots()
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT id, name FROM services ORDER BY id ASC")
    services = cursor.fetchall()
    conn.close()

    if not services:
        bot.send_message(message.chat.id, "Список услуг пока пуст.")
        return

    kb = types.InlineKeyboardMarkup()
    for srv_id, name in services:
        kb.add(types.InlineKeyboardButton(name, callback_data=f"pick_srv_{srv_id}"))
    bot.send_message(message.chat.id, "Выберите услугу:", reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith('pick_srv_'))
def show_slots_for_service(call):
    srv_id = call.data.split('_')[2]
    bot.answer_callback_query(call.id)

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM services WHERE id = ?", (srv_id,))
    srv = cursor.fetchone()
    cursor.execute("SELECT id, date_time FROM slots WHERE status = 'free'")
    free_slots = sort_by_dt(cursor.fetchall(), dt_index=1)
    conn.close()

    if not srv:
        return
    if not free_slots:
        bot.edit_message_text("К сожалению, свободных окошек сейчас нет. Загляните позже!", call.message.chat.id, call.message.message_id)
        return

    kb = types.InlineKeyboardMarkup()
    buttons = [types.InlineKeyboardButton(dt, callback_data=f"book_{slot_id}_{srv_id}") for slot_id, dt in free_slots]
    for i in range(0, len(buttons), 2):
        if i + 1 < len(buttons):
            kb.add(buttons[i], buttons[i + 1])
        else:
            kb.add(buttons[i])

    bot.edit_message_text(f"Услуга: {srv[0]}\n\nВыберите удобную дату и время:", call.message.chat.id, call.message.message_id, reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith('book_'))
def handle_booking(call):
    _, slot_id, srv_id = call.data.split('_')
    bot.answer_callback_query(call.id)

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT date_time, status FROM slots WHERE id = ?", (slot_id,))
    slot = cursor.fetchone()
    cursor.execute("SELECT name FROM services WHERE id = ?", (srv_id,))
    srv = cursor.fetchone()
    cursor.execute("SELECT client_name FROM bookings WHERE client_chat_id = ? ORDER BY id DESC LIMIT 1", (call.message.chat.id,))
    known_client = cursor.fetchone()
    conn.close()

    if not slot or slot[1] != 'free' or not srv:
        bot.edit_message_text("Извините, это окошко уже заняли 😔 Выберите другое.", call.message.chat.id, call.message.message_id)
        return

    slot_time, service_name = slot[0], srv[0]
    bot.edit_message_text(f"Вы выбрали: {slot_time}\nУслуга: {service_name}", call.message.chat.id, call.message.message_id)

    if known_client:
        execute_booking(call.message.chat.id, slot_id, slot_time, known_client[0], call.from_user.username or "нет", service_name)
    else:
        msg = bot.send_message(call.message.chat.id, "Напишите ваше имя для записи:")
        bot.register_next_step_handler(msg, finalize_booking, slot_id, slot_time, service_name)

def finalize_booking(message, slot_id, slot_time, service_name):
    execute_booking(message.chat.id, slot_id, slot_time, message.text.strip(), message.from_user.username or "нет", service_name)

def execute_booking(chat_id, slot_id, slot_time, client_name, client_username, service_name):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("UPDATE slots SET status = 'pending' WHERE id = ?", (slot_id,))
    cursor.execute(
        "INSERT INTO bookings (slot_id, client_name, client_username, client_chat_id, service) VALUES (?, ?, ?, ?, ?)",
        (slot_id, client_name, client_username, chat_id, service_name)
    )
    conn.commit()
    conn.close()

    bot.send_message(chat_id, f"⏳ Заявка на {format_slot_pretty(slot_time)} отправлена мастеру! Ожидайте подтверждения.")

    client_tag = f"@{client_username}" if client_username != "нет" else "нет username"
    notification = (
        f"🆕 Новая заявка\n"
        f"Клиент: {client_name} ({client_tag})\n"
        f"Время: {format_slot_pretty(slot_time)}\n"
        f"Услуга: {service_name}\n"
        f"Статус: PENDING"
    )
    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("✅ Подтвердить", callback_data=f"confirm_{slot_id}"),
        types.InlineKeyboardButton("⛔️ Отклонить", callback_data=f"reject_{slot_id}")
    )
    bot.send_message(MASTER_ID, notification, reply_markup=kb)

# ================= ПОДТВЕРЖДЕНИЕ / ОТКЛОНЕНИЕ / ОТМЕНА =================
@bot.callback_query_handler(func=lambda c: c.data.startswith('confirm_'))
def handle_confirm(call):
    slot_id = call.data.split('_')[1]
    bot.answer_callback_query(call.id, "Запись подтверждена!")

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("UPDATE slots SET status = 'busy' WHERE id = ?", (slot_id,))
    conn.commit()
    cursor.execute("SELECT b.client_chat_id, s.date_time, b.service FROM bookings b JOIN slots s ON b.slot_id = s.id WHERE s.id = ?", (slot_id,))
    info = cursor.fetchone()
    conn.close()

    if call.message.text and "Статус: PENDING" in call.message.text:
        bot.edit_message_text(call.message.text.replace("Статус: PENDING", "Статус: ✅ CONFIRMED"), call.message.chat.id, call.message.message_id)
    elif call.message.text and "Расписание:" in call.message.text:
        bot.edit_message_text(f"✅ Запись на {info[1] if info else ''} подтверждена.", call.message.chat.id, call.message.message_id)
        show_schedule(call.message)

    if info:
        client_chat_id, slot_time, service_name = info
        msg = (
            f"✅ Ваша запись подтверждена!\n\n"
            f"👤 Мастер: {MASTER_USERNAME}\n"
            f"✨ Услуга: {service_name}\n"
            f"📅 Дата и время: {format_slot_pretty(slot_time)}\n\n"
            f"Пожалуйста, не опаздывайте 💞"
        )
        try:
            bot.send_message(client_chat_id, msg)
        except Exception:
            pass

@bot.callback_query_handler(func=lambda c: c.data.startswith(('reject_', 'cancel_')))
def handle_reject_or_cancel(call):
    action, slot_id = call.data.split('_')
    bot.answer_callback_query(call.id)

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT b.client_chat_id, s.date_time, b.service, b.client_name FROM bookings b JOIN slots s ON b.slot_id = s.id WHERE s.id = ?", (slot_id,))
    info = cursor.fetchone()

    if info:
        client_chat_id, slot_time, service_name, client_name = info
        cursor.execute("DELETE FROM bookings WHERE slot_id = ?", (slot_id,))
        cursor.execute("UPDATE slots SET status = 'free' WHERE id = ?", (slot_id,))
        conn.commit()

        if call.message.text and "Статус: PENDING" in call.message.text:
            bot.edit_message_text(call.message.text.replace("Статус: PENDING", "Статус: ❌ REJECTED"), call.message.chat.id, call.message.message_id)
        else:
            bot.edit_message_text(f"❌ Запись клиента {client_name} на {slot_time} отменена.", call.message.chat.id, call.message.message_id)
            if call.message.text and "Расписание:" in call.message.text:
                show_schedule(call.message)

        client_msg = (
            f"❌ Ваша запись отменена\n\n"
            f"👤 Мастер: {MASTER_USERNAME}\n"
            f"✨ Услуга: {service_name}\n"
            f"📅 Время: {format_slot_pretty(slot_time)}"
        )
        try:
            bot.send_message(client_chat_id, client_msg)
        except Exception:
            pass
    conn.close()

@bot.message_handler(func=lambda m: m.text == "✨ Мои записи" and m.chat.id != MASTER_ID)
def show_client_history(message):
    update_past_slots()
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT s.id, s.date_time, s.status, b.service
        FROM slots s JOIN bookings b ON s.id = b.slot_id
        WHERE b.client_chat_id = ?
    ''', (message.chat.id,))
    records = sort_by_dt(cursor.fetchall(), dt_index=1)
    conn.close()

    if not records:
        bot.send_message(message.chat.id, "У вас пока нет записей.")
        return

    active = [r for r in records if r[2] in ('busy', 'pending')]
    history = [r for r in records if r[2] == 'completed']

    if active:
        bot.send_message(message.chat.id, "✨ Ваши предстоящие записи:")
        for slot_id, dt, status, srv in active:
            status_text = "⏳ Ожидает подтверждения" if status == 'pending' else "✅ Подтверждена"
            kb = types.InlineKeyboardMarkup()
            kb.add(types.InlineKeyboardButton("❌ Отменить запись", callback_data=f"clientcancel_{slot_id}"))
            bot.send_message(message.chat.id, f"{format_slot_pretty(dt)} — {srv}\nСтатус: {status_text}", reply_markup=kb)

    if history:
        hist_text = "📖 История визитов:\n" + "\n".join(f"• {dt} ({srv})" for _, dt, _, srv in history)
        bot.send_message(message.chat.id, hist_text)

@bot.callback_query_handler(func=lambda c: c.data.startswith('clientcancel_'))
def handle_client_cancel(call):
    slot_id = call.data.split('_')[1]
    bot.answer_callback_query(call.id)
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT s.date_time, b.client_name, b.client_username, b.service
        FROM slots s JOIN bookings b ON s.id = b.slot_id
        WHERE s.id = ? AND b.client_chat_id = ?
    ''', (slot_id, call.message.chat.id))
    info = cursor.fetchone()

    if info:
        slot_time, name, username, srv = info
        cursor.execute("DELETE FROM bookings WHERE slot_id = ?", (slot_id,))
        cursor.execute("UPDATE slots SET status = 'free' WHERE id = ?", (slot_id,))
        conn.commit()

        bot.edit_message_text(f"❌ Ваша запись на {format_slot_pretty(slot_time)} отменена.", call.message.chat.id, call.message.message_id)
        tag = f"@{username}" if username and username != "нет" else "нет username"
        bot.send_message(
            MASTER_ID,
            f"⚠️ Клиент отменил запись!\n\n👤 {name} ({tag})\n✨ {srv}\n📅 {format_slot_pretty(slot_time)}\n\nОкошко снова свободно."
        )
    conn.close()

# ================= АВТОМАТИЧЕСКИЕ НАПОМИНАНИЯ (МСК) =================
def check_and_send_reminders():
    now = now_msk()
    tomorrow_date = (now + timedelta(days=1)).date()

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT b.id, b.client_chat_id, s.date_time, b.service, b.reminded_day_before, b.reminded_2h
        FROM bookings b
        JOIN slots s ON b.slot_id = s.id
        WHERE s.status = 'busy'
    ''')
    rows = cursor.fetchall()

    for booking_id, chat_id, slot_time, service, rem_day, rem_2h in rows:
        try:
            slot_dt = parse_slot_dt(slot_time)
        except Exception:
            continue

        if rem_day == 0 and slot_dt.date() == tomorrow_date and now.hour >= 16:
            msg = (
                f"🔔 Напоминание о записи!\n\n"
                f"Завтра вы записаны к мастеру: {MASTER_USERNAME}\n"
                f"✨ Услуга: {service}\n"
                f"🕐 Время: {slot_dt.strftime('%H:%M')}\n\n"
                f"Пожалуйста, не опаздывайте 💞"
            )
            try:
                bot.send_message(chat_id, msg)
            except Exception:
                pass
            cursor.execute("UPDATE bookings SET reminded_day_before = 1 WHERE id = ?", (booking_id,))
            conn.commit()

        time_left = slot_dt - now
        if rem_2h == 0 and timedelta(0) < time_left <= timedelta(hours=2):
            msg = (
                f"⏰ Напоминаем: до вашей записи осталось менее 2 часов!\n\n"
                f"👤 Мастер: {MASTER_USERNAME}\n"
                f"✨ Услуга: {service}\n"
                f"🕐 Время: {slot_dt.strftime('%H:%M')}\n\n"
                f"Ждём вас 💞"
            )
            try:
                bot.send_message(chat_id, msg)
            except Exception:
                pass
            cursor.execute("UPDATE bookings SET reminded_2h = 1 WHERE id = ?", (booking_id,))
            conn.commit()

    conn.close()

def reminder_scheduler():
    while True:
        try:
            check_and_send_reminders()
        except Exception as e:
            print(f"Ошибка в планировщике: {e}")
        time.sleep(30)

if __name__ == '__main__':
    threading.Thread(target=reminder_scheduler, daemon=True).start()
    print("Бот для ресниц запущен (время МСК)...")
    bot.infinity_polling()