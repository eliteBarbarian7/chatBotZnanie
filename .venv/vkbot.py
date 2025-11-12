from vk_api import VkApi
import vk_api
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType
from vk_api.keyboard import VkKeyboard, VkKeyboardColor
import random
import sqlite3
import os
import requests
import logging
import sys
from PIL import Image
import io
import time
import pytz
import socket
from urllib3.util.retry import Retry
from requests.adapters import HTTPAdapter
import json
from datetime import datetime, timezone , timedelta
import threading
from io import BytesIO
import qrcode
import concurrent.futures
import secrets
import re
import hashlib
from vk_api.utils import get_random_id



# Настройка логирования
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


TOKEN = "vk1.a.EdELC2ZLnXrYmA9FMaX8l0AclZtkxUtTp0q0smpuUko6E2McDMzYo2bNYZ1f4e0j0UvpS1LTbntjx7_nd43eLTYxz-wy7e5w_Al79ba4kgORmpeKkJFwHXIdWWBGtnEOZv0fTkTdRm05bOFFagFyJojbx-PDjJWQzdewQPmT4BocUqnDXKlta_1Z7Y7a2StumB80mKXggQS4jTTZ20jnuA"
vk_session = VkApi(token=TOKEN)
vk = vk_session.get_api()
GROUP_ID = 224590915
ADMIN_IDS = [376397690, 458023136]
SECRET_KEY = "1"
DEFAULT_BALANCE = 0
QR_EXPIRY_MINUTES = 5
# Настраиваем сессию с повторами


# Инициализируем LongPoll
longpoll = VkBotLongPoll(vk_session, GROUP_ID)
# Отслеживание состояния
waiting_for_photo = {}
user_states = {}

# Настройки базы данных
DATABASE_FILE = "my_database.db"
USERS_TABLE = "users"
QR_CODES = {}

processed_events = set()

# Определяем временную зону PDT (UTC-7)
PDT = timezone(timedelta(hours=-7))

db_connection = None  # Глобальная переменная для хранения соединения

def get_db():
    global db_connection
    if db_connection is None:
        db_connection = sqlite3.connect(DATABASE_FILE, check_same_thread=False)
    return db_connection



def handle_url_token(token):
    # Обработка токена аналогично handle_token_message
    user_id_from_token = verify_token(token)

    if not user_id_from_token:
        return "❌ Токен недействителен или истёк."

    db = get_db()
    cursor = db.cursor()

    cursor.execute('''
           INSERT OR IGNORE INTO users (user_id, balance) VALUES (?, 0)
       ''', (user_id_from_token,))

    cursor.execute('''
           UPDATE users SET balance = balance + ? WHERE user_id = ?
       ''', (10, user_id_from_token))
    db.commit()

    return "✅ Вам было зачислено 10 баллов за посещение лекции."



def save_token(full_token, user_id):
    """Сохранение токена в базу данных с user_id"""
    try:
        db = get_db()
        cursor = db.cursor()
        cursor.execute('''
            INSERT INTO tokens (token, user_id)
            VALUES (?, ?)
        ''', (full_token, user_id))
        db.commit()
        logger.info(f"✅ Токен сохранен для пользователя {user_id}")
        return True
    except Exception as e:
        logger.error(f"❌ Ошибка сохранения токена: {str(e)}")
        db.rollback()
        return False



def verify_token(token):
    db = get_db()
    cursor = db.cursor()
    five_minutes_ago = (datetime() - timedelta(minutes=5)).strftime('%Y-%m-%d %H:%M:%S')

    # Выбираем токен, созданный в течении 5 минут
    cursor.execute('''
        SELECT user_id FROM tokens
        WHERE token = ? AND created_at >= ?
    ''', (token, five_minutes_ago))
    result = cursor.fetchone()

    if not result:
        return None

    user_id = result[0]

    # Удаляем токен из БД, чтобы его нельзя было использовать повторно
    cursor.execute("DELETE FROM tokens WHERE token = ?", (token,))
    db.commit()

    return user_id




# Функция генерации токена
def generate_token(user_id):
    """Генерация уникального токена с включением user_id"""
    token = f"QR{secrets.token_urlsafe(16).replace('-', '').replace('_', '')}_{user_id}"
    return token

# Функция генерации QR-кода
def generate_qr(vk, user_id):
    try:

        # Получаем данные пользователя
        user_data = get_user_data(user_id)
        if not user_data:
            raise Exception("Не удалось получить данные пользователя")

        # Формируем ФИО
        last_name = user_data.get('last_name', 'Не указано')
        first_name = user_data.get('first_name', 'Не указано')
        otchestvo = user_data.get('otchestvo', '')
        fio = f"{last_name} {first_name} {otchestvo}".strip()



        # Генерируем токен
        full_token = generate_token(user_id)

        # Сохраняем токен с user_id в БД
        if not save_token(full_token, user_id):
            raise Exception("Не удалось сохранить токен в базу данных")

        # Генерация QR-кода
        url = f"https://vk.me/kemsuznanie?token={full_token}"
        qr = qrcode.make(url)
        img_io = BytesIO()
        qr.save(img_io, format='PNG')
        img_io.seek(0)

        # Загрузка фото в VK
        upload_server = vk.photos.getMessagesUploadServer(peer_id=user_id)
        upload_url = upload_server['upload_url']
        files = {'photo': ('qr_code.png', img_io.getvalue(), 'image/png')}
        res = requests.post(upload_url, files=files)
        upload_result = res.json()

        if not upload_result.get('photo'):
            raise Exception("Не удалось загрузить фото")

        photo = vk.photos.saveMessagesPhoto(
            photo=upload_result['photo'],
            server=upload_result['server'],
            hash=upload_result['hash']
        )[0]

        attachment = f"photo{photo['owner_id']}_{photo['id']}"
        message = (f"Пожалуйста, покажите этот QR-код преподавателю.\n\n"
                   f"ФИО: {fio}\n"
                   f"ID: {user_id}")
        vk.messages.send(
            user_id=user_id,
            message=message,
            attachment=attachment,
            random_id=random.randint(1, 2 ** 32)
        )

    except Exception as e:
        logger.error(f"Ошибка при генерации QR-кода: {str(e)}")
        try:
            vk.messages.send(
                user_id=user_id,
                message="Произошла ошибка при создании QR-кода.",
                random_id=random.randint(1, 2 ** 32)
            )
        except:
            pass

# Адаптеры SQLite для работы с датами
def adapt_datetime(dt):
    return dt.isoformat()

def convert_datetime(text):
    return datetime.datetime.fromisoformat(text)

sqlite3.register_adapter(datetime, adapt_datetime)
sqlite3.register_converter("DATETIME", convert_datetime)

def check_network_connectivity(host="api.vk.com", port=443, timeout=5):
    try:
        socket.create_connection((host, port), timeout=timeout)
        logger.info(f"Подключение к {host}:{port} успешно.")
        return True
    except (socket.gaierror, socket.timeout, OSError) as e:
        logger.error(f"Ошибка подключения к {host}:{port}: {e}")
        return False



def has_received_profile_bonus(user_id):
    conn = sqlite3.connect(DATABASE_FILE, check_same_thread=False)
    cursor = conn.cursor()
    try:
        cursor.execute(f"""
            SELECT profile_completed_bonus FROM {USERS_TABLE} WHERE user_id = ?
        """, (user_id,))
        result = cursor.fetchone()
        return result[0] if result else 0
    except Exception as e:
        logger.error(f"Ошибка при проверке статуса бонуса профиля для пользователя {user_id}: {e}")
        return 0
    finally:
        conn.close()

def mark_profile_bonus_given(user_id):
    conn = sqlite3.connect(DATABASE_FILE, check_same_thread=False)
    cursor = conn.cursor()
    try:
        cursor.execute(f"""
            UPDATE {USERS_TABLE} SET profile_completed_bonus = 1 WHERE user_id = ?
        """, (user_id,))
        conn.commit()
        logger.info(f"Бонус за заполнение профиля отмечен как выдан для пользователя {user_id}")
    except Exception as e:
        logger.error(f"Ошибка при обновлении статуса бонуса профиля для пользователя {user_id}: {e}")
    finally:
        conn.close()

def is_profile_complete(user_data):
    # Check if all required fields are filled       not '-' or empty
    required_fields = ['first_name', 'last_name', 'otchestvo', 'facultet', 'nomer_gruppy']
    for field in required_fields:
        value = user_data.get(field, '-')
        if not value or value == '-':
            return False
    return True


def get_user_profile_info(vk_api_object, user_id):
    try:
        user_info = vk_api_object.users.get(user_ids=[user_id], fields=['first_name', 'last_name'])[0]
        return {
            'first_name': user_info['first_name'],
            'last_name': user_info['last_name'],
            'id': user_info['id']
        }
    except Exception as e:
        logger.error(f"Ошибка при получении информации о пользователе ID {user_id}: {e}")
        return None

