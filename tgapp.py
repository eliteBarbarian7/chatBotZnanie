import telebot

# Вставьте токен вашего бота
TOKEN = '7781146963:AAHWc1vqHlSrry0wEfAncexITgt3y1JuM9U'

bot = telebot.TeleBot(TOKEN)

# Список ID администраторов (замените на реальные ID)
ADMINS = {883951683, 5074990085}  # Пример: ваш Telegram ID

# Проверка, является ли пользователь администратором
def is_admin(user_id):
    return user_id in ADMINS

@bot.message_handler(commands=['getmyid'])
def get_my_id(message):
    bot.reply_to(message, f"Ваш ID: {message.from_user.id}")

# Команда /start
@bot.message_handler(commands=['start'])
def start(message):
    user_id = message.from_user.id

    if not is_admin(user_id):
        bot.reply_to(message, "У вас нет прав для использования этого бота.")
        return

    keyboard = telebot.types.InlineKeyboardMarkup()
    web_app_button = telebot.types.InlineKeyboardButton(
        text="Открыть веб-приложение",
        web_app=telebot.types.WebAppInfo(url='https://nimbly-ready-barnacle.cloudpub.ru/')
    )
    keyboard.add(web_app_button)
    bot.send_message(
        message.chat.id,
        'Нажмите на кнопку, чтобы открыть веб-приложение:',
        reply_markup=keyboard
    )

# Команда /add_admin <user_id>
@bot.message_handler(commands=['add_admin'])
def add_admin(message):
    user_id = message.from_user.id

    if not is_admin(user_id):
        bot.reply_to(message, "У вас нет прав для выполнения этой команды.")
        return

    try:
        target_id = int(message.text.split()[1])
        ADMINS.add(target_id)
        bot.reply_to(message, f"Пользователь с ID {target_id} назначен администратором.")
    except (IndexError, ValueError):
        bot.reply_to(message, "Использование: /add_admin <user_id>")

# Команда /delete_admin <user_id>
@bot.message_handler(commands=['delete_admin'])
def delete_admin(message):
    user_id = message.from_user.id

    if not is_admin(user_id):
        bot.reply_to(message, "У вас нет прав для выполнения этой команды.")
        return

    try:
        target_id = int(message.text.split()[1])
        if target_id in ADMINS:
            ADMINS.remove(target_id)
            bot.reply_to(message, f"Пользователь с ID {target_id} больше не является администратором.")
        else:
            bot.reply_to(message, f"Пользователь с ID {target_id} не был администратором.")
    except (IndexError, ValueError):
        bot.reply_to(message, "Использование: /delete_admin <user_id>")

# Обработка любых других сообщений
@bot.message_handler(func=lambda message: True)
def handle_unknown(message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        bot.reply_to(message, "У вас нет прав для использования этого бота.")

# Запуск бота
bot.polling(none_stop=True)
