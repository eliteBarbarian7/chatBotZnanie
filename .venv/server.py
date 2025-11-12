from flask import Flask, request, jsonify, render_template, send_from_directory
import base64
from io import BytesIO
from PIL import Image
from pyzbar.pyzbar import decode
from flask_cors import CORS
import sqlite3
from datetime import datetime ,timedelta
import random
import string
import qrcode
import requests
import hashlib
import secrets
import time
import logging  # Добавьте этот импорт в начало файла

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("app.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("QRScanner")
app = Flask(__name__)
CORS(app)

DB_NAME = 'my_database.db'
last_scanned_tokens = {}
# Добавляем глобальную переменную для отслеживания использованных токенов
used_tokens = {}  # token: timestamp
def get_db():
    db = sqlite3.connect(DB_NAME)
    return db


def init_db():
    """Инициализация базы данных с улучшенной структурой"""
    try:
        with app.app_context():
            db = get_db()
            cursor = db.cursor()

            # Создаем таблицу пользователей
            cursor.execute(f"""
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    first_name TEXT,
                    last_name TEXT,
                    otchestvo TEXT,
                    balance INTEGER DEFAULT 0,
                    facultet TEXT DEFAULT '-',
                    nomer_gruppy TEXT DEFAULT '-',
                    consent_given INTEGER DEFAULT 0,
                    profile_completed_bonus INTEGER DEFAULT 0,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Создаем таблицу токенов (с user_id)
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS tokens (
                    token TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    used INTEGER NOT NULL DEFAULT 0,
                    used_at DATETIME,
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                )
            ''')

            # Создаем таблицу истории сканирований
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS scan_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    scanned_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    points_awarded INTEGER NOT NULL DEFAULT 10
                )
            ''')

            # Создаем индексы для улучшения производительности
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_scan_history_time ON scan_history(scanned_at)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_scan_history_token ON scan_history(token)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_tokens_used ON tokens(used)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_tokens_user_id ON tokens(user_id)')


            # Создаем индексы для улучшения производительности
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_scan_history_time ON scan_history(scanned_at)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_scan_history_token ON scan_history(token)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_tokens_used ON tokens(used)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_tokens_user_id ON tokens(user_id)')

            db.commit()
            logger.info("✅ База данных инициализирована успешно")
    except Exception as e:
        logger.error(f"❌ Ошибка инициализации БД: {str(e)}")
        raise

@app.route('/api/faculties', methods=['GET'])
def get_faculties():
    """Получение списка всех факультетов"""
    try:
        db = get_db()
        cursor = db.cursor()

        cursor.execute('''
            SELECT DISTINCT facultet 
            FROM users 
            WHERE facultet != '-' AND facultet IS NOT NULL
            ORDER BY facultet
        ''')
        faculties = cursor.fetchall()

        # Форматируем результат как простой массив строк
        result = [facultet[0] for facultet in faculties if facultet[0]]

        return jsonify({
            'faculties': result
        })

    except Exception as e:
        logger.error(f"❌ Ошибка при получении факультетов: {str(e)}")
        return jsonify({'error': 'Ошибка получения факультетов'}), 500



@app.route('/api/users/<int:user_id>/stats', methods=['GET'])
def get_user_stats(user_id):
    """Получение статистики пользователя с правильным подсчетом сканирований и сравнением с вчерашним днем"""
    try:
        db = get_db()
        cursor = db.cursor()

        # Получаем данные пользователя
        cursor.execute('''
            SELECT balance, facultet, nomer_gruppy
            FROM users
            WHERE user_id = ?
        ''', (user_id,))
        user = cursor.fetchone()

        if not user:
            return jsonify({'error': 'Пользователь не найден'}), 404

        balance, facultet, nomer_gruppy = user

        # Рассчитываем ОБЩЕЕ количество сканирований (все время)
        cursor.execute('''
            SELECT COUNT(*) as total_scans
            FROM scan_history 
            WHERE user_id = ?
        ''', (user_id,))
        total_scans = cursor.fetchone()[0] or 0

        # === ИСПРАВЛЕНИЕ: Сравнение с вчерашним днем вместо предыдущего месяца ===
        from datetime import datetime, timedelta
        now = datetime.now()

        # Получаем начало сегодняшнего дня
        today_start = datetime(now.year, now.month, now.day)

        # Получаем начало вчерашнего дня
        yesterday_start = today_start - timedelta(days=1)
        day_before_yesterday_start = yesterday_start - timedelta(days=1)

        # Количество сканирований за сегодня
        cursor.execute('''
            SELECT COUNT(*) as today_scans
            FROM scan_history 
            WHERE user_id = ? AND scanned_at >= ?
        ''', (user_id, today_start.strftime('%Y-%m-%d %H:%M:%S')))
        today_scans = cursor.fetchone()[0] or 0

        # Количество сканирований за вчера
        cursor.execute('''
            SELECT COUNT(*) as yesterday_scans
            FROM scan_history 
            WHERE user_id = ? AND scanned_at >= ? AND scanned_at < ?
        ''', (user_id, yesterday_start.strftime('%Y-%m-%d %H:%M:%S'), today_start.strftime('%Y-%m-%d %H:%M:%S')))
        yesterday_scans = cursor.fetchone()[0] or 0

        # Количество сканирований за позавчера (для сравнения тренда)
        cursor.execute('''
            SELECT COUNT(*) as day_before_yesterday_scans
            FROM scan_history 
            WHERE user_id = ? AND scanned_at >= ? AND scanned_at < ?
        ''', (user_id, day_before_yesterday_start.strftime('%Y-%m-%d %H:%M:%S'), yesterday_start.strftime('%Y-%m-%d %H:%M:%S')))
        day_before_yesterday_scans = cursor.fetchone()[0] or 0

        # Рассчитываем процент изменения посещаемости по сравнению с вчерашним днем
        if yesterday_scans > 0:
            daily_change = ((today_scans - yesterday_scans) / yesterday_scans) * 100
        elif today_scans > 0:
            daily_change = 100  # Если вчера было 0, а сегодня больше 0 - увеличение на 100%
        else:
            daily_change = 0

        # Определяем тренд для отображения в интерфейсе
        scans_trend = "up" if daily_change > 0 else "down"

        # === КОНЕЦ ИСПРАВЛЕНИЯ ===

        # Рассчитываем место в группе по баллам
        cursor.execute('''
            SELECT COUNT(*) + 1 as rank_in_group
            FROM users 
            WHERE nomer_gruppy = ? AND balance > ?
        ''', (nomer_gruppy, balance))
        rank_in_group = cursor.fetchone()[0] or 1  # Если нет результатов, считаем первым

        # Получаем общее количество пользователей в группе
        cursor.execute('SELECT COUNT(*) FROM users WHERE nomer_gruppy = ?', (nomer_gruppy,))
        total_in_group = cursor.fetchone()[0] or 1  # Если нет студентов в группе, ставим 1 чтобы избежать деления на 0

        # Рассчитываем место на факультете по баллам
        cursor.execute('''
            SELECT COUNT(*) + 1 as rank_in_faculty
            FROM users 
            WHERE facultet = ? AND balance > ?
        ''', (facultet, balance))
        rank_in_faculty = cursor.fetchone()[0] or 1

        # Получаем общее количество пользователей на факультете
        cursor.execute('SELECT COUNT(*) FROM users WHERE facultet = ?', (facultet,))
        total_in_faculty = cursor.fetchone()[0] or 1

        # Рассчитываем уровень активности на основе позиции в группе
        activity_percent = (1 - (rank_in_group - 1) / total_in_group) * 100

        if activity_percent >= 70:
            activity_level = "Высокая"
            activity_trend = "up"
        elif activity_percent >= 40:
            activity_level = "Средняя"
            activity_trend = "up" if daily_change > 0 else "down"
        else:
            activity_level = "Низкая"
            activity_trend = "down"

        # Рассчитываем завершенность профиля
        cursor.execute('''
            SELECT first_name, last_name, facultet, nomer_gruppy
            FROM users
            WHERE user_id = ?
        ''', (user_id,))
        profile_data = cursor.fetchone()

        filled_fields = 0
        if profile_data:
            # Проверяем каждый элемент кортежа
            for field in profile_data:
                # Проверяем, что поле не пустое и не содержит значения по умолчания
                if field and str(field).strip() != '' and str(field).strip() != '-':
                    filled_fields += 1
            profile_completion = int((filled_fields / 4) * 100)
        else:
            profile_completion = 0

        db.close()

        return jsonify({
            'total_scans': total_scans,  # ОБЩЕЕ количество сканирований за все время
            'daily_scans': today_scans,  # Количество сканирований за сегодня
            'daily_change': round(daily_change, 1),  # Изменение по сравнению с вчерашним днем
            'scans_trend': scans_trend,  # Направление тренда для сканирований
            'rank_in_group': {
                'position': rank_in_group,
                'total': total_in_group
            },
            'rank_in_faculty': {
                'position': rank_in_faculty,
                'total': total_in_faculty
            },
            'activity_level': activity_level,
            'activity_trend': activity_trend,
            'profile_completion': profile_completion
        })

    except Exception as e:
        logger.error(f"❌ Ошибка при получении статистики пользователя: {str(e)}")
        return jsonify({'error': 'Ошибка получения статистики'}), 500

@app.route('/api/users/distribution', methods=['GET'])
def get_users_distribution():
    """Получение распределения пользователей по факультетам"""
    try:
        db = get_db()
        cursor = db.cursor()

        # Получаем количество пользователей по факультетам
        cursor.execute('''
            SELECT facultet, COUNT(*) as count 
            FROM users 
            WHERE facultet != '-' 
            GROUP BY facultet 
            ORDER BY count DESC
        ''')
        faculties = cursor.fetchall()

        # Общее количество пользователей
        cursor.execute('SELECT COUNT(*) as total FROM users')
        total_users = cursor.fetchone()[0]

        # Форматируем данные для графика
        labels = []
        data = []
        backgroundColor = []
        borderColor = []

        # Цвета для сегментов графика
        colors = [
            'rgba(0, 105, 255, 0.7)',
            'rgba(76, 175, 79, 0.7)',
            'rgba(255, 193, 7, 0.7)',
            'rgba(220, 53, 69, 0.7)',
            'rgba(156, 39, 176, 0.7)',
            'rgba(255, 87, 34, 0.7)',
            'rgba(33, 150, 243, 0.7)'
        ]

        # Добавляем факультеты
        for facultet, count in faculties:
            percentage = (count / total_users) * 100 if total_users > 0 else 0
            labels.append(facultet)
            data.append(percentage)
            color_index = len(labels) - 1
            backgroundColor.append(colors[color_index % len(colors)])
            borderColor.append(colors[color_index % len(colors)].replace('0.7', '1'))

        # Если всего один факультет, добавляем его как "Другие"
        if len(labels) == 1:
            labels.append('Другие')
            data.append(0)
            backgroundColor.append('rgba(200, 200, 200, 0.7)')
            borderColor.append('rgba(200, 200, 200, 1)')

        return jsonify({
            'labels': labels,
            'datasets': [{
                'data': data,
                'backgroundColor': backgroundColor,
                'borderColor': borderColor,
                'borderWidth': 1
            }]
        })

    except Exception as e:
        logger.error(f"❌ Ошибка при получении распределения пользователей: {str(e)}")
        return jsonify({'error': 'Ошибка получения распределения пользователей'}), 500

@app.route('/api/users/<int:user_id>', methods=['GET'])
def get_user_profile(user_id):
    """Получение подробной информации о пользователе"""
    try:
        db = get_db()
        cursor = db.cursor()

        cursor.execute('''
            SELECT user_id, first_name, last_name, otchestvo, balance,
                   facultet, nomer_gruppy, created_at
            FROM users 
            WHERE user_id = ?
        ''', (user_id,))

        user = cursor.fetchone()
        db.close()

        if not user:
            return jsonify({'error': 'Пользователь не найден'}), 404

        # Формируем полное имя
        full_name_parts = []
        if user[2]:  # last_name
            full_name_parts.append(user[2])
        if user[1]:  # first_name
            full_name_parts.append(user[1])
        if user[3]:  # otchestvo
            full_name_parts.append(user[3])

        full_name = ' '.join(full_name_parts).strip()
        if not full_name:
            full_name = f"Пользователь ID: {user[0]}"

        # Форматируем дату
        formatted_date = 'Неизвестно'
        if user[7]:  # created_at
            try:
                from datetime import datetime
                date_obj = datetime.strptime(user[7], '%Y-%m-%d %H:%M:%S')
                formatted_date = date_obj.strftime('%d.%m.%Y %H:%M')
            except (ValueError, TypeError):
                formatted_date = str(user[7]) if user[7] else 'Неизвестно'

        # Рассчитываем заполнение профиля
        completion_fields = [
            user[1],  # first_name
            user[2],  # last_name
            user[5],  # facultet
            user[6]   # nomer_gruppy
        ]
        filled_fields = sum(1 for field in completion_fields if field and field not in ['-', 'Не указан', 'Не указана'])
        profile_completion = int((filled_fields / 4) * 100)

        return jsonify({
            'user_id': user[0],
            'full_name': full_name,
            'first_name': user[1] or '',
            'last_name': user[2] or '',
            'otchestvo': user[3] or '',
            'balance': user[4] or 0,
            'facultet': user[5] or 'Не указан',
            'nomer_gruppy': user[6] or 'Не указана',
            'formatted_date': formatted_date,
            'profile_completion': profile_completion
        })

    except Exception as e:
        logger.error(f"❌ Ошибка при получении профиля пользователя: {str(e)}")
        return jsonify({'error': 'Ошибка получения профиля пользователя'}), 500

def send_message(user_id):
    access_token = "vk1.a.EdELC2ZLnXrYmA9FMaX8l0AclZtkxUtTp0q0smpuUko6E2McDMzYo2bNYZ1f4e0j0UvpS1LTbntjx7_nd43eLTYxz-wy7e5w_Al79ba4kgORmpeKkJFwHXIdWWBGtnEOZv0fTkTdRm05bOFFagFyJojbx-PDjJWQzdewQPmT4BocUqnDXKlta_1Z7Y7a2StumB80mKXggQS4jTTZ20jnuA"
    version = "5.199"

    message = "✅ Вам начислено 10 баллов за посещение."
    random_id = random.randint(1, 2**32 - 1)

    url = (
        f"https://api.vk.com/method/messages.send?"
        f"user_id={user_id}&"
        f"message={requests.utils.quote(message)}&"
        f"random_id={random_id}&"
        f"access_token={access_token}&"
        f"v={version}"
    )

    try:
        response = requests.get(url)
        result = response.json()
        if 'error' in result:
            print("❌ Ошибка отправки сообщения:", result['error'])
        else:
            print("✅ Сообщение успешно отправлено пользователю", user_id)
    except Exception as e:
        print("❌ Ошибка запроса к ВК:", e)

@app.route('/add_points', methods=['POST'])
def add_points():
    try:
        data = request.get_json()
        user_id = data.get('user_id')
        points = data.get('points', 10)

        # Подключение к БД
        conn = sqlite3.connect(DB_NAME)
        cur = conn.cursor()

        # Начисляем баллы
        cur.execute('''
            UPDATE users SET points = points + ? WHERE user_id = ?
        ''', (points, user_id))

        conn.commit()
        conn.close()

        return jsonify({
            "message": f"✅ Начислено {points} баллов пользователю с ID {user_id}"
        })

    except Exception as e:
        print(f"❌ Ошибка начисления баллов: {e}")
        return jsonify({'error': f'❌ Произошла ошибка: {str(e)}'})

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/scan', methods=['POST'])
def scan_qr():
    try:
        image_data = request.json.get('image')
        if not image_data:
            return jsonify({'error': '❌ Нет изображения в запросе'})

        # Проверяем формат изображения
        if not image_data.startswith("data:image/jpeg;base64,") and not image_data.startswith("data:image/png;base64,"):
            return jsonify({'error': '❌ Неверный формат изображения'})

        # Обрабатываем данные изображения
        if "base64," in image_data:
            _, encoded_image = image_data.split("base64,", 1)
        else:
            encoded_image = image_data

        data = base64.b64decode(encoded_image)

        image = Image.open(BytesIO(data))
        decoded = decode(image)

        if not decoded:
            return jsonify({'error': '❌ QR-код не найден на изображении'})

        qr_data = decoded[0].data.decode('utf-8').strip()

        if 'token=' in qr_data:
            full_token = qr_data.split('token=')[1].strip()

            try:
                # Извлекаем user_id из конца токена (формат: token_user_id)
                token_parts = full_token.rsplit('_', 1)
                if len(token_parts) != 2:
                    return jsonify({'error': '❌ Неверный формат токена'})

                token_part, user_id_str = token_parts
                user_id = int(user_id_str)
            except (ValueError, IndexError):
                return jsonify({'error': '❌ Неверный формат токена'})

            now = time.time()

            # Проверка на дубликат (сканирование за последние 30 секунд)
            if full_token in last_scanned_tokens and now - last_scanned_tokens[full_token] < 30:
                return jsonify({
                    'result': f'⚠️ Токен {full_token} уже сканировался менее чем за 30 секунд ранее.',
                    'duplicate': True,
                    'user_id': user_id
                })

            # Проверка, не был ли токен уже использован
            if full_token in used_tokens:
                return jsonify({
                    'error': '❌ QR-код уже был использован ранее',
                    'token_used': True,
                    'user_id': user_id
                })

            last_scanned_tokens[full_token] = now

            db = get_db()
            cursor = db.cursor()

            # Проверяем наличие токена в базе
            cursor.execute('SELECT * FROM tokens WHERE token = ?', (full_token,))
            row = cursor.fetchone()

            if not row:
                # Проверяем, не был ли токен уже использован
                if full_token in used_tokens:
                    return jsonify({
                        'error': '❌ QR-код уже был использован ранее',
                        'token_used': True,
                        'user_id': user_id
                    })
                return jsonify({'error': '❌ Токен не найден в базе данных'})

            # Получаем информацию о пользователе
            cursor.execute('''
                SELECT user_id, first_name, last_name, facultet, nomer_gruppy 
                FROM users 
                WHERE user_id = ?
            ''', (user_id,))
            user = cursor.fetchone()

            # Формируем ответ с информацией о пользователе
            user_info = {
                'user_id': user_id,
                'token': full_token
            }

            if user:
                user_info.update({
                    'first_name': user[1] or '',
                    'last_name': user[2] or '',
                    'facultet': user[3] or 'Не указан',
                    'nomer_gruppy': user[4] or 'Не указана'
                })

            return jsonify({
                'result': f'✅ Токен найден: {full_token}',
                'token': full_token,
                'user_id': user_id,
                **user_info
            })

        else:
            return jsonify({'result': qr_data})

    except Exception as e:
        print(f"❌ Ошибка при сканировании: {e}")
        return jsonify({'error': f'❌ Произошла ошибка: {str(e)}'})

@app.route('/confirm', methods=['POST'])
def confirm_visit():
    data = request.get_json()
    full_token = data.get('token')

    if not full_token:
        return jsonify({'error': '❌ Токен не указан'})

    try:
        # Извлекаем user_id из конца токена
        token_parts = full_token.rsplit('_', 1)
        if len(token_parts) != 2:
            return jsonify({'error': '❌ Неверный формат токена'})

        token_part, user_id_str = token_parts
        user_id = int(user_id_str)
    except (ValueError, IndexError):
        return jsonify({'error': '❌ Неверный формат токена'})

    db = get_db()
    cursor = db.cursor()

    # Проверка наличия токена
    cursor.execute('SELECT * FROM tokens WHERE token = ?', (full_token,))
    row = cursor.fetchone()

    if not row:
        # Проверяем, не был ли токен уже использован
        if full_token in used_tokens:
            return jsonify({
                'error': '❌ QR-код уже был использован ранее',
                'token_used': True
            })
        return jsonify({'error': '❌ Токен не найден'})

    try:
        # Если пользователь не существует — создаём запись
        cursor.execute('''
            INSERT OR IGNORE INTO users (user_id, balance) VALUES (?, 0)
        ''', (user_id,))

        # Начисляем 10 баллов
        cursor.execute('''
            UPDATE users SET balance = balance + ? WHERE user_id = ?
        ''', (10, user_id))

        # Отправляем сообщение
        send_message(user_id)

        # Сохраняем историю сканирования
        cursor.execute('''
            INSERT INTO scan_history (token, user_id, points_awarded)
            VALUES (?, ?, ?)
        ''', (full_token, user_id, 10))

        # Удаляем использованный токен
        cursor.execute('DELETE FROM tokens WHERE token = ?', (full_token,))
        db.commit()

        # Добавляем токен в список использованных
        used_tokens[full_token] = time.time()

        return jsonify({
            'result': '✅ Вам было зачислено 10 баллов.',
            'user_id': user_id
        })

    except Exception as e:
        db.rollback()
        return jsonify({'error': f'❌ Ошибка: {str(e)}'})

@app.route('/settings')
def settings():
    return render_template('settings.html')

@app.route('/history')
def history():
    db = get_db()
    cursor = db.cursor()
    cursor.execute('''
        SELECT token, created_at 
        FROM tokens 
        ORDER BY created_at DESC 
        LIMIT 20
    ''')
    tokens = cursor.fetchall()
    db.close()

    # Парсим user_id из токена (после последнего символа '_')
    parsed_tokens = []
    for token, created_at in tokens:
        parts = token.rsplit('_', 1)
        if len(parts) == 2:
            token_part, user_id_str = parts
            user_id = int(user_id_str)
            parsed_tokens.append((token, user_id, created_at))

    return render_template('history.html', tokens=parsed_tokens)


@app.route('/users')
def users_page():
    """Отображает страницу пользователей с начальными данными."""
    try:
        db = get_db()
        cursor = db.cursor()

        # Получаем список факультетов для фильтра
        cursor.execute("SELECT DISTINCT facultet FROM users WHERE facultet != '-' ORDER BY facultet")
        faculties = [row[0] for row in cursor.fetchall()]

        # Получаем первые 50 пользователей (или другое количество по умолчанию)
        # Можно также добавить сортировку по умолчанию
        cursor.execute("""
            SELECT user_id, first_name, last_name, otchestvo, balance, facultet, nomer_gruppy, created_at
            FROM users
            ORDER BY created_at DESC
            LIMIT 50
        """)
        users_data = cursor.fetchall()

        # Преобразуем данные пользователей в список словарей для удобства в шаблоне
        # !!! ВАЖНО: Преобразуем created_at из строки в объект datetime !!!
        users = []
        for user in users_data:
            # Формируем полное имя
            full_name = f"{user[2] or ''} {user[1] or ''} {user[3] or ''}".strip()
            if not full_name:
                full_name = f"Пользователь ID: {user[0]}"

            # Преобразуем created_at из строки в datetime объект
            created_at_obj = None
            if user[7]: # Проверяем, что значение не None
                try:
                    # Предполагаем, что формат в БД: 'YYYY-MM-DD HH:MM:SS'
                    created_at_obj = datetime.strptime(user[7], '%Y-%m-%d %H:%M:%S')
                except ValueError:
                    # Если формат не совпадает, оставляем как есть или ставим None
                    pass # created_at_obj останется None

            users.append({
                'user_id': user[0],
                'full_name': full_name,
                'first_name': user[1] or '',
                'last_name': user[2] or '',
                'otchestvo': user[3] or '',
                'balance': user[4],
                'facultet': user[5] or 'Не указан',
                'nomer_gruppy': user[6] or 'Не указана',
                # Передаем объект datetime или None
                'created_at': created_at_obj
            })

        # Группируем пользователей по факультетам (для отображения в шаблоне)
        users_by_faculty = {}
        for user in users:
            faculty = user['facultet']
            if faculty not in users_by_faculty:
                users_by_faculty[faculty] = []
            users_by_faculty[faculty].append(user)

        db.close()

        # Передаем данные в шаблон
        return render_template(
            'users.html',
            users_by_faculty=users_by_faculty,
            faculties=faculties
        )
    except Exception as e:
        import traceback
        logger.error(f"Ошибка при загрузке страницы пользователей: {e}\n{traceback.format_exc()}")
        # Можно отрендерить страницу с сообщением об ошибке
        return render_template('users.html', users_by_faculty={}, faculties=[], error=str(e))

def format_history_date(dt):
    """Форматирует дату для отображения в истории"""
    now = datetime.now()

    # Сегодня
    if dt.date() == now.date():
        return f"Сегодня, {dt.strftime('%H:%M')}"

    # Вчера
    yesterday = now - timedelta(days=1)
    if dt.date() == yesterday.date():
        return f"Вчера, {dt.strftime('%H:%M')}"

    # На этой неделе
    if dt.isocalendar()[1] == now.isocalendar()[1] and dt.year == now.year:
        days = ['Воскресенье', 'Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота']
        return f"{days[dt.weekday()]}, {dt.strftime('%H:%M')}"

    # В этом месяце
    if dt.month == now.month and dt.year == now.year:
        return f"{dt.strftime('%d %b')}, {dt.strftime('%H:%M')}"

    # Ранее
    return dt.strftime('%d.%m.%Y %H:%M')

@app.route('/api/history', methods=['GET'])
def api_history():
    try:
        period = request.args.get('period', 'all')
        user_id = request.args.get('user_id')
        limit = int(request.args.get('limit', 50))
        db = get_db()
        cursor = db.cursor()
        where_clause = ""
        params = []
        if user_id:
            where_clause += " WHERE h.user_id = ?"
            params.append(user_id)
        if period != 'all':
            if where_clause:
                where_clause += " AND"
            else:
                where_clause = " WHERE"
            if period == 'today':
                where_clause += " h.scanned_at >= datetime('now', '-24 hours')"
            elif period == 'week':
                where_clause += " h.scanned_at >= datetime('now', '-7 days')"
            elif period == 'month':
                where_clause += " h.scanned_at >= datetime('now', '-1 month')"
        cursor.execute(f'''
            SELECT h.id, h.token, h.user_id, h.scanned_at, h.points_awarded,
                   u.first_name, u.last_name, u.facultet, u.nomer_gruppy
            FROM scan_history h
            LEFT JOIN users u ON h.user_id = u.user_id
            {where_clause}
            ORDER BY h.scanned_at DESC
            LIMIT ?
        ''', params + [limit])
        history = cursor.fetchall()
        results = []
        for item in history:
            # Правильная обработка часового пояса
            # Время в базе данных хранится в UTC
            utc_time = datetime.strptime(item[3], '%Y-%m-%d %H:%M:%S')

            # Добавляем 3 часа для преобразования в MSK (Московское время, UTC+3)
            msk_time = utc_time + timedelta(hours=3)

            # Форматируем дату для отображения
            formatted_date = msk_time.strftime('%d.%m.%Y %H:%M')

            # Формируем имя пользователя
            user_name = f"{item[6] or ''} {item[5] or ''}".strip()
            if not user_name:
                user_name = f"Пользователь ID: {item[2]}"

            results.append({
                'id': item[0],
                'token': item[1],
                'user_id': item[2],
                'user_name': user_name,
                'facultet': item[7] or 'Не указан',
                'nomer_gruppy': item[8] or 'Не указана',
                'scanned_at': msk_time.strftime('%Y-%m-%d %H:%M:%S'),
                'formatted_date': formatted_date,
                'points_awarded': item[4]
            })
        return jsonify({'history': results})
    except Exception as e:
        logger.error(f"❌ Ошибка получения истории сканирований: {str(e)}")
        return jsonify({'error': 'Ошибка получения истории'}), 500

@app.route('/api/history/stats', methods=['GET'])
def api_history_stats():
    try:
        period = request.args.get('period', 'week')
        user_id = request.args.get('user_id')  # Фильтр по пользователю
        db = get_db()
        cursor = db.cursor()
        moscow_offset = timedelta(hours=3)  # MSK+3 (а не +4)

        now = datetime.now()

        # Определяем интервал и метки
        if period == 'today':
            date_interval = now - timedelta(hours=24)
            # Генерируем метки для часов
            labels = [f"{h:02d}:00" for h in range(24)]
            time_format = 'hour'
            time_group = "strftime('%H', datetime(scanned_at, '+3 hours'))"  # Изменено с +4 на +3
        elif period == 'week':
            date_interval = now - timedelta(days=7)
            # Пн=0, Вт=1, ..., Вс=6
            days = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс']
            labels = days
            time_format = 'day'
            # SQLite возвращает 0=Вс, 1=Пн, ..., 6=Сб
            time_group = "strftime('%w', datetime(scanned_at, '+3 hours'))"  # Изменено с +4 на +3
        else:  # month
            date_interval = now - timedelta(days=30)
            # Генерируем список дней только за последние 30 дней
            days_in_period = (now - date_interval).days + 1
            labels = []
            date_keys = []
            for i in range(days_in_period - 1, -1, -1):
                date = now - timedelta(days=i)
                labels.append(date.strftime('%d %b'))
                # Сохраняем ключи в том же формате, что и в запросе
                date_keys.append(date.strftime('%Y-%m-%d'))
            time_format = 'date'
            time_group = "strftime('%Y-%m-%d', datetime(scanned_at, '+3 hours'))"  # Изменено с +4 на +3

        # Формируем условие WHERE
        where_clause = " WHERE 1=1 "
        params = []

        if user_id:
            where_clause += " AND h.user_id = ? "
            params.append(int(user_id))

        where_clause += " AND h.scanned_at >= ? "
        params.append(date_interval.strftime('%Y-%m-%d %H:%M:%S'))

        # SQL-запрос: суммируем баллы
        query = f'''
            SELECT {time_group}, SUM(h.points_awarded)
            FROM scan_history h
            {where_clause}
            GROUP BY {time_group}
            ORDER BY {time_group}
        '''

        cursor.execute(query, params)
        stats = cursor.fetchall()

        # Преобразуем результаты в словарь
        data_dict = {}
        for row in stats:
            key = str(row[0]).zfill(2)  # Добавляем ведущий ноль для часов

            # Для дней недели: SQLite возвращает 0=Вс, 1=Пн, ..., 6=Сб
            # Нам нужно: 0=Пн, 1=Вт, ..., 6=Вс
            if time_format == 'day':
                # Преобразуем 0 -> 6, 1 -> 0, 2 -> 1, ..., 6 -> 5
                day_index = (int(key) + 6) % 7
                key = str(day_index)

            # Для месяцев сохраняем ключи в формате YYYY-MM-DD
            elif time_format == 'date':
                # Для месяца оставляем ключ как есть
                pass

            data_dict[key] = row[1]  # баллы

        # Формируем данные для графика
        data = []
        for i, label in enumerate(labels):
            # Для дней недели используем индекс как ключ
            if time_format == 'day':
                key = str(i)
            # Для часов используем номер часа без :00
            elif time_format == 'hour':
                key = str(i).zfill(2)  # 00, 01, ..., 23
            # Для месяца используем сохраненные ключи
            else:
                key = date_keys[i] if 'date_keys' in locals() else label

            data.append(data_dict.get(key, 0))

        # Подпись в зависимости от контекста
        if user_id:
            cursor.execute('SELECT first_name, last_name FROM users WHERE user_id = ?', (user_id,))
            user = cursor.fetchone()
            if user and (user[0] or user[1]):
                user_name = f"{user[1] or ''} {user[0] or ''}".strip()
                dataset_label = f"Баллы — {user_name}"
            else:
                dataset_label = f"Баллы — Пользователь {user_id}"
        else:
            if period == 'today':
                dataset_label = "Баллы за сегодня"
            elif period == 'week':
                dataset_label = "Баллы за неделю"
            else:
                dataset_label = "Баллы за месяц"

        # Определение максимального значения для правильного масштаба
        max_value = max(data) if data else 10
        step_size = 10
        if max_value > 100:
            step_size = 20
        elif max_value > 50:
            step_size = 10
        else:
            step_size = 5

        # Добавляем информацию о максимальном значении для правильного масштабирования
        response = {
            'labels': labels,
            'datasets': [{
                'label': dataset_label,
                'data': data,
                'backgroundColor': 'rgba(35, 100, 255, 0.6)',
                'borderColor': 'rgba(35, 100, 255, 1)',
                'borderWidth': 1,
                'borderRadius': 6
            }],
            'max_value': max_value,
            'step_size': step_size,
            'period': period  # Добавляем информацию о периоде
        }
        return jsonify(response)

    except Exception as e:
        logger.error(f"❌ Ошибка получения статистики: {str(e)}")
        return jsonify({'error': 'Ошибка получения статистики'}), 500

@app.route('/api/history/top', methods=['GET'])
def api_history_top():
    try:
        period = request.args.get('period', 'all')
        limit = int(request.args.get('limit', 10))
        db = get_db()
        cursor = db.cursor()
        where_clause = ""
        if period != 'all':
            if period == 'week':
                where_clause = " WHERE h.scanned_at >= datetime('now', '-7 days')"
            elif period == 'month':
                where_clause = " WHERE h.scanned_at >= datetime('now', '-1 month')"
        cursor.execute(f'''
            SELECT h.user_id, u.first_name, u.last_name, u.facultet, u.nomer_gruppy, SUM(h.points_awarded) as total_points
            FROM scan_history h
            JOIN users u ON h.user_id = u.user_id
            {where_clause}
            GROUP BY h.user_id
            ORDER BY total_points DESC
            LIMIT ?
        ''', (limit,))
        top_users = cursor.fetchall()
        results = []
        for i, user in enumerate(top_users):
            user_name = f"{user[2] or ''} {user[1] or ''}".strip()
            if not user_name:
                user_name = f"Пользователь ID: {user[0]}"
            rank = i + 1
            rank_class = "gold" if rank == 1 else "silver" if rank == 2 else "bronze" if rank == 3 else ""
            results.append({
                'rank': rank,
                'rank_class': rank_class,
                'user_id': user[0],
                'name': user_name,
                'facultet': user[3] or 'Не указан',
                'nomer_gruppy': user[4] or 'Не указана',
                'points': user[5]
            })
        return jsonify({'top_users': results})
    except Exception as e:
        logger.error(f"❌ Ошибка получения топ пользователей: {str(e)}")
        return jsonify({'error': 'Ошибка получения топ пользователей'}), 500

@app.route('/api/history/export', methods=['GET'])
def api_history_export():
    try:
        export_format = request.args.get('format', 'csv')
        period = request.args.get('period', 'all')
        user_id = request.args.get('user_id')
        db = get_db()
        cursor = db.cursor()
        where_clause = ""
        params = []
        if user_id:
            where_clause += " WHERE h.user_id = ?"
            params.append(user_id)
        if period != 'all':
            if where_clause:
                where_clause += " AND"
            else:
                where_clause = " WHERE"
            if period == 'today':
                where_clause += " h.scanned_at >= date('now')"
            elif period == 'week':
                where_clause += " h.scanned_at >= date('now', '-7 days')"
            elif period == 'month':
                where_clause += " h.scanned_at >= date('now', '-1 month')"
        cursor.execute(f'''
            SELECT h.token, h.user_id, h.scanned_at, h.points_awarded,
                   u.first_name, u.last_name, u.facultet, u.nomer_gruppy
            FROM scan_history h
            LEFT JOIN users u ON h.user_id = u.user_id
            {where_clause}
            ORDER BY h.scanned_at DESC
        ''', params)
        history = cursor.fetchall()
        if export_format == 'csv':
            output = StringIO()
            writer = csv.writer(output)
            writer.writerow(['Дата и время', 'ID', 'Имя', 'Фамилия', 'Факультет', 'Группа', 'Баллы'])
            for item in history:
                writer.writerow([
                    item[2],
                    item[1],
                    item[4] or '',
                    item[5] or '',
                    item[6] or 'Не указан',
                    item[7] or 'Не указана',
                    item[3]
                ])
            response = app.response_class(output.getvalue(), mimetype='text/csv')
            response.headers["Content-Disposition"] = "attachment; filename=history.csv"
            return response
        else:
            return jsonify({'error': 'Неподдерживаемый формат'}), 400
    except Exception as e:
        logger.error(f"❌ Ошибка экспорта истории: {str(e)}")
        return jsonify({'error': 'Ошибка экспорта истории'}), 500

# Добавляем обработку ошибок
@app.errorhandler(404)
def page_not_found(e):
    return jsonify({'error': 'Endpoint not found'}), 404

@app.errorhandler(500)
def internal_server_error(e):
    logger.exception("500 error")
    return jsonify({'error': 'Internal server error'}), 500

@app.route('/sounds/<filename>')
def serve_sound(filename):
    return send_from_directory('static/sounds', filename)



@app.route('/api/users', methods=['GET'])
def get_all_users():
    """Получение списка всех пользователей с возможностью фильтрации и пагинации"""
    try:
        # Параметры запроса
        page = int(request.args.get('page', 1))
        per_page = int(request.args.get('per_page', 50))
        sort_by = request.args.get('sort_by', 'created_at')
        sort_order = request.args.get('sort_order', 'desc')
        min_balance = request.args.get('min_balance', None)
        max_balance = request.args.get('max_balance', None)
        group = request.args.get('group', '')  # Изменено с nomer_gruppy на group
        search = request.args.get('q', '')  # Добавлен параметр поиска

        # Проверка сортировки
        if sort_by not in ['user_id', 'first_name', 'last_name', 'balance', 'facultet', 'nomer_gruppy', 'created_at']:
            sort_by = 'created_at'
        if sort_order not in ['asc', 'desc']:
            sort_order = 'desc'

        db = get_db()
        cursor = db.cursor()

        # Базовый SQL-запрос
        query = '''
            SELECT user_id, first_name, last_name, otchestvo, balance, 
                   facultet, nomer_gruppy, created_at 
            FROM users 
            WHERE 1=1
        '''
        params = []

        # Получаем список факультетов (обрабатываем как список)
        facultets = request.args.getlist('facultet')
        # Удаляем пустые значения и "all"
        facultets = [f for f in facultets if f and f != 'all' and f != 'Все факультеты']

        # Добавляем условия фильтрации
        if facultets:
            # Создаем плейсхолдеры для каждого факультета
            placeholders = ','.join(['?' for _ in facultets])
            query += f' AND facultet IN ({placeholders})'
            params.extend(facultets)

        if min_balance is not None:
            try:
                min_bal = int(min_balance)
                if min_bal > 0:
                    query += ' AND balance >= ?'
                    params.append(min_bal)
            except ValueError:
                pass

        if max_balance is not None:
            try:
                max_bal = int(max_balance)
                if max_bal < 10000:
                    query += ' AND balance <= ?'
                    params.append(max_bal)
            except ValueError:
                pass

        if group:
            query += ' AND nomer_gruppy LIKE ?'
            params.append(f'%{group}%')

        # Добавляем поиск по имени, фамилии или ID
        if search:
            search_term = f'%{search}%'
            query += ' AND (first_name LIKE ? OR last_name LIKE ? OR CAST(user_id AS TEXT) LIKE ?)'
            params.extend([search_term, search_term, search_term])

        # Сортировка и пагинация
        query += f' ORDER BY {sort_by} {sort_order}'
        offset = (page - 1) * per_page
        query += ' LIMIT ? OFFSET ?'
        params.extend([per_page, offset])

        cursor.execute(query, params)
        users = cursor.fetchall()

        # Форматирование результата
        result = []
        for user in users:
            # Формируем полное имя
            full_name_parts = []
            if user[2]:  # last_name
                full_name_parts.append(user[2])
            if user[1]:  # first_name
                full_name_parts.append(user[1])
            if user[3]:  # otchestvo
                full_name_parts.append(user[3])

            full_name = ' '.join(full_name_parts).strip()
            if not full_name:
                full_name = f"Пользователь ID: {user[0]}"

            # Форматируем дату
            formatted_date = 'Неизвестно'
            if user[7]:  # created_at
                try:
                    from datetime import datetime
                    date_obj = datetime.strptime(user[7], '%Y-%m-%d %H:%M:%S')
                    formatted_date = date_obj.strftime('%d.%m.%Y %H:%M')
                except (ValueError, TypeError):
                    formatted_date = str(user[7]) if user[7] else 'Неизвестно'

            result.append({
                'user_id': user[0],
                'full_name': full_name,
                'first_name': user[1] or '',
                'last_name': user[2] or '',
                'otchestvo': user[3] or '',
                'balance': user[4] or 0,
                'facultet': user[5] or 'Не указан',
                'nomer_gruppy': user[6] or 'Не указана',
                'formatted_date': formatted_date
            })

        # Получаем общее количество для пагинации
        count_query = 'SELECT COUNT(*) FROM users WHERE 1=1'
        count_params = []

        # Добавляем условия фильтрации для подсчета
        if facultets:
            placeholders = ','.join(['?' for _ in facultets])
            count_query += f' AND facultet IN ({placeholders})'
            count_params.extend(facultets)

        if min_balance is not None:
            try:
                min_bal = int(min_balance)
                if min_bal > 0:
                    count_query += ' AND balance >= ?'
                    count_params.append(min_bal)
            except ValueError:
                pass

        if max_balance is not None:
            try:
                max_bal = int(max_balance)
                if max_bal < 10000:
                    count_query += ' AND balance <= ?'
                    count_params.append(max_bal)
            except ValueError:
                pass

        if group:
            count_query += ' AND nomer_gruppy LIKE ?'
            count_params.append(f'%{group}%')

        if search:
            search_term = f'%{search}%'
            count_query += ' AND (first_name LIKE ? OR last_name LIKE ? OR CAST(user_id AS TEXT) LIKE ?)'
            count_params.extend([search_term, search_term, search_term])

        cursor.execute(count_query, count_params)
        total_count = cursor.fetchone()[0]
        total_pages = (total_count + per_page - 1) // per_page

        db.close()

        return jsonify({
            'users': result,
            'page': page,
            'total_pages': total_pages,
            'total_users': total_count
        })

    except Exception as e:
        logger.error(f"❌ Ошибка при получении списка пользователей: {str(e)}")
        return jsonify({'error': 'Ошибка получения списка пользователей'}), 500

@app.route('/api/users/search', methods=['GET'])
def search_users():
    """Поиск пользователей по различным критериям"""
    try:
        query = request.args.get('q', '').strip()
        if not query:
            return jsonify({'users': []})

        db = get_db()
        cursor = db.cursor()

        # Подготовка SQL-запроса
        search_pattern = f"%{query}%"
        cursor.execute('''
            SELECT user_id, first_name, last_name, otchestvo, balance,
                   facultet, nomer_gruppy, created_at
            FROM users 
            WHERE (first_name LIKE ? OR last_name LIKE ? OR
                   (first_name|| ' '|| last_name) LIKE ? OR
                   (last_name|| ' '|| first_name) LIKE ? OR
                   facultet LIKE ? OR nomer_gruppy LIKE ?)
            LIMIT 20
        ''', (search_pattern, search_pattern, search_pattern, search_pattern, search_pattern, search_pattern))

        users = cursor.fetchall()
        results = []

        for user in users:
            # Формируем полное имя
            full_name_parts = []
            if user[2]:  # last_name
                full_name_parts.append(user[2])
            if user[1]:  # first_name
                full_name_parts.append(user[1])
            if user[3]:  # otchestvo
                full_name_parts.append(user[3])

            full_name = ' '.join(full_name_parts).strip()
            if not full_name:
                full_name = f"Пользователь ID: {user[0]}"

            # Форматируем дату
            formatted_date = 'Неизвестно'
            if user[7]:  # created_at
                try:
                    from datetime import datetime
                    date_obj = datetime.strptime(user[7], '%Y-%m-%d %H:%M:%S')
                    formatted_date = date_obj.strftime('%d.%m.%Y %H:%M')
                except (ValueError, TypeError):
                    formatted_date = str(user[7]) if user[7] else 'Неизвестно'

            results.append({
                'user_id': user[0],
                'full_name': full_name,
                'first_name': user[1] or '',
                'last_name': user[2] or '',
                'otchestvo': user[3] or '',
                'balance': user[4] or 0,
                'facultet': user[5] or 'Не указан',
                'nomer_gruppy': user[6] or 'Не указана',
                'formatted_date': formatted_date
            })

        db.close()
        return jsonify({'users': results})

    except Exception as e:
        logger.error(f"❌ Ошибка поиска пользователей: {str(e)}")
        return jsonify({'error': 'Ошибка поиска пользователей'}), 500


if __name__ == '__main__':
    init_db()
    app.run(debug=True, port = 5000)