def add_user_to_database(user_id, first_name, last_name, consent_given=0):
    conn = sqlite3.connect(DATABASE_FILE, check_same_thread=False)
    cursor = conn.cursor()
    try:
        cursor.execute(f"""
            INSERT INTO {USERS_TABLE} (user_id, first_name, last_name, balance, consent_given)
            VALUES (?, ?, ?, ?, ?)
        """, (user_id, first_name, last_name, DEFAULT_BALANCE, consent_given))
        conn.commit()
        logger.info(f"Пользователь {first_name} {last_name} (ID: {user_id}) добавлен в базу данных с consent_given={consent_given}.")
    except sqlite3.IntegrityError:
        logger.info(f"Пользователь с ID {user_id} уже существует в базе данных.")
    except Exception as e:
        logger.error(f"Ошибка при добавлении пользователя в базе данных: {e}")
    finally:
        conn.close()

def update_user_profile(user_id, first_name, last_name, otchestvo, facultet, nomer_gruppy):
    conn = sqlite3.connect(DATABASE_FILE, check_same_thread=False)
    cursor = conn.cursor()
    first_name = str(first_name) if first_name else '-'
    last_name = str(last_name) if last_name else '-'
    otchestvo = str(otchestvo) if otchestvo else '-'
    facultet = str(facultet) if facultet else '-'
    nomer_gruppy = str(nomer_gruppy) if nomer_gruppy else '-'
    try:
        cursor.execute(f"""
            UPDATE {USERS_TABLE}
            SET first_name = ?, last_name = ?, otchestvo = ?,  facultet = ?, nomer_gruppy = ?
            WHERE user_id = ?
        """, (first_name, last_name, otchestvo, facultet, nomer_gruppy, user_id))
        conn.commit()
        logger.info(f"Профиль пользователя {user_id} обновлен: {first_name} {last_name} {otchestvo},  {facultet}, {nomer_gruppy}")

        # Check if profile is now complete and award bonus if not given yet
        updated_data = get_user_data(user_id)
        if updated_data and is_profile_complete(updated_data):
            if not has_received_profile_bonus(user_id):
                update_user_balance(user_id, 10)
                mark_profile_bonus_given(user_id)
                logger.info(f"Пользователь {user_id} получил 10 баллов за заполнение профиля")
    except Exception as e:
        logger.error(f"Ошибка при обновлении профиля пользователя {user_id}: {e}")
    finally:
        conn.close()



def get_user_consent(user_id):
    conn = sqlite3.connect(DATABASE_FILE, check_same_thread=False)
    cursor = conn.cursor()
    try:
        cursor.execute(f"""
            SELECT consent_given FROM {USERS_TABLE} WHERE user_id = ?
        """, (user_id,))
        result = cursor.fetchone()
        return result[0] if result else 0
    except Exception as e:
        logger.error(f"Ошибка при получении согласия для пользователя {user_id}: {e}")
        return 0
    finally:
        conn.close()

def get_user_balance(user_id):
    conn = sqlite3.connect(DATABASE_FILE, check_same_thread=False)
    cursor = conn.cursor()
    try:
        cursor.execute(f"""
            SELECT balance FROM {USERS_TABLE} WHERE user_id = ?
        """, (user_id,))
        result = cursor.fetchone()
        return result[0] if result else None
    except Exception as e:
        logger.error(f"Ошибка при получении баланса для пользователя {user_id}: {e}")
        return None
    finally:
        conn.close()

def get_user_data(user_id):
    conn = sqlite3.connect(DATABASE_FILE, check_same_thread=False)
    cursor = conn.cursor()
    try:
        cursor.execute(f"""
            SELECT first_name, last_name, otchestvo, facultet, nomer_gruppy, balance, profile_completed_bonus
            FROM {USERS_TABLE}
            WHERE user_id = ?
        """, (user_id,))
        result = cursor.fetchone()
        if result:
            return {
                'first_name': result[0],
                'last_name': result[1],
                'otchestvo': "-" if result[2] is None else result[2],
                'facultet': result[3],
                'nomer_gruppy': result[4],
                'balance': result[5],
                'profile_completed_bonus': result[6]
            }
        return None
    except Exception as e:
        logger.error(f"Ошибка при получении данных пользователя {user_id}: {e}")
        return None
    finally:
        conn.close()

def create_admin_keyboard():
    keyboard = VkKeyboard(one_time=False, inline=False)
    keyboard.add_button(label="Меню лавки (Админ)", color=VkKeyboardColor.PRIMARY)
    keyboard.add_line()
    keyboard.add_button(label="Выход из админ меню", color=VkKeyboardColor.NEGATIVE)
    logger.info("Админ клавиатура создана")
    return keyboard

def create_start_keyboard():
    keyboard = VkKeyboard(inline=True)
    keyboard.add_callback_button(
        label="Начать",
        color=VkKeyboardColor.POSITIVE,
        payload={"type": "start"}
    )
    return keyboard

def create_profile_keyboard(user_id):
    keyboard = VkKeyboard(one_time=False, inline=False)
    keyboard.add_button(label="Редактировать", color=VkKeyboardColor.PRIMARY)
    keyboard.add_line()
    balance = get_user_balance(user_id)
    keyboard.add_button(label=f"Баланс: {balance}", color=VkKeyboardColor.POSITIVE)
    keyboard.add_line()
    keyboard.add_button(label="Назад из профиля", color=VkKeyboardColor.NEGATIVE)
    return keyboard.get_keyboard()



def restore_backup(backup_file):
    try:
        conn = sqlite3.connect(DATABASE_FILE, check_same_thread=False)
        backup_conn = sqlite3.connect(backup_file)
        with conn:
            backup_conn.backup(conn)
        conn.close()
        backup_conn.close()
        logger.info("База данных восстановлена из резервной копии.")
        return True
    except Exception as e:
        logger.error(f"Ошибка при восстановлении резервной копии: {e}")
        return False

def download_image(url, user_id):
    try:
        response = requests.get(url)
        image_path = f'qr_code_{user_id}.png'
        with open(image_path, 'wb') as f:
            f.write(response.content)
        logger.info(f"Изображение загружено для пользователя {user_id}: {image_path}")
        return image_path
    except Exception as e:
        logger.error(f"Ошибка при загрузке изображения для пользователя {user_id}: {e}")
        return None

def is_admin(user_id):
    is_admin_result = user_id in ADMIN_IDS
    logger.info(f"Проверка прав администратора для user_id {user_id}: {'Да' if is_admin_result else 'Нет'}")
    return is_admin_result

def mark_attendance_on_lecture(vk, user_id, admin_ids):
    # Сразу генерируем QR-код вместо ожидания фото
    generate_qr(vk, user_id)


def reset_waiting_state(user_id, vk=None):
    if user_id in waiting_for_photo:
        waiting_for_photo.pop(user_id, None)
        logger.info(f"Состояние ожидания сброшено для пользователя {user_id}")
        return True
    return False

def update_user_balance(user_id, amount):
    conn = sqlite3.connect(DATABASE_FILE, check_same_thread=False)
    cursor = conn.cursor()
    try:
        cursor.execute(f"UPDATE {USERS_TABLE} SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
        conn.commit()
        logger.info(f"Баланс пользователя {user_id} успешно увеличен на {amount}")
        return True
    except Exception as e:
        logger.error(f"Ошибка при обновлении баланса пользователя {user_id}: {e}")
        return False
    finally:
        conn.close()

def send_message(vk, user_id, message):
    vk.messages.send(
        user_id=user_id,
        message=message,
        random_id=random.randint(0, 2 ** 20)
    )

def create_faculty_keyboard():
    keyboard = VkKeyboard(one_time=True)
    faculties = [
        "Институт биологии, экологии и природных ресурсов",
        "Институт инженерных технологий",
        "Институт истории и международных отношений",
        "Институт образования",
        "Институт филологии, иностранных языков и медиакоммуникаций",
        "Технологический институт пищевой промышленности",
        "Институт цифры",
        "Институт фундаментальных наук",
        "Юридический институт",
        "Социально-психологический институт",
        "Факультет физкультуры и спорта",
        "Институт экономики и управления",
        "Медицинский институт",
        "Колледж промышленных, информационных технологий и права",
    ]
    buttons_in_row = 0

    for index, faculty in enumerate(faculties, start=1):
        keyboard.add_button(label=str(index), color=VkKeyboardColor.PRIMARY,
                            payload={"type": "set_faculty", "faculty": faculty})
        buttons_in_row += 1
        if buttons_in_row == 4:
            keyboard.add_line()
            buttons_in_row = 0

    keyboard.add_line()
    keyboard.add_button(label="Назад", color=VkKeyboardColor.POSITIVE, payload={"type": "cancel_edit"})
    return keyboard



def create_edit_keyboard():
    keyboard = VkKeyboard(one_time=False)
    keyboard.add_button("Редактировать ФИО", color=VkKeyboardColor.PRIMARY)
    keyboard.add_line()
    keyboard.add_button("Редактировать место обучения", color=VkKeyboardColor.PRIMARY, payload={"type": "edit_faculty"})
    keyboard.add_line()
    keyboard.add_button("Редактировать номер группы", color=VkKeyboardColor.PRIMARY, payload={"type": "edit_group"})
    keyboard.add_line()
    keyboard.add_callback_button(
        label="Сохранить все изменения",
        color=VkKeyboardColor.POSITIVE,
        payload={"type": "save_profile"}
    )
    keyboard.add_line()
    keyboard.add_button("Назад из редактирования профиля", color=VkKeyboardColor.NEGATIVE)
    return keyboard.get_keyboard()

def create_main_keyboard(user_id):
    keyboard = VkKeyboard(one_time=False)
    keyboard.add_button(label="Отметиться на лекции", color=VkKeyboardColor.POSITIVE)
    keyboard.add_line()
    keyboard.add_button(label="Профиль", color=VkKeyboardColor.PRIMARY)
    keyboard.add_button(label="Восход.Лавка", color=VkKeyboardColor.PRIMARY)
    if is_admin(user_id):
        keyboard.add_line()
        keyboard.add_button(label="Админ меню", color=VkKeyboardColor.NEGATIVE)
    return keyboard.get_keyboard()

def create_glav_keyboard(user_id):
    keyboard = VkKeyboard(one_time=False)
    keyboard.add_button(label="Отметиться на лекции", color=VkKeyboardColor.POSITIVE)
    keyboard.add_line()
    keyboard.add_button(label="Профиль", color=VkKeyboardColor.PRIMARY)
    keyboard.add_button(label="Восход.Лавка", color=VkKeyboardColor.PRIMARY)
    if is_admin(user_id):
        keyboard.add_line()
        keyboard.add_button(label="Админ меню", color=VkKeyboardColor.NEGATIVE)
    return keyboard.get_keyboard()
# ------------------------------------------функции для лавки начало (Алфимов)---------------------------------------------------------------


# база данных с товарами
def create_database_shop():
    """Создает базу данных, если она не существует, и таблицу tovari."""
    conn = sqlite3.connect("lavka.db")
    cursor = conn.cursor()

    cursor.execute(f"""
        CREATE TABLE IF NOT EXISTS {"tovari"} (
            tovari_id INTEGER PRIMARY KEY,
            tovar_name TEXT,
            kolvoTovar INTEGER,
            cenaZaOdinTovar INTEGER
        )
    """)

    # # Заполнение базы данных товарами
    # products = [
    #     ("Блокнот «Время Знаний»", 10, 40),
    #     ("Шоппер «Время Знаний»", 10, 60),
    #     ("Футболка РОЗ «Россия - это 11 часовых поясов»", 10, 80),
    #     ("Наушники HONOR CHOICE Headphones Pro", 10, 200),
    #     ("Экскурсия в планетарий КемГУ на двоих с просмотром полнокупольного кино и выходом на смотровую площадку", 10, 60),
    #     ("Экскурсия в музей «Археология, этнография и экология Сибири» на двоих", 10, 60)
    # ]
    #
    # cursor.executemany("INSERT INTO tovari (tovar_name, kolvoTovar, cenaZaOdinTovar) VALUES (?, ?, ?)", products)


    conn.commit()
    conn.close()


# база данных с покупками
def create_database_shop_pokupki():
    """Создает базу данных и таблицу tovariKorzina."""
    conn = sqlite3.connect("lavkaPokupki.db")
    cursor = conn.cursor()

    cursor.execute(f"""
        CREATE TABLE IF NOT EXISTS tovariPokupki (
            pokupki_id INTEGER PRIMARY KEY AUTOINCREMENT,
            pokupki_name TEXT,
            polzovatelPokupki_id INTEGER,
            datePokupki TEXT
        )
    """)

    conn.commit()
    conn.close()


# функция для получения товаров для дальнейшего вывода
def get_tovari():
    """Получает список товаров из базы данных."""
    conn = sqlite3.connect("lavka.db")
    cursor = conn.cursor()

    cursor.execute("SELECT tovari_id, tovar_name, kolvoTovar, cenaZaOdinTovar FROM tovari")
    tovari = cursor.fetchall()

    conn.close()
    return tovari


# функция для покупки товаров
def buy_tovari(user_id, product_name, quantity):
    # Соединение с базой данных lavka для получения информации о товарах
    conn_lavka = sqlite3.connect('lavka.db')
    cursor_lavka = conn_lavka.cursor()

    cursor_lavka.execute("SELECT kolvoTovar, cenaZaOdinTovar FROM tovari WHERE tovar_name = ?", (product_name,))
    product = cursor_lavka.fetchone()

    if product is None:
        return "Товар не найден."

    kolvoTovar, cenaZaOdinTovar = product

    if kolvoTovar <= 0:
        return "Товар отсутствует на складе."

    # Соединение с базой данных my_database для получения информации о пользователях
    conn_users = sqlite3.connect('my_database.db')
    cursor_users = conn_users.cursor()

    cursor_users.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
    user_balance = cursor_users.fetchone()

    if user_balance is None:
        return "Пользователь не найден."

    balance = user_balance[0]
    total_cost = cenaZaOdinTovar * quantity

    if balance < total_cost:
        return "Недостаточно баллов на счёте."

    # Обновление количества товара в базе lavka
    new_kolvoTovar = kolvoTovar - quantity
    cursor_lavka.execute("UPDATE tovari SET kolvoTovar = ? WHERE tovar_name = ?", (new_kolvoTovar, product_name))

    # Обновление баланса пользователя в базе my_database
    new_balance = balance - total_cost
    cursor_users.execute("UPDATE users SET balance = ? WHERE user_id = ?", (new_balance, user_id))

    # Сохранение изменений и закрытие соединений
    conn_lavka.commit()
    conn_users.commit()

    # Добавление записи о покупке в таблицу tovariPokupki
    conn_pokupki = sqlite3.connect("lavkaPokupki.db")
    cursor_pokupki = conn_pokupki.cursor()

    date_now = datetime.now().strftime('%H:%M:%S %d-%m-%Y')  # Получаем текущую дату и время в формате ЧЧ:ММ:СС DD-MM-YYYY
    cursor_pokupki.execute("""
        INSERT INTO tovariPokupki (pokupki_name, polzovatelPokupki_id, datePokupki)
        VALUES (?, ?, ?)
    """, (product_name, user_id, date_now))

    conn_pokupki.commit()
    conn_pokupki.close()

    # Закрытие соединений с базами данных
    conn_lavka.close()
    conn_users.close()

    return "Товар успешно куплен."



# функция для получения товаров которые купил пользователь для дальнейшего вывода
def get_tovari_pokupki(user_id):
    """Возвращает товары из корзины пользователя из базы данных."""
    conn = sqlite3.connect("lavkaPokupki.db")
    cursor = conn.cursor()

    cursor.execute(f"""
                SELECT pokupki_id, pokupki_name, polzovatelPokupki_id, datePokupki 
                FROM tovariPokupki 
                WHERE polzovatelPokupki_id = ?
            """, (user_id,))

    results = cursor.fetchall()  # Получаем все записи
    conn.close()

    # Если есть результаты, форматируем их в список словарей
    if results:
        return [
            {
                "pokupki_id": row[0],
                "pokupki_name": row[1],
                "polzovatelPokupki_id": row[2],
                "datePokupki": row[3]
            }
            for row in results
        ]
    else:
        return []  # Возвращаем пустой список, если записи не найдены


# функция для получения товаров которые купил пользователь для дальнейшего вывода и работы с этими данными для админа
def get_tovari_pokupki_admin():
    """Получает список товаров из базы данных."""
    conn = sqlite3.connect("lavkaPokupki.db")
    cursor = conn.cursor()

    cursor.execute("SELECT pokupki_id, pokupki_name, polzovatelPokupki_id, datePokupki FROM tovariPokupki")
    tovari = cursor.fetchall()

    conn.close()
    return tovari


# функция для удаления информации о товарах которые купил пользователь для админа
def delete_pokupki_admin(pokupki_id):
    """Удаляет запись из таблицы tovariPokupki по pokupki_id."""
    conn = sqlite3.connect("lavkaPokupki.db")
    cursor = conn.cursor()

    # Поиск записи с указанным pokupki_id
    cursor.execute("SELECT * FROM tovariPokupki WHERE pokupki_id = ?", (pokupki_id,))
    purchase = cursor.fetchone()

    if purchase:
        # Если запись найдена, удаляем ее
        cursor.execute("DELETE FROM tovariPokupki WHERE pokupki_id = ?", (pokupki_id,))
        conn.commit()
        return f"Товар с ID: {pokupki_id} был успешно выдан."
    else:
        # Если запись не найдена, выводим сообщение
        return f"Товар с ID: {pokupki_id} не найден. Вы не выдали товар."





# Функция для создания клавиатуры лавки
def create_shop_keyboard(user_id):
    """Создает клавиатуру для лавки."""
    keyboard = VkKeyboard(one_time=False, inline=False)

    keyboard.add_button(label="Блокнот", color=VkKeyboardColor.PRIMARY)
    keyboard.add_button(label="Шоппер", color=VkKeyboardColor.PRIMARY)
    keyboard.add_line()
    keyboard.add_button(label="Футболка", color=VkKeyboardColor.PRIMARY)
    keyboard.add_button(label="Наушники", color=VkKeyboardColor.PRIMARY)
    keyboard.add_line()
    keyboard.add_button(label="Планетарий", color=VkKeyboardColor.PRIMARY)
    keyboard.add_button(label="Музей", color=VkKeyboardColor.PRIMARY)
    keyboard.add_line()
    balance = get_user_balance(user_id)
    keyboard.add_button(label=f"Баланс: {balance}", color=VkKeyboardColor.POSITIVE)
    keyboard.add_button(label="Список покупок", color=VkKeyboardColor.POSITIVE)
    keyboard.add_line()
    keyboard.add_button(label="Выход из лавки", color=VkKeyboardColor.NEGATIVE)
    return keyboard


# Функция для создания клавиатуры покупки шоппера в лавке
def create_shop_buy_shopper_keyboard():
    """Создает клавиатуру для покупки товара в лавке."""
    keyboard = VkKeyboard(one_time=False, inline=False)
    keyboard.add_button(label="Купить шоппер", color=VkKeyboardColor.POSITIVE)
    keyboard.add_line()
    keyboard.add_button(label="Назад", color=VkKeyboardColor.SECONDARY)
    return keyboard

# Функция для создания клавиатуры покупки футболки в лавке
def create_shop_buy_tshirt_keyboard():
    """Создает клавиатуру для покупки товара в лавке."""
    keyboard = VkKeyboard(one_time=False, inline=False)
    keyboard.add_button(label="Купить футболку", color=VkKeyboardColor.POSITIVE)
    keyboard.add_line()
    keyboard.add_button(label="Назад", color=VkKeyboardColor.SECONDARY)
    return keyboard

# Функция для создания клавиатуры покупки блокнота в лавке
def create_shop_buy_blocnot_keyboard():
    """Создает клавиатуру для покупки товара в лавке."""
    keyboard = VkKeyboard(one_time=False, inline=False)
    keyboard.add_button(label="Купить блокнот", color=VkKeyboardColor.POSITIVE)
    keyboard.add_line()
    keyboard.add_button(label="Назад", color=VkKeyboardColor.SECONDARY)
    return keyboard

# Функция для создания клавиатуры покупки наушников в лавке
def create_shop_buy_naushniki_keyboard():
    """Создает клавиатуру для покупки товара в лавке."""
    keyboard = VkKeyboard(one_time=False, inline=False)
    keyboard.add_button(label="Купить наушники", color=VkKeyboardColor.POSITIVE)
    keyboard.add_line()
    keyboard.add_button(label="Назад", color=VkKeyboardColor.SECONDARY)
    return keyboard

# Функция для создания клавиатуры покупки билета для входа в планетарий в лавке
def create_shop_buy_planetariy_keyboard():
    """Создает клавиатуру для покупки товара в лавке."""
    keyboard = VkKeyboard(one_time=False, inline=False)
    keyboard.add_button(label="Купить экскурсию в планетарий", color=VkKeyboardColor.POSITIVE)
    keyboard.add_line()
    keyboard.add_button(label="Назад", color=VkKeyboardColor.SECONDARY)
    return keyboard

# Функция для создания клавиатуры покупки билета для входа в музей в лавке
def create_shop_buy_muzey_keyboard():
    """Создает клавиатуру для покупки товара в лавке."""
    keyboard = VkKeyboard(one_time=False, inline=False)
    keyboard.add_button(label="Купить экскурсию в музей", color=VkKeyboardColor.POSITIVE)
    keyboard.add_line()
    keyboard.add_button(label="Назад", color=VkKeyboardColor.SECONDARY)
    return keyboard

# Функция для создания клавиатуры лавки админа
def create_shop_admin_keyboard():
    """Создает клавиатуру для лавки."""
    keyboard = VkKeyboard(one_time=False, inline=False)
    keyboard.add_button(label="Выход из меню лавки (Админ)", color=VkKeyboardColor.SECONDARY)
    return keyboard

def can_send_messages_to_user(vk, user_id):
    try:
        # Простой способ проверить — попробовать получить короткое имя пользователя
        user_info = vk.users.get(user_ids=user_id, fields="can_write_private_message")
        return user_info[0].get("can_write_private_message", False)
    except Exception as e:
        logger.error(f"Ошибка при проверке возможности отправки сообщения пользователю {user_id}: {e}")
        return False





def configure_session_with_retries():
    session = requests.Session()
    retries = Retry(
        total=5,
        backoff_factor=0.5,
        status_forcelist=[500, 502, 503, 504],
        allowed_methods=["HEAD", "GET", "OPTIONS", "POST"]
    )
    session.mount('https://',  HTTPAdapter(max_retries=retries))
    return session

# ------------------------------------------функции для лавки конец (Алфимов)---------------------------------------------------------------


def main():
    create_database_shop()
    create_database_shop_pokupki()

    # Глобальная переменная(Отслеживает, находится ли админ в меню лавки)
    admin_shop_states = {}

    if not check_network_connectivity():
        logger.error("Нет подключения к api.vk.com. Завершение работы.")
        sys.exit(1)

    session = requests.Session()
    retries = Retry(total=3, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
    session.mount('https://', HTTPAdapter(max_retries=retries))

    try:
        vk_session = vk_api.VkApi(token=TOKEN, session=session)
        vk = vk_session.get_api()
        logger.info("Сессия VK API инициализирована.")
    except vk_api.exceptions.ApiError as e:
        logger.error(f"Не удалось инициализировать сессию VK API: {e}")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Неожиданная ошибка при инициализации сессии VK API: {e}")
        sys.exit(1)

    try:
        longpoll = VkBotLongPoll(vk_session, GROUP_ID)
        logger.info("LongPoll успешно инициализирован.")
    except vk_api.exceptions.ApiError as e:
        logger.error(f"Не удалось инициализировать LongPoll: {e}")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Неожиданная ошибка при инициализации LongPoll: {e}")
        sys.exit(1)


    # ЦИКЛ ДЛЯ ПРЕДОТВРАЩЕНИЯ ТАЙМАУТОВ (Алфимов 11.06.2025)
    while True:
        try:

            processed_messages = set()
            logger.info("Бот запущен и ожидает сообщения...")

            for event in longpoll.listen():
                logger.debug(f"Получено событие: {event.type}")

                if event.type == VkBotEventType.MESSAGE_NEW:
                    message = event.object.message
                    user_id = message['from_id']
                    peer_id = message['peer_id']
                    text = message.get('text', '').strip()
                    message_text = event.obj.message['text'].lower()
                    message_id = message.get('id')
                    if message_id in processed_messages:
                        continue
                    processed_messages.add(message_id)
                    if peer_id < 2000000000:
                        text = message.get('text', '').strip().lower()
                        if text == "/qr":
                            generate_qr(vk,user_id)
                        elif text.startswith("/token"):
                            handle_token_message(user_id,text)
                    match = re.search(r'token=([a-f0-9]{64})', text)
                    if match:
                        token = match.group(1)
                        try:
                            user_id_from_token = verify_token(token)
                            if not user_id_from_token:
                                vk.messages.send(
                                    user_id=user_id,
                                    message="❌ Токен недействителен или истёк.",
                                    random_id=get_random_id()
                                )
                                continue
                            db=get_db()
                            cursor=db.cursor()
                            cursor.execute('''
                              INSERT OR IGNORE INTO users (user_id, balance) VALUES (?, 0)
                          ''', (user_id_from_token,))
                            cursor.execute('''
                              UPDATE users SET balance = balance + ? WHERE user_id = ?
                          ''', (10, user_id_from_token))
                            db.commit()
                            vk.messages.send(
                                user_id=user_id,
                                message="✅ Вам было зачислено 10 баллов за посещение лекции.",
                                random_id=get_random_id()
                            )
                        except Exception as e:
                            logger.error(f"Ошибка при обработке токена: {e}")
                            vk.messages.send(
                                user_id=user_id,
                                message="❌ Произошла ошибка при обработке токена.",
                                random_id=get_random_id()
                            )
                    if message_text == "редактировать":
                        vk.messages.send(
                            user_id=user_id,
                            message="Выберите, что хотите редактировать:",
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=create_edit_keyboard()
                        )
                        continue

                    if user_id in waiting_for_photo and waiting_for_photo[user_id].get('edit_fio', False):
                        try:
                            text = event.obj.message['text'].strip()
                            if len(text) > 200:
                                vk.messages.send(
                                    user_id=user_id,
                                    message="Длина ФИО не должна превышать 200 символов.",
                                    random_id=random.randint(0, 2 ** 20),
                                    keyboard=create_edit_keyboard()
                                )
                                continue

                            parts = text.split()
                            if len(parts) not in [2, 3]:
                                vk.messages.send(
                                    user_id=user_id,
                                    message="Пожалуйста, отправьте данные в формате: ФИО",
                                    random_id=random.randint(0, 2 ** 20),
                                    keyboard=create_edit_keyboard()
                                )
                                continue

                            last_name = parts[0]
                            first_name = parts[1]
                            otchestvo = parts[2] if len(parts) == 3 else ""

                            if user_id not in user_states:
                                user_states[user_id] = {}
                            if 'temp_data' not in user_states[user_id]:
                                user_states[user_id]['temp_data'] = {}

                            user_states[user_id]['temp_data']['last_name'] = last_name
                            user_states[user_id]['temp_data']['first_name'] = first_name
                            user_states[user_id]['temp_data']['otchestvo'] = otchestvo

                            waiting_for_photo[user_id]['edit_fio'] = False

                            updated_fio_message = f"ФИО обновлено:\n{last_name} {first_name}"
                            if otchestvo:
                                updated_fio_message += f" {otchestvo}"
                            updated_fio_message += "\n\nДля сохранения изменений нажмите кнопку «Сохранить все изменения»"

                            vk.messages.send(
                                user_id=user_id,
                                message=updated_fio_message,
                                random_id=random.randint(0, 2 ** 20),
                                keyboard=create_edit_keyboard()
                            )

                            print(user_states)
                            continue
                        except Exception as e:
                            logger.error(f"Ошибка при обработке ФИО пользователя {user_id}: {e}")
                            vk.messages.send(
                                user_id=user_id,
                                message=f"Ошибка при обработке ФИО: {str(e)}. Попробуйте снова.",
                                random_id=random.randint(0, 2 ** 20),
                                keyboard=create_edit_keyboard()
                            )
                            continue

                    if user_id in waiting_for_photo and waiting_for_photo[user_id].get('edit_study_place', False):
                        try:
                            if message_text == "назад":
                                reset_waiting_state(user_id)
                                keyboard = create_main_keyboard(user_id)
                                vk.messages.send(
                                    user_id=user_id,
                                    message="Выберите действие:",
                                    random_id=random.randint(0, 2 ** 20),
                                    keyboard=keyboard.get_keyboard(),
                                )
                                continue

                            study_place = message_text.strip() or '-'
                            if user_id not in user_states:
                                user_states[user_id] = {}
                            if 'temp_data' not in user_states[user_id]:
                                user_states[user_id]['temp_data'] = {}

                            user_states[user_id]['temp_data']['study_place'] = study_place
                            waiting_for_photo[user_id]['edit_study_place'] = False
                            vk.messages.send(
                                user_id=user_id,
                                message=f"Место обучения обновлено: {study_place}\n\nДля сохранения всех изменений нажмите «Сохранить все изменения».",
                                random_id=random.randint(0, 2 ** 20),
                                keyboard=create_edit_keyboard()
                            )

                            print(user_states)
                            continue
                        except Exception as e:
                            logger.error(f"Ошибка при обновлении профиля пользователя {user_id}: {e}")
                            vk.messages.send(
                                user_id=user_id,
                                message=f"Ошибка при обновлении профиля: {str(e)}. Попробуйте снова.",
                                random_id=random.randint(0, 2 ** 20),
                                keyboard=create_edit_keyboard()
                            )
                            continue

                    if user_id in waiting_for_photo and waiting_for_photo[user_id].get('edit_faculty', False):
                        try:
                            # Проверяем, нажал ли пользователь "Назад"
                            if message_text == "назад":
                                reset_waiting_state(user_id)
                                keyboard = create_main_keyboard(user_id)
                                vk.messages.send(
                                    user_id=user_id,
                                    message="Выберите действие:",
                                    random_id=random.randint(0, 2 ** 20),
                                    keyboard=keyboard.get_keyboard(),
                                )
                                continue

                            # Если не "Назад", пробуем преобразовать введенный текст в число
                            faculty_index = int(event.obj.message['text'].strip())
                            faculties = [
                                "Институт биологии, экологии и природных ресурсов",
                                "Институт инженерных технологий",
                                "Институт истории и международных отношений",
                                "Институт образования",
                                "Институт филологии, иностранных языков и медиакоммуникаций",
                                "Технологический институт пищевой промышленности",
                                "Институт цифры",
                                "Институт фундаментальных наук",
                                "Юридический институт",
                                "Социально-психологический институт",
                                "Факультет физкультуры и спорта",
                                "Институт экономики и управления",
                                "Медицинский институт",
                                "Колледж промышленных, информационных технологий и права",
                                "Институт НБИКС-технологий"
                            ]

                            if 1 <= faculty_index <= len(faculties):
                                faculty = faculties[faculty_index - 1]
                                if user_id not in user_states:
                                    user_states[user_id] = {}
                                if 'temp_data' not in user_states[user_id]:
                                    user_states[user_id]['temp_data'] = {}
                                user_states[user_id]['temp_data']['faculty'] = faculty
                                waiting_for_photo[user_id]['edit_faculty'] = False

                                vk.messages.send(
                                    user_id=user_id,
                                    message=f"Место обучения выбрано:\n{faculty}.\n\nДля сохранения изменений нажмите кнопку «Сохранить все изменения»",
                                    random_id=random.randint(0, 2 ** 20),
                                    keyboard=create_edit_keyboard()
                                )

                                print(user_states)
                                continue
                            else:
                                # Если номер факультета вне допустимого диапазона
                                vk.messages.send(
                                    user_id=user_id,
                                    message=f"Пожалуйста, выберите номер факультета от 1 до {len(faculties)}.",
                                    random_id=random.randint(0, 2 ** 20)
                                )
                        except ValueError:
                            # Если введено не число и не "назад"
                            vk.messages.send(
                                user_id=user_id,
                                message="Пожалуйста, введите номер факультета.",
                                random_id=random.randint(0, 2 ** 20)
                            )
                        except Exception as e:
                            logger.error(f"Ошибка при обработке факультета пользователя {user_id}: {e}")
                            vk.messages.send(
                                user_id=user_id,
                                message=f"Ошибка при обработке факультета: {str(e)}. Попробуйте снова.",
                                random_id=random.randint(0, 2 ** 20),
                                keyboard=create_edit_keyboard()
                            )
                            continue

                    if user_id in waiting_for_photo and waiting_for_photo[user_id].get('edit_group', False):
                        try:
                            group = event.obj.message['text'].strip()
                            if user_id not in user_states:
                                user_states[user_id] = {}
                            if 'temp_data' not in user_states[user_id]:
                                user_states[user_id]['temp_data'] = {}
                            user_states[user_id]['temp_data']['group'] = group
                            waiting_for_photo[user_id]['edit_group'] = False

                            vk.messages.send(
                                user_id=user_id,
                                message=f"Номер группы обновлен: {group}.\n\nДля сохранения изменений нажмите кнопку «Сохранить все изменения»",
                                random_id=random.randint(0, 2 ** 20),
                                keyboard=create_edit_keyboard()
                            )
                            print(user_states)
                            continue
                        except Exception as e:
                            logger.error(f"Ошибка при обработке номера группы пользователя {user_id}: {e}")
                            vk.messages.send(
                                user_id=user_id,
                                message=f"Ошибка при обработке номера группы: {str(e)}. Попробуйте снова.",
                                random_id=random.randint(0, 2 ** 20),
                                keyboard=create_edit_keyboard()
                            )
                            continue

                    attachments = event.obj.message.get('attachments', [])
                    if not attachments or attachments[0].get('type') != 'photo':
                        reset_waiting_state(user_id, vk)

                    keyboard = create_main_keyboard(user_id)
                    if message_text in ["начать", "start"]:
                        user_info = get_user_profile_info(vk, user_id)
                        if user_info:
                            first_name = user_info['first_name']
                            last_name = user_info['last_name']
                            add_user_to_database(user_id, first_name, last_name)
                            now = datetime.now()
                            current_hour = now.hour
                            if 6 <= current_hour < 12:
                                greeting = "Доброе утро"
                            elif 12 <= current_hour < 18:
                                greeting = "Добрый день"
                            elif 18 <= current_hour < 23:
                                greeting = "Добрый вечер"
                            else:
                                greeting = "Доброй ночи"
                            response = f"{greeting}, {first_name}!\nВыберите действие:"
                        else:
                            response = "Привет! Не удалось получить информацию о вашем профиле."
                        vk.messages.send(
                            user_id=user_id,
                            message=response,
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=keyboard,
                        )

                    elif message_text == "отметиться на лекции":
                        mark_attendance_on_lecture(vk, user_id, ADMIN_IDS)

                    # ------------------------------------------обработчик кнопок для лавки начало (Алфимов)------------------------------------------------------
                    elif message_text == "восход.лавка":

                        response_message = "Добро пожаловать в «Восход.Лавку»! Тут вы можете обменять заработанные баллы."

                        dannieUsers = get_user_balance(user_id)
                        if dannieUsers:
                            response_message += f"\n\nВаши баллы: {dannieUsers}\n\n"
                        else:
                            response_message += "\n\nВаши баллы: 0\n\n"

                        tovari = get_tovari()
                        if tovari:
                            response_message += "Список товаров:\n\n"
                            for tovar in tovari:
                                response_message += f"{tovar[1]}\nКоличество: {tovar[2]}\nСтоимость: {tovar[3]} баллов\n\n"
                        else:
                            response_message += "Товары не найдены.\n\n"

                        shop_keyboard = create_shop_keyboard(user_id)
                        vk.messages.send(
                            user_id=user_id,
                            message=response_message,
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )


                    elif message_text == "блокнот":
                        shop_keyboard = create_shop_buy_blocnot_keyboard()
                        vk.messages.send(
                            user_id=user_id,
                            message="Блокнот «Время Знаний»\nСтоимость: 40 баллов",
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )
                    elif message_text == "купить блокнот":
                        product_name = "Блокнот «Время Знаний»"  # Получите название товара по вашему логике
                        quantity = 1  # Укажите количество товаров для покупки
                        response_message = buy_tovari(user_id, product_name, quantity)

                        dannieUsers = get_user_balance(user_id)
                        if dannieUsers:
                            response_message += f"\n\nВаши баллы: {dannieUsers}\n\n"
                        else:
                            response_message += "\n\nВаши баллы: 0\n\n"

                        tovari = get_tovari()
                        if tovari:
                            response_message += "Список товаров:\n\n"
                            for tovar in tovari:
                                response_message += f"{tovar[1]}\nКоличество: {tovar[2]}\nСтоимость: {tovar[3]} баллов\n\n"
                        else:
                            response_message += "Товары не найдены.\n\n"

                        shop_keyboard = create_shop_keyboard(user_id)
                        vk.messages.send(
                            user_id=user_id,
                            message=response_message,
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )


                    elif message_text == "шоппер":
                        shop_keyboard = create_shop_buy_shopper_keyboard()
                        vk.messages.send(
                            user_id=user_id,
                            message="Шоппер «Время Знаний»\nСтоимость: 60 баллов",
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )
                    elif message_text == "купить шоппер":
                        product_name = "Шоппер «Время Знаний»"  # Получите название товара по вашему логике
                        quantity = 1  # Укажите количество товаров для покупки
                        response_message = buy_tovari(user_id, product_name, quantity)

                        dannieUsers = get_user_balance(user_id)
                        if dannieUsers:
                            response_message += f"\n\nВаши баллы: {dannieUsers}\n\n"
                        else:
                            response_message += "\n\nВаши баллы: 0\n\n"

                        tovari = get_tovari()
                        if tovari:
                            response_message += "Список товаров:\n\n"
                            for tovar in tovari:
                                response_message += f"{tovar[1]}\nКоличество: {tovar[2]}\nСтоимость: {tovar[3]} баллов\n\n"
                        else:
                            response_message += "Товары не найдены.\n\n"

                        shop_keyboard = create_shop_keyboard(user_id)
                        vk.messages.send(
                            user_id=user_id,
                            message=response_message,
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )


                    elif message_text == "футболка":
                        shop_keyboard = create_shop_buy_tshirt_keyboard()
                        vk.messages.send(
                            user_id=user_id,
                            message="Футболка РОЗ «Россия - это 11 часовых поясов»\nСтоимость: 80 баллов",
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )
                    elif message_text == "купить футболку":
                        product_name = "Футболка РОЗ «Россия - это 11 часовых поясов»"  # Получите название товара по вашему логике
                        quantity = 1  # Укажите количество товаров для покупки
                        response_message = buy_tovari(user_id, product_name, quantity)

                        dannieUsers = get_user_balance(user_id)
                        if dannieUsers:
                            response_message += f"\n\nВаши баллы: {dannieUsers}\n\n"
                        else:
                            response_message += "\n\nВаши баллы: 0\n\n"

                        tovari = get_tovari()
                        if tovari:
                            response_message += "Список товаров:\n\n"
                            for tovar in tovari:
                                response_message += f"{tovar[1]}\nКоличество: {tovar[2]}\nСтоимость: {tovar[3]} баллов\n\n"
                        else:
                            response_message += "Товары не найдены.\n\n"

                        shop_keyboard = create_shop_keyboard(user_id)
                        vk.messages.send(
                            user_id=user_id,
                            message=response_message,
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )


                    elif message_text == "наушники":
                        shop_keyboard = create_shop_buy_naushniki_keyboard()
                        vk.messages.send(
                            user_id=user_id,
                            message="Наушники HONOR CHOICE Headphones Pro\nСтоимость: 200 баллов",
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )
                    elif message_text == "купить наушники":
                        product_name = "Наушники HONOR CHOICE Headphones Pro"  # Получите название товара по вашему логике
                        quantity = 1  # Укажите количество товаров для покупки
                        response_message = buy_tovari(user_id, product_name, quantity)

                        dannieUsers = get_user_balance(user_id)
                        if dannieUsers:
                            response_message += f"\n\nВаши баллы: {dannieUsers}\n\n"
                        else:
                            response_message += "\n\nВаши баллы: 0\n\n"

                        tovari = get_tovari()
                        if tovari:
                            response_message += "Список товаров:\n\n"
                            for tovar in tovari:
                                response_message += f"{tovar[1]}\nКоличество: {tovar[2]}\nСтоимость: {tovar[3]} баллов\n\n"
                        else:
                            response_message += "Товары не найдены.\n\n"

                        shop_keyboard = create_shop_keyboard(user_id)
                        vk.messages.send(
                            user_id=user_id,
                            message=response_message,
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )


                    elif message_text == "планетарий":
                        shop_keyboard = create_shop_buy_planetariy_keyboard()
                        vk.messages.send(
                            user_id=user_id,
                            message="Экскурсия в планетарий КемГУ на двоих с просмотром полнокупольного кино и выходом на смотровую площадку\nСтоимость: 60 баллов",
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )
                    elif message_text == "купить экскурсию в планетарий":
                        product_name = "Экскурсия в планетарий КемГУ на двоих с просмотром полнокупольного кино и выходом на смотровую площадку"  # Получите название товара по вашему логике
                        quantity = 1  # Укажите количество товаров для покупки
                        response_message = buy_tovari(user_id, product_name, quantity)

                        dannieUsers = get_user_balance(user_id)
                        if dannieUsers:
                            response_message += f"\n\nВаши баллы: {dannieUsers}\n\n"
                        else:
                            response_message += "\n\nВаши баллы: 0\n\n"

                        tovari = get_tovari()
                        if tovari:
                            response_message += "Список товаров:\n\n"
                            for tovar in tovari:
                                response_message += f"{tovar[1]}\nКоличество: {tovar[2]}\nСтоимость: {tovar[3]} баллов\n\n"
                        else:
                            response_message += "Товары не найдены.\n\n"

                        shop_keyboard = create_shop_keyboard(user_id)
                        vk.messages.send(
                            user_id=user_id,
                            message=response_message,
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )


                    elif message_text == "музей":
                        shop_keyboard = create_shop_buy_muzey_keyboard()
                        vk.messages.send(
                            user_id=user_id,
                            message="Экскурсия в музей «Археология, этнография и экология Сибири» на двоих\nСтоимость: 60 баллов",
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )
                    elif message_text == "купить экскурсию в музей":
                        product_name = "Экскурсия в музей «Археология, этнография и экология Сибири» на двоих"  # Получите название товара по вашему логике
                        quantity = 1  # Укажите количество товаров для покупки
                        response_message = buy_tovari(user_id, product_name, quantity)

                        dannieUsers = get_user_balance(user_id)
                        if dannieUsers:
                            response_message += f"\n\nВаши баллы: {dannieUsers}\n\n"
                        else:
                            response_message += "\n\nВаши баллы: 0\n\n"

                        tovari = get_tovari()
                        if tovari:
                            response_message += "Список товаров:\n\n"
                            for tovar in tovari:
                                response_message += f"{tovar[1]}\nКоличество: {tovar[2]}\nСтоимость: {tovar[3]} баллов\n\n"
                        else:
                            response_message += "Товары не найдены.\n\n"

                        shop_keyboard = create_shop_keyboard(user_id)
                        vk.messages.send(
                            user_id=user_id,
                            message=response_message,
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )


                    elif message_text == "назад":

                        dannieUsers = get_user_balance(user_id)
                        if dannieUsers:
                            response_message = f"Ваши баллы: {dannieUsers}\n\n"
                        else:
                            response_message = "Ваши баллы: 0\n\n"

                        tovari = get_tovari()
                        if tovari:
                            response_message += "Список товаров:\n\n"
                            for tovar in tovari:
                                response_message += f"{tovar[1]}\nКоличество: {tovar[2]}\nСтоимость: {tovar[3]} баллов\n\n"
                        else:
                            response_message += "Товары не найдены.\n\n"

                        shop_keyboard = create_shop_keyboard(user_id)
                        vk.messages.send(
                            user_id=user_id,
                            message=response_message,
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=shop_keyboard.get_keyboard(),
                        )


                    elif message_text == "список покупок":

                        tovari = get_tovari_pokupki(user_id)
                        if tovari:
                            response_message = "Список ваших покупок:\n\n"
                            for tovar in tovari:
                                response_message += f"Ваш ID: {tovar['polzovatelPokupki_id']}\n{tovar['pokupki_name']}\nДата покупки: {tovar['datePokupki']}\n\n"
                        else:
                            response_message = "У вас нет покупок"

                        send_message(vk, user_id, response_message)




                    elif message_text == "выход из лавки":
                        main_keyboard = create_main_keyboard(user_id)  # Создайте объект клавиатуры
                        response = "Вы вышли из лавки."
                        vk.messages.send(
                            user_id=user_id,
                            message=response,
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=main_keyboard  # Возвращаем основную клавиатуру
                        )
                    # ------------------------------------------обработчик кнопок для лавки конец (Алфимов)------------------------------------------------------------------
                    elif message_text == "профиль":
                        user_data = get_user_data(user_id)
                        if user_data:
                            response = (f"Ваш профиль:\n"
                                        f"{user_data.get('last_name', 'Не указано')} {user_data.get('first_name', 'Не указано')} {user_data.get('otchestvo', '')}\n(ID: {user_id})\n"
                                        f"Место обучения: {user_data.get('facultet', 'Не указано')}\n"
                                        f"Группа: {user_data.get('nomer_gruppy', 'Не указано')}\n"
                                        f"Баланс: {user_data.get('balance', 0)} баллов")
                        else:
                            response = "Пользователь не найден в базе данных."
                        vk.messages.send(
                            user_id=user_id,
                            message=response,
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=create_profile_keyboard(user_id),
                        )

                    elif message_text == "редактировать фио":

                        waiting_for_photo[user_id] = {'edit_fio': True, 'edit_study_place': False, 'temp_fio': None}
                        vk.messages.send(
                            user_id=user_id,
                            message="Давайте знакомиться! Напишите ваше ФИО.",
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=create_edit_keyboard()
                        )
                        continue



                    elif message_text == "редактировать место обучения":

                        waiting_for_photo[user_id] = {'edit_faculty': True}
                        vk.messages.send(
                            user_id=user_id,
                            message=(
                                "Обращаем ваше внимание! Бот доступен только для студентов Кемеровского государственного университета.\n"
                                "Выберите ваше место обучения из списка:\n\n"
                                "1. Институт биологии, экологии и природных ресурсов\n"
                                "2. Институт инженерных технологий\n"
                                "3. Институт истории и международных отношений\n"
                                "4. Институт образования\n"
                                "5. Институт филологии, иностранных языков и медиакоммуникаций\n"
                                "6. Технологический институт пищевой промышленности\n"
                                "7. Институт цифры\n"
                                "8. Институт фундаментальных наук\n"
                                "9. Юридический институт\n"
                                "10. Социально-психологический институт\n"
                                "11. Факультет физкультуры и спорта\n"
                                "12. Институт экономики и управления\n"
                                "13. Медицинский институт\n"
                                "14. Колледж промышленных, информационных технологий и права"
                            ),
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=create_faculty_keyboard().get_keyboard()
                        )
                        continue

                    elif message_text == "редактировать номер группы":

                        waiting_for_photo[user_id] = {'edit_group': True}
                        vk.messages.send(
                            user_id=user_id,
                            message="Введите номер учебной группы:",
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=create_edit_keyboard()
                        )
                        continue



                    elif message_text == "назад из редактирования профиля":
                        reset_waiting_state(user_id)
                        keyboard = create_main_keyboard(user_id)
                        vk.messages.send(
                            user_id=user_id,
                            message="Выберите действие:",
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=keyboard,
                        )

                    elif message_text == "назад из профиля":
                        reset_waiting_state(user_id)
                        keyboard = create_main_keyboard(user_id)
                        vk.messages.send(
                            user_id=user_id,
                            message="Выберите действие:",
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=keyboard,
                        )

                    elif message_text == "админ меню":

                        if is_admin(user_id):
                            admin_keyboard = create_admin_keyboard()
                            try:
                                vk.messages.send(
                                    user_id=user_id,
                                    message="Добро пожаловать в админ меню! Выберите действие:",
                                    random_id=random.randint(0, 2 ** 20),
                                    keyboard=admin_keyboard.get_keyboard(),
                                )
                                logger.info(f"Админ меню успешно отправлено пользователю {user_id}")
                            except vk_api.exceptions.ApiError as e:
                                logger.error(
                                    f"Ошибка VK API при отправке админ меню для user_id {user_id}: {e} (код: {e.code})")
                                vk.messages.send(
                                    user_id=user_id,
                                    message=f"Ошибка при открытии админ меню: {e} (код: {e.code}). Попробуйте снова.",
                                    random_id=random.randint(0, 2 ** 20),
                                )
                            except Exception as e:
                                logger.error(f"Неожиданная ошибка при отправке админ меню для user_id {user_id}: {e}")
                                vk.messages.send(
                                    user_id=user_id,
                                    message=f"Неожиданная ошибка при открытии админ меню: {e}. Попробуйте снова.",
                                    random_id=random.randint(0, 2 ** 20),
                                )
                        else:
                            vk.messages.send(
                                user_id=user_id,
                                message="У вас нет прав для доступа к админ меню.",
                                random_id=random.randint(0, 2 ** 20),
                            )
                            logger.info(f"Доступ к админ меню для user_id {user_id} отклонен")


                    # ---------------------------------обработчик кнопок для лавки АДМИН начало (Алфимов)-----------------------------------------------
                    elif message_text == "меню лавки (админ)":

                        if is_admin(user_id):
                            admin_shop_states[user_id] = True  # Пользователь вошел в админское меню лавки

                            response_message = "Вы перешли в меню лавки (админ).\n\n"

                            response_message_pokupki = "Введите ID покупки чтобы выдать товар(пример: 7)."
                            send_message(vk, user_id, response_message_pokupki)

                            tovari = get_tovari_pokupki_admin()
                            if tovari:
                                response_message += "Список покупок:\n\n"
                                for tovar in tovari:
                                    response_message += f"ID покупки: {tovar[0]}\nНазвание: {tovar[1]}\nID пользователя: {tovar[2]}\nДата покупки: {tovar[3]}\n\n"
                            else:
                                response_message += "Товары не найдены.\n\n"

                            shop_admin_keyboard = create_shop_admin_keyboard()
                            vk.messages.send(
                                user_id=user_id,
                                message=response_message,
                                random_id=random.randint(0, 2 ** 20),
                                keyboard=shop_admin_keyboard.get_keyboard()
                            )

                        else:
                            vk.messages.send(
                                user_id=user_id,
                                message="У вас нет прав для доступа к этому меню.",
                                random_id=random.randint(0, 2 ** 20),
                            )

                    elif message_text.isdigit():
                        if is_admin(user_id) and admin_shop_states.get(user_id, False):
                            # Только если пользователь в админском меню лавки
                            try:
                                # Добавляем товар в корзину
                                response_message = delete_pokupki_admin(message_text)
                                send_message(vk, user_id, response_message)

                                response_message_pokupki = "Введите ID покупки чтобы выдать товар(пример: 7)."
                                send_message(vk, user_id, response_message_pokupki)

                                tovari = get_tovari_pokupki_admin()
                                if tovari:
                                    response_message = "Список покупок:\n\n"
                                    for tovar in tovari:
                                        response_message += f"ID покупки: {tovar[0]}\nНазвание: {tovar[1]}\nID пользователя: {tovar[2]}\nДата покупки: {tovar[3]}\n\n"
                                else:
                                    response_message = "Товары не найдены.\n\n"
                                send_message(vk, user_id, response_message)

                            except ValueError:
                                send_message(vk, user_id, "Ошибка: Пожалуйста, введите корректные значения.")
                        else:
                            send_message(vk, user_id,
                                         "Не понимаю вашей команды.  Напишите 'начать' чтобы увидеть доступные команды.")


                    elif message_text == "выход из меню лавки (админ)":
                        if is_admin(user_id):
                            admin_shop_states.pop(user_id, None)  # Пользователь вышел из админского меню лавки
                            response = "Вы вышли из меню лавки (админ)."
                            admin_keyboard = create_admin_keyboard()
                            vk.messages.send(
                                user_id=user_id,
                                message=response,
                                random_id=random.randint(0, 2 ** 20),
                                keyboard=admin_keyboard.get_keyboard(),  # Возвращаем основную клавиатуру
                            )
                    # ---------------------------------обработчик кнопок для лавки АДМИН конец (Алфимов)-----------------------------------------------

                    elif message_text == "выход из админ меню":
                        main_keyboard = create_main_keyboard(user_id)  # Создайте объект клавиатуры

                        vk.messages.send(
                            user_id=user_id,
                            message="Вы вышли из админ меню.",
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=main_keyboard,
                        )

                    elif message_text == "test_admin":

                        if is_admin(user_id):
                            try:
                                vk.messages.send(
                                    user_id=ADMIN_IDS[0],
                                    message="Тестовое сообщение для администратора.",
                                    random_id=random.randint(0, 2 ** 20),
                                )
                                logger.info(f"Тестовое сообщение отправлено администратору {ADMIN_IDS[0]}")
                                vk.messages.send(
                                    user_id=user_id,
                                    message="Тестовое сообщение успешно отправлено администратору.",
                                    random_id=random.randint(0, 2 ** 20),
                                )
                            except vk_api.exceptions.ApiError as e:
                                logger.error(
                                    f"Ошибка при отправке тестового сообщения администратору {ADMIN_IDS[0]}: {e} (код: {e.code})")
                                vk.messages.send(
                                    user_id=user_id,
                                    message=f"Ошибка при отправке тестового сообщения: {e} (код: {e.code})",
                                    random_id=random.randint(0, 2 ** 20),
                                )
                        else:
                            vk.messages.send(
                                user_id=user_id,
                                message="У вас нет прав для выполнения этой команды.",
                                random_id=random.randint(0, 2 ** 20),
                            )


                    elif message_text == "show_time":

                        now = datetime.now(PDT)
                        time_str = now.strftime("%I:%M %p PDT, %A, %B %d, %Y")
                        response = f"Сегодняшняя дата и время: {time_str}"
                        vk.messages.send(
                            user_id=user_id,
                            message=response,
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=keyboard.get_keyboard(),
                        )
                # Обработка события нажатия кнопки
                if event.type == VkBotEventType.MESSAGE_EVENT:
                    payload = event.obj.payload
                    user_id = event.obj.user_id
                    logger.info(f"Получено событие MESSAGE_EVENT с payload: {payload}")


                    if payload.get("type") in ["approve", "reject"] and is_admin(user_id):
                        photo_id = int(payload.get("photo_id"))
                        target_user_id = int(payload.get("user_id"))
                        action = payload.get("type")
                        user_info = get_user_profile_info(vk, target_user_id) or {'first_name': 'Пользователь',
                                                                                  'last_name': '', 'id': target_user_id}
                        name = f"{user_info['first_name']} {user_info['last_name']}".strip()
                        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        event_key = f"{payload.get('type')}_{photo_id}_{target_user_id}"
                        if event_key in processed_events:
                            logger.warning(f"Событие уже обработано: {event_key}")
                            continue
                        processed_events.add(event_key)

                    if payload.get("type") == "save_profile":
                        try:
                            # Проверяем, есть ли временные данные для сохранения
                            temp_data = user_states.get(user_id, {}).get("temp_data", {})

                            # Извлекаем данные, если они есть, или используем значения по умолчанию
                            first_name = temp_data.get("first_name", None)
                            last_name = temp_data.get("last_name", None)
                            otchestvo = temp_data.get("otchestvo", None)
                            faculty = temp_data.get("faculty", None)
                            group = temp_data.get("group", None)

                            # Получаем текущие данные пользователя из базы
                            current_data = get_user_data(user_id)
                            if not current_data:
                                raise Exception("Не удалось получить текущие данные пользователя из базы.")

                            # Если какие-то поля не были отредактированы, используем текущие значения
                            first_name = first_name if first_name is not None else current_data['first_name']
                            last_name = last_name if last_name is not None else current_data['last_name']
                            otchestvo = otchestvo if otchestvo is not None else current_data['otchestvo']
                            faculty = faculty if faculty is not None else current_data['facultet']
                            group = group if group is not None else current_data['nomer_gruppy']
                            bonus_message = ""
                            # Обновляем профиль в базе данных
                            update_user_profile(user_id, first_name, last_name, otchestvo, faculty, group)

                            # Check if bonus was awarded and notify user
                            updated_data = get_user_data(user_id)

                            # Очищаем временные данные
                            if user_id in user_states and 'temp_data' in user_states[user_id]:
                                del user_states[user_id]['temp_data']

                            # Сбрасываем состояние ожидания
                            if user_id in waiting_for_photo:
                                waiting_for_photo[user_id] = {}

                            if updated_data and is_profile_complete(updated_data) and updated_data[
                                'profile_completed_bonus'] == 1 and not current_data['profile_completed_bonus']:
                                bonus_message = "Ваш профиль успешно сохранен, за это вы получаете 10 приветственных баллов!"
                                vk.messages.send(
                                    user_id=user_id,
                                    message=f"{bonus_message}",
                                    random_id=random.randint(0, 2 ** 20),
                                    keyboard=create_profile_keyboard(user_id)
                                )
                            else:
                                # Отправляем сообщение об успешном сохранении
                                vk.messages.send(
                                    user_id=user_id,
                                    message=f"Ваш профиль успешно сохранен!{bonus_message}",
                                    random_id=random.randint(0, 2 ** 20),
                                    keyboard=create_profile_keyboard(user_id)
                                )

                                # Отправляем уведомление в виде всплывающего сообщения
                                vk.messages.sendMessageEventAnswer(
                                    event_id=event.obj.event_id,
                                    user_id=user_id,
                                    peer_id=event.obj.peer_id,
                                    event_data=json.dumps({"type": "show_snackbar", "text": "Профиль сохранен!"})
                                )
                        except Exception as e:
                            logger.error(f"Ошибка при сохранении профиля пользователя {user_id}: {e}")
                            vk.messages.send(
                                user_id=user_id,
                                message=f"Произошла ошибка при сохранении профиля: {str(e)}. Попробуйте снова.",
                                random_id=random.randint(0, 2 ** 20),
                                keyboard=create_edit_keyboard()
                            )
                            vk.messages.sendMessageEventAnswer(
                                event_id=event.obj.event_id,
                                user_id=user_id,
                                peer_id=event.obj.peer_id,
                                event_data=json.dumps({"type": "show_snackbar", "text": "Ошибка при сохранении"})
                            )
                        continue

                    if payload.get("type") == "start":

                        user_info = get_user_profile_info(vk, user_id)
                        if user_info:
                            first_name = user_info['first_name']
                            last_name = user_info['last_name']
                            add_user_to_database(user_id, first_name, last_name)
                            response = f"Привет!\nВыберите действие:"
                        else:
                            response = "Привет! Не удалось получить информацию о вашем профиле."
                        keyboard = create_main_keyboard(user_id)
                        vk.messages.send(
                            user_id=user_id,
                            message=response,
                            random_id=random.randint(0, 2 ** 20),
                            keyboard=keyboard.get_keyboard(),
                        )

                        vk.messages.sendMessageEventAnswer(
                            event_id=event.obj.event_id,
                            user_id=user_id,
                            peer_id=event.obj.peer_id,
                            event_data=json.dumps({"type": "show_snackbar", "text": "Добро пожаловать!"})
                        )
                        continue

        except requests.exceptions.ReadTimeout as e:
            logger.error(f"Таймаут подключения к VK API: {e}. Переподключение через 10 секунд...")
            time.sleep(10)
        except Exception as e:
            logger.error(f"Неожиданная ошибка: {e}. Перезапуск бота через 10 секунд...")
            time.sleep(10)
def delete_old_tokens():
    db = sqlite3.connect('my_database.db')
    cursor = db.cursor()

    # Рассчитываем время 5 минут назад
    five_minutes_ago = datetime.now() - timedelta(minutes=5)

    # Удаляем токены, созданные более 5 минут назад
    cursor.execute('''
        DELETE FROM tokens 
        WHERE created_at < ?
    ''', (five_minutes_ago.strftime('%Y-%m-%d %H:%M:%S'),))

    deleted_count = cursor.rowcount
    db.commit()
    db.close()

    return f"✅ Удалено {deleted_count} старых токенов"


if __name__ == "__main__":
    delete_old_tokens()

    main()
    # Бесконечный цикл для постоянной очистки токенов
    while True:
        try:
            delete_old_tokens()
            time.sleep(60)  # Ждём 60 секунд (1 минута)
        except KeyboardInterrupt:
            print("❌ Завершение работы...")
        break
