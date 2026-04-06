
import discord
from discord.ext import commands
import random
import asyncio
import re
from discord import app_commands
import json
from discord.ui import View, Button
import sqlite3
import yt_dlp
import asyncio
import requests
from io import BytesIO
import base64
import sys
import os






# =========================
# 🗄️ БАЗА ДАННЫХ
# =========================

conn = sqlite3.connect("bot.db")
cursor = conn.cursor()

# Таблица монет: хранит количество монет у каждого пользователя
cursor.execute("""
CREATE TABLE IF NOT EXISTS coins (
    user_id TEXT PRIMARY KEY,
    amount INTEGER
)
""")

# Таблица фильтров: кастомные автоответы на слова (куплены через !buy filter)
cursor.execute("""
CREATE TABLE IF NOT EXISTS filters (
    word TEXT PRIMARY KEY,
    reply TEXT
)
""")

# Таблица запрещённых слов: слова, сообщения с которыми автоматически удаляются
cursor.execute("""
CREATE TABLE IF NOT EXISTS banned_words (
    word TEXT PRIMARY KEY
)
""")

# Таблица предметов: инвентарь каждого пользователя (delete и т.д.)
cursor.execute("""
CREATE TABLE IF NOT EXISTS items (
    user_id TEXT,
    item TEXT,
    count INTEGER,
    PRIMARY KEY(user_id, item)
)
""")

conn.commit()

# =========================
# 📁 ФАЙЛ ДАННЫХ И ГЛОБАЛЬНЫЕ ПЕРЕМЕННЫЕ
# =========================

DATA_FILE = "data.json"  # Файл для хранения данных между перезапусками

filters = {}  # Словарь кастомных фильтров: {слово: ответ}
user_items = {}  # Инвентарь пользователей: {user_id: {предмет: количество}}

# Цены предметов в магазине
shop_items = {
    "filter": 250,
    "banword": 1000,
    "delete": 200,
    "remove banword": 1500
}


def contains_phrase(text, phrase):
    """
    Проверяет, содержит ли текст указанную фразу или слово.
    Для фраз с пробелами — простой поиск подстроки.
    Для одиночных слов — поиск по границам слова (\\b),
    чтобы не срабатывало на части других слов.

    :param text: исходный текст для поиска
    :param phrase: слово или фраза для поиска
    :return: True если найдено, False если нет
    """
    if " " in phrase:
        return phrase in text
    return re.search(rf'\b{re.escape(phrase)}\b', text) is not None


def save_data():
    data = {
        "coins": coins,
        "inventory": inventory,
        "filters": filters,
        "user_items": user_items,
        "banned_words": banned_words,
        "music_list": music_list,
        "playlists": playlists,
        "autodel_settings": autodel_settings  # ← добавь
    }
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=4)


def load_data():
    global coins, inventory, filters, user_items, banned_words, music_list, playlists, autodel_settings
    try:
        with open(DATA_FILE, "r") as f:
            data = json.load(f)
        coins = data.get("coins", {})
        inventory = data.get("inventory", {})
        filters = data.get("filters", {})
        user_items = data.get("user_items", {})
        banned_words = data.get("banned_words", banned_words)
        music_list = data.get("music_list", music_list)
        playlists = data.get("playlists", {})
        autodel_settings = data.get("autodel_settings", {})  # ← добавь
    except:
        coins = {}
        inventory = {}
        filters = {}
        user_items = {}

def add_item(user_id, item):
    """
    Добавляет предмет в список инвентаря пользователя (inventory).
    После добавления сохраняет данные в файл.

    :param user_id: ID пользователя Discord
    :param item: название предмета (строка)
    """
    uid = str(user_id)
    inventory.setdefault(uid, [])
    inventory[uid].append(item)
    save_data()


def get_coins(user_id):
    """
    Возвращает текущее количество монет пользователя из базы данных SQLite.
    Если пользователь не найден — возвращает 0.

    :param user_id: ID пользователя Discord
    :return: количество монет (int)
    """
    cursor.execute("SELECT amount FROM coins WHERE user_id=?", (str(user_id),))
    result = cursor.fetchone()
    return result[0] if result else 0


def add_coins(user_id, amount):
    """
    Добавляет (или вычитает при отрицательном amount) монеты
    пользователю в SQLite. Использует INSERT OR UPDATE чтобы
    создать запись если её ещё нет.

    :param user_id: ID пользователя Discord
    :param amount: количество монет для добавления (отрицательное — списать)
    """
    uid = str(user_id)
    current = get_coins(uid)
    cursor.execute("""
    INSERT INTO coins(user_id, amount)
    VALUES(?, ?)
    ON CONFLICT(user_id) DO UPDATE SET amount=?
    """, (uid, current + amount, current + amount))
    conn.commit()


def remove_coins(user_id, amount):
    """
    Списывает монеты у пользователя, но не ниже 0.
    Работает через глобальный словарь coins (не SQLite).

    :param user_id: ID пользователя Discord
    :param amount: количество монет для списания
    """
    uid = str(user_id)
    coins[uid] = max(0, get_coins(user_id) - amount)
    save_data()


def has_item(user_id, item):
    """
    Проверяет, есть ли предмет в инвентаре пользователя.

    :param user_id: ID пользователя Discord
    :param item: название предмета
    :return: True если есть, False если нет
    """
    return item in inventory.get(str(user_id), [])


# Предметы магазина оружия (задел на будущее, не используется активно)
SHOP = {
    "sniper": 350,
    "minigun": 250,
    "shotgun": 280,
    "uzi": 230
}

coins = {}  # Глобальный кэш монет: {user_id: amount}
inventory = {}  # Глобальный инвентарь: {user_id: [предметы]}

# =========================
# 🤖 НАСТРОЙКА БОТА
# =========================

intents = discord.Intents.default()
intents.message_content = True  # Нужно для чтения содержимого сообщений
intents.members = True  # Нужно для получения информации об участниках

bot = commands.Bot(command_prefix='!', intents=intents)

# 🔥 ID пользователей (для персональных ответов и разграничения прав)
MY_ID = 1151575407666139291  # я (администратор бота)
MY_ID2 = 1175806997845778572  # релз
MY_ID3 = 1042052101230034995  # аеросогс
MY_ID4 = 647154147371515911  # еминем
MY_ID5 = 1134533670829555852  # велег
MY_ID6 = 1167748208517206047  # рагалек
MY_ID7 = 1486614989816074382  # мои втарои агг

# 🟣 Фразы для команды !suck (одна выбирается случайно)
action_phrases = [
    "отсосал ", "сделал горловой ",
    "сделал лучший слюнявый минет ", "сделал слюнявый и горловой минет "
]

# =========================
# 💬 СЛОВАРИ АВТООТВЕТОВ
# =========================

# Ответы когда администратор (MY_ID) реплаит на сообщение самого бота
for_admin = {
    ("чо ряльн", "чо ряльна", "чо реально", "правдо что ле",
     "правда что ле", "правда что ли", "правда что ле"): [
        "Ои прастите, ета непрафто", "Нед йа пашутил азазазаз"
    ],
}

# Автоответы для обычных пользователей (не вошедших в персональные списки)
auto_replies = {
    ("иди нахуи", "ити нахуи", "иди нохуи", "ити нохуи", "иде нахуи", "ите нахуи"): [
        "Сам иди нахуи", "Да пашел ти нахуи", "Савали епало свинота", "Ти саепал суга"
    ],
    ("префет", "превет", "привет", "прифет"): ["пака пляд", "бзз бз"],
    ("аеро нуп", "аеросегс нуп", "аеросикс нуп", "аеросогс нуп", "аеросекс нуп"): ["Сам нуп", "Фрун фююю"],
    ("аеро про", "аеросегс про", "аеросикс про", "аеросогс про", "аеросекс про"): ["Доооо", "Сагласен"],
    ("кто я",): ["пидор", "тебе слово не давали", "долбаёб"],
    ("макра", "макро"): ["ыцыэыээ макра скарее", "скарее макра р тп зет портал", "р тп драка раса скарее"]
}

# Персональные ответы для MY_ID (администратора)
replies_admin = {
    ("иди нахуи", "ити нахуи", "иди нохуи", "ити нохуи", "иде нахуи", "ите нахуи"): [
        "Доо пусд идет нахуи он", "Азазазазаз доооо", "Ряльн суга"
    ],
    ("префет", "превет", "привет", "прифет"): ["префед", "хай"],
    ("аеро нуп", "аеросегс нуп", "аеросикс нуп", "аеросогс нуп", "аеросекс нуп"): [
        "Дооо", "Сагласен", "азазазаз ряльн", "фр бро фр"
    ],
    ("аеро про", "аеросегс про", "аеросикс про", "аеросогс про", "аеросекс про"): [
        "50 на 50 йа тумаю", "ну наверна да"
    ],
    ("кто я",): ["Мастир", "Крутои ряльн"],
    ("все нупи", "все нупы", "вси нупи", "вси нупы", "все нюпы", "все нюпи", "вси нюпы", "вси нюпи"): [
        "савали епало", "толька ти"
    ]
}

# Персональные ответы для MY_ID2 (релз)
replies_relz = {
    ("иди нахуи", "ити нахуи", "иди нохуи", "ити нохуи", "иде нахуи", "ите нахуи"): [
        "Полнастью салидарен с релсам", "Сагласен с тапои релс"
    ],
    ("префет", "превет", "привет", "прифет"): ["префед рилзи", "хай пидиди"],
    ("аеро нуп", "аеросегс нуп", "аеросикс нуп", "аеросогс нуп", "аеросекс нуп"): [
        "Дооо", "Сагласен", "азазазаз ряльн", "фр бро фр"
    ],
    ("аеро про", "аеросегс про", "аеросикс про", "аеросогс про", "аеросекс про"): ["Пачти каг релс", "Релс лучш"],
    ("кто я",): ["Релси", "Пидиди"],
    ("макра", "макро"): ["ыцыэыээ макра скарее", "скарее макра р тп зет портал", "р тп драка раса скарее"]
}

# Персональные ответы для MY_ID3 (аеросогс)
replies_aerosix = {
    ("иди нахуи", "ити нахуи", "иди нохуи", "ити нохуи", "иде нахуи", "ите нахуи"): [
        "Туда ефо", "Сагласен с тапои Епштеин"
    ],
    ("префет", "превет", "привет", "прифет"): ["префед петафил", "Фау епштеин"],
    ("аеро нуп", "аеросегс нуп", "аеросикс нуп", "аеросогс нуп", "аеросекс нуп"): [
        "Сачем ты так про сибя", "Не правдо"
    ],
    ("аеро про", "аеросегс про", "аеросикс про", "аеросогс про", "аеросекс про"): ["ряльнааа", "До ти карол"],
    ("кто я",): ["Аерососг", "Епштеин"],
    ("макра", "макро"): ["ыцыэыээ макра скарее", "скарее макра р тп зет портал", "р тп драка раса скарее"]
}

# 🚫 Слова и фразы — сообщения с ними автоматически удаляются
banned_words = [
    "релс нуп", "рихт нуп", "велег нуп", "рихт нуб", "релс нуб", "велег нуб",
    "нуб релс", "нуп релс", "нуп рихт", "нуб рихт", "релз нуб", "релз нуп", "нуп релз", "нуб релз"
]

# =========================
# ⚔️ СИСТЕМА ДУЭЛЕЙ
# =========================

# Хранилище активных дуэлей: {channel_id: DuelSession}
# В одном канале может идти только одна дуэль одновременно
active_duels = {}


class DuelSession:
    """
    Хранит полное состояние одной активной дуэли между двумя игроками.

    Атрибуты:
        challenger (Member): участник, который вызвал на дуэль
        opponent (Member): участник, которого вызвали
        channel (TextChannel): канал где идёт дуэль
        hit_chance (dict): {user_id: знаменатель} — шанс попадания 1/знаменатель
        current_turn (int): ID игрока, чей сейчас ход
        bot_messages (list): сообщения бота для удаления в конце дуэли
        player_messages (list): сообщения !shoot / !aim игроков для удаления
    """

    def __init__(self, challenger, opponent, channel):
        self.challenger = challenger
        self.opponent = opponent
        self.channel = channel
        # Начальный шанс попадания 1/7 для обоих игроков
        self.hit_chance = {
            challenger.id: 7,
            opponent.id: 7
        }
        # Первым ходит тот, кто вызвал на дуэль
        self.current_turn = challenger.id
        self.bot_messages = []
        self.player_messages = []

    def get_other(self, user_id):
        """
        Возвращает объект противника для указанного игрока.

        :param user_id: ID текущего игрока
        :return: объект Member противника
        """
        if user_id == self.challenger.id:
            return self.opponent
        return self.challenger

    def get_chance_display(self, user_id):
        """
        Возвращает строковое отображение текущего шанса попадания.
        Например при знаменателе 5 вернёт "1/5".

        :param user_id: ID игрока
        :return: строка вида "1/N"
        """
        return f"1/{self.hit_chance[user_id]}"

    def aim(self, user_id):
        """
        Прицеливание: улучшает шанс попадания на одну ступень.
        Уменьшает знаменатель на 1 (1/7 → 1/6 → ... → 1/3).
        Минимальный знаменатель — 3, дальше не улучшается.

        :param user_id: ID игрока который прицеливается
        """
        if self.hit_chance[user_id] > 3:
            self.hit_chance[user_id] -= 1

    def shoot(self, user_id):
        """
        Выстрел: определяет попал ли игрок, затем сбрасывает
        шанс обратно до 1/7 (независимо от результата).
        Попадание происходит если random.randint(1, знаменатель) == 1.

        :param user_id: ID стреляющего игрока
        :return: True если попал, False если промахнулся
        """
        denom = self.hit_chance[user_id]
        hit = random.randint(1, denom) == 1
        self.hit_chance[user_id] = 7  # Сброс шанса после выстрела
        return hit

    def is_players_turn(self, user_id):
        """
        Проверяет является ли ход данного игрока текущим.

        :param user_id: ID игрока
        :return: True если сейчас его ход
        """
        return self.current_turn == user_id

    def switch_turn(self):
        """
        Передаёт ход другому игроку.
        Переключает current_turn между challenger и opponent.
        """
        if self.current_turn == self.challenger.id:
            self.current_turn = self.opponent.id
        else:
            self.current_turn = self.challenger.id


class DuelAcceptView(View):
    """
    Интерактивные кнопки для принятия или отклонения вызова на дуэль.
    Показывается только игроку которого вызвали (opponent).
    Таймаут 30 секунд — после этого дуэль автоматически отменяется.
    """

    def __init__(self, challenger, opponent, channel):
        super().__init__(timeout=30)
        self.challenger = challenger
        self.opponent = opponent
        self.channel = channel
        self.accepted = False

    @discord.ui.button(label="✅ Принять", style=discord.ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, button: Button):
        """
        Кнопка "Принять" — создаёт сессию дуэли и запускает игру.
        Только opponent может нажать эту кнопку.
        """
        if interaction.user.id != self.opponent.id:
            await interaction.response.send_message("Это не твоя дуэль!", ephemeral=True)
            return

        self.accepted = True
        self.stop()

        # Создаём и регистрируем сессию дуэли для этого канала
        session = DuelSession(self.challenger, self.opponent, self.channel)
        active_duels[self.channel.id] = session

        await interaction.response.edit_message(
            content=(
                f"⚔️ **ДУЭЛЬ НАЧАЛАСЬ!**\n"
                f"{self.challenger.mention} vs {self.opponent.mention}\n\n"
                f"🎯 Команды:\n"
                f"`!shoot` — выстрел (шанс 1/7)\n"
                f"`!aim` — прицелиться (улучшает шанс на 1 ступень, макс 1/3)\n\n"
                f"Первым ходит {self.challenger.mention}!"
            ),
            view=None
        )

    @discord.ui.button(label="❌ Отказать", style=discord.ButtonStyle.danger)
    async def decline(self, interaction: discord.Interaction, button: Button):
        """
        Кнопка "Отказать" — отменяет дуэль и уведомляет об отказе.
        Только opponent может нажать эту кнопку.
        """
        if interaction.user.id != self.opponent.id:
            await interaction.response.send_message("Это не твоя дуэль!", ephemeral=True)
            return

        self.stop()
        await interaction.response.edit_message(
            content=f"❌ {self.opponent.mention} отказался от дуэли.",
            view=None
        )

    async def on_timeout(self):
        """
        Вызывается автоматически если opponent не ответил за 30 секунд.
        Убирает кнопки и сообщает об истечении времени ожидания.
        """
        try:
            await self.message.edit(
                content=f"⏰ {self.opponent.mention} не ответил на вызов. Дуэль отменена.",
                view=None
            )
        except:
            pass


# =========================
# 📩 ОБРАБОТКА СООБЩЕНИЙ
# =========================

@bot.event
async def on_message(message):
    if message.author.bot:
        return

    # Проверяем автоудаление
    channel_id = str(message.channel.id)
    if channel_id in autodel_settings:
        if message.author.id in autodel_settings[channel_id]:
            try:
                await message.delete()
            except:
                pass
            return

    if message.content.startswith(bot.command_prefix):
        await bot.process_commands(message)
        return

    text = message.content.lower()

    # Спец. ответы когда admin реплаит на сообщение бота
    if (message.author.id == MY_ID
            and message.reference
            and message.reference.resolved
            and message.reference.resolved.author == bot.user):
        for keys, answers in for_admin.items():
            for key in keys:
                if contains_phrase(text, key):
                    await message.reply(random.choice(answers))
                    return

    # Выбираем словарь автоответов по ID автора
    if message.author.id == MY_ID:
        current_replies = replies_admin
    elif message.author.id == MY_ID2:
        current_replies = replies_relz
    elif message.author.id == MY_ID3:
        current_replies = replies_aerosix
    else:
        current_replies = auto_replies

    # Проверяем автоответы
    for keys, answers in current_replies.items():
        for key in keys:
            if contains_phrase(text, key):
                await message.reply(random.choice(answers))
                return

    # Проверяем кастомные фильтры
    for word, reply in filters.items():
        if contains_phrase(message.content.lower(), word):
            await message.reply(reply)
            return

    # Проверяем banned_words
    for word in banned_words:
        if contains_phrase(text, word):
            try:
                await message.delete()
            except:
                pass
            await message.channel.send(
                f"{message.author.mention}, сообщение удалено!",
                delete_after=5
            )
            return

    # =========================
    # 😄 СЛУЧАЙНЫЕ РЕАКЦИИ
    # =========================

    RANDOM_REACTION_CHANCE = 20

    reaction_triggers = {
        "нуп": (["💀", "😭"], 2),
        "макра": (["😭", "😱"], 1)
    }

    reacted = False
    for word, (emojis, chance) in reaction_triggers.items():
        if contains_phrase(text, word):
            if random.randint(1, chance) == 1:
                try:
                    await message.add_reaction(random.choice(emojis))
                    reacted = True
                except:
                    pass
            break



    await bot.process_commands(message)

# =========================
# ⚔️ КОМАНДЫ ДУЭЛИ
# =========================

@bot.command()
async def duel(ctx):
    """
    Команда !duel — вызвать игрока на дуэль.

    Использование: ответить на сообщение игрока и написать !duel
    Ограничения:
    - В канале может идти только одна дуэль одновременно
    - Нельзя вызвать самого себя или бота
    - У вызванного игрока есть 30 секунд чтобы принять/отклонить
    """
    # Проверяем нет ли уже активной дуэли в этом канале
    if ctx.channel.id in active_duels:
        return await ctx.send("❌ В этом канале уже идёт дуэль!")

    if not ctx.message.reference:
        return await ctx.send("❌ Ответь на сообщение игрока, которого хочешь вызвать на дуэль!")

    try:
        replied_msg = await ctx.channel.fetch_message(ctx.message.reference.message_id)
    except:
        return await ctx.send("❌ Не могу найти сообщение!")

    opponent = replied_msg.author

    if opponent.bot:
        return await ctx.send("❌ Нельзя вызвать бота на дуэль!")

    if opponent.id == ctx.author.id:
        return await ctx.send("❌ Нельзя вызвать самого себя!")

    # Удаляем сообщение с командой чтобы не засорять чат
    try:
        await ctx.message.delete()
    except:
        pass

    # Создаём и отправляем кнопки принятия/отклонения
    view = DuelAcceptView(ctx.author, opponent, ctx.channel)
    msg = await ctx.send(
        f"⚔️ {ctx.author.mention} вызывает {opponent.mention} на дуэль!\n"
        f"{opponent.mention}, принимаешь вызов?",
        view=view
    )
    # Сохраняем ссылку на сообщение для корректной работы on_timeout
    view.message = msg


@bot.command()
async def shoot(ctx):
    """
    Команда !shoot — выстрел в дуэли.

    Поведение:
    - Работает только при активной дуэли в канале
    - Только участники текущей дуэли могут использовать
    - Нельзя стрелять не в свой ход
    - Шанс попадания = 1/знаменатель (начальный 1/7, улучшается через !aim)
    - После выстрела шанс всегда сбрасывается до 1/7
    - Попадание: дуэль завершается, победитель получает 5-15 монет,
      все сообщения дуэли удаляются кроме финального объявления победы
    - Промах: ход переходит к противнику
    """
    session = active_duels.get(ctx.channel.id)

    # Нет активной дуэли — игнорируем команду
    if not session:
        return

    uid = ctx.author.id

    # Игнорируем если автор не является участником этой дуэли
    if uid not in (session.challenger.id, session.opponent.id):
        return

    # Запоминаем сообщение для последующего удаления
    session.player_messages.append(ctx.message)

    # Проверяем очерёдность хода
    if not session.is_players_turn(uid):
        msg = await ctx.send(f"⏳ {ctx.author.mention}, сейчас не твой ход!")
        session.bot_messages.append(msg)
        return

    other = session.get_other(uid)
    chance_before = session.get_chance_display(uid)
    hit = session.shoot(uid)

    if hit:
        # 🏆 Попадание — завершаем дуэль и выдаём награду
        reward = random.randint(5, 15)
        add_coins(uid, reward)

        # Удаляем все накопленные сообщения дуэли
        for m in session.bot_messages + session.player_messages:
            try:
                await m.delete()
            except:
                pass

        # Удаляем само сообщение !shoot победителя
        try:
            await ctx.message.delete()
        except:
            pass

        # Убираем сессию из активных дуэлей
        del active_duels[ctx.channel.id]

        # Финальное сообщение — не удаляется, остаётся в чате
        await ctx.send(
            f"🏆 **{ctx.author.mention} ПОБЕДИЛ в дуэли!**\n"
            f"💥 Выстрел попал в {other.mention} (шанс был {chance_before})\n"
            f"💰 Награда: **{reward} монет**"
        )
    else:
        # 💨 Промах — передаём ход и уведомляем
        session.switch_turn()
        other_chance = session.get_chance_display(other.id)

        msg = await ctx.send(
            f"💨 {ctx.author.mention} промахнулся! (шанс был {chance_before})\n"
            f"➡️ Ход переходит к {other.mention}"
        )
        session.bot_messages.append(msg)


@bot.command()
async def aim(ctx):
    """
    Команда !aim — прицеливание в дуэли.

    Поведение:
    - Работает только при активной дуэли в канале
    - Только участники текущей дуэли могут использовать
    - Нельзя целиться не в свой ход
    - Улучшает шанс попадания: 1/7 → 1/6 → 1/5 → 1/4 → 1/3
    - Максимальный шанс 1/3 — дальше не улучшается
    - После !aim ход передаётся противнику (прицеливание стоит хода)
    - Если шанс уже максимальный (1/3) — предупреждает и НЕ передаёт ход
    """
    session = active_duels.get(ctx.channel.id)

    # Нет активной дуэли — игнорируем команду
    if not session:
        return

    uid = ctx.author.id

    # Игнорируем если автор не является участником этой дуэли
    if uid not in (session.challenger.id, session.opponent.id):
        return

    # Запоминаем сообщение для последующего удаления
    session.player_messages.append(ctx.message)

    # Проверяем очерёдность хода
    if not session.is_players_turn(uid):
        msg = await ctx.send(f"⏳ {ctx.author.mention}, сейчас не твой ход!")
        session.bot_messages.append(msg)
        return

    current_denom = session.hit_chance[uid]

    # Шанс уже максимальный — предупреждаем, ход не передаём
    if current_denom <= 3:
        msg = await ctx.send(
            f"🎯 {ctx.author.mention}, шанс уже максимальный (1/3)! Стреляй — `!shoot`"
        )
        session.bot_messages.append(msg)
        return

    # Улучшаем шанс и передаём ход противнику
    session.aim(uid)
    new_chance = session.get_chance_display(uid)

    msg = await ctx.send(
        f"🔭 {ctx.author.mention} прицеливается... Шанс попадания: **{new_chance}**\n"
        f"Ход переходит к {session.get_other(uid).mention}"
    )
    session.bot_messages.append(msg)
    session.switch_turn()


# =========================
# 🔇 MUTE / UNMUTE
# =========================

async def ensure_muted_role(guild):
    """
    Гарантирует существование роли "Muted" на сервере.
    Если роль не существует — создаёт её и запрещает
    отправку сообщений и голос во всех каналах.

    :param guild: объект сервера Discord
    :return: объект роли "Muted"
    """
    muted_role = discord.utils.get(guild.roles, name="Muted")
    if not muted_role:
        muted_role = await guild.create_role(name="Muted")
        for channel in guild.channels:
            await channel.set_permissions(muted_role, send_messages=False, speak=False)
    return muted_role


@bot.command()
@commands.has_permissions(manage_roles=True)
async def mute(ctx, member: discord.Member, time: int):
    """
    Команда !mute — замутить участника на указанное время.

    Использование: !mute @участник <минуты>
    - Требует право manage_roles
    - Создаёт роль "Muted" если её нет на сервере
    - По истечении времени мут снимается автоматически

    :param member: участник для мута
    :param time: длительность мута в минутах
    """
    muted_role = await ensure_muted_role(ctx.guild)
    await member.add_roles(muted_role)
    await ctx.send(f"{member.mention} получил мут на {time} минут!")
    await asyncio.sleep(time * 60)
    if muted_role in member.roles:
        await member.remove_roles(muted_role)
        await ctx.send(f"{member.mention} больше не в муте!")


@bot.command()
@commands.has_permissions(manage_roles=True)
async def unmute(ctx, member: discord.Member):
    """
    Команда !unmute — снять мут с участника досрочно.

    Использование: !unmute @участник
    - Требует право manage_roles
    - Если участник не замучен — сообщает об этом

    :param member: участник которого нужно размутить
    """
    muted_role = discord.utils.get(ctx.guild.roles, name="Muted")
    if muted_role in member.roles:
        await member.remove_roles(muted_role)
        await ctx.send(f"{member.mention} размучен!")
    else:
        await ctx.send("Он не в муте")


@mute.error
@unmute.error
async def mute_error(ctx, error):
    """
    Обработчик ошибок для команд !mute и !unmute.
    Отлавливает: недостаточно прав, пропущен аргумент, неверный тип аргумента.
    """
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("Нет прав!")
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send("!mute @юзер время")
    elif isinstance(error, commands.BadArgument):
        await ctx.send("Ошибка в аргументах")


# =========================
# ❌ DELETE
# =========================

@bot.command()
async def delete(ctx):
    """
    Команда !delete — удалить сообщение чужого пользователя.

    Использование: ответить на сообщение и написать !delete
    - Администратор (MY_ID) может использовать бесплатно и неограниченно
    - Остальные должны иметь предмет "delete" (куплен через !buy delete за 200 монет)
    - После использования один предмет "delete" списывается из инвентаря
    - Сообщение с командой тоже автоматически удаляется
    """
    uid = str(ctx.author.id)

    # Для не-администраторов проверяем наличие предмета
    if ctx.author.id != MY_ID:
        if user_items.get(uid, {}).get("delete", 0) <= 0:
            return await ctx.send("❌ У тебя нет delete")
        user_items[uid]["delete"] -= 1

    if not ctx.message.reference:
        return await ctx.send("❌ Ответь на сообщение")

    msg = await ctx.channel.fetch_message(ctx.message.reference.message_id)
    await msg.delete()
    await ctx.message.delete()


@bot.command()
async def dfilter(ctx, *, word: str = None):
    """
    Команда !dfilter — удалить кастомный фильтр.

    Использование: !dfilter <слово>
    - Доступно только MY_ID
    - Удаляет фильтр из словаря filters и сохраняет данные

    :param word: слово-триггер фильтра для удаления
    """
    if ctx.author.id != MY_ID and ctx.author.id != MY_ID2:
        return await ctx.send("❌ У тебя нет доступа к этой команде")

    if not word:
        return await ctx.send("❌ Укажи слово: `!dfilter <слово>`")

    word = word.lower().strip()

    if word not in filters:
        return await ctx.send(f"❌ Фильтр `{word}` не найден")

    del filters[word]
    save_data()
    await ctx.send(f"✅ Фильтр `{word}` удалён")

@bot.command()
async def filter(ctx):
    """
    Команда !filter — показать список всех активных фильтров.
    Доступно только MY_ID и MY_ID2.
    """
    if ctx.author.id != MY_ID and ctx.author.id != MY_ID2:
        return await ctx.send("❌ У тебя нет доступа к этой команде")

    if not filters:
        return await ctx.send("❌ Список фильтров пуст")

    text = "📋 **Список фильтров:**\n"
    for word, reply in filters.items():
        text += f"`{word}` — {reply}\n"

    await ctx.send(text)

@bot.command()
async def suck(ctx):
    """
    Команда !suck — применить "действие" к другому игроку.

    Использование: ответить на сообщение игрока и написать !suck
    - Нельзя применить к MY_ID (администратору) и MY_ID4
      (исключение: сам MY_ID может применить к MY_ID4)
    - Нельзя применить к самому себе
    - Случайно выбирается одна фраза из action_phrases
    - Сообщение с командой удаляется
    """
    try:
        await ctx.message.delete()
    except:
        pass

    if not ctx.message.reference or not ctx.message.reference.resolved:
        await ctx.send("Ответь на сообщение пользователя!")
        return

    replied_msg = ctx.message.reference.resolved
    target_user = replied_msg.author
    author_user = ctx.author

    # Защищённые пользователи — нельзя применить команду
    restricted_ids = [MY_ID, MY_ID4]
    if target_user.id in restricted_ids and not (
            author_user.id == MY_ID and target_user.id == MY_ID4
    ):
        await ctx.send(f"{author_user.mention}, так нельзя!")
        return

    if target_user.id == author_user.id:
        await ctx.send(f"{author_user.mention}, нельзя отправить привет самому себе!")
        return

    phrase = random.choice(action_phrases)
    await ctx.send(f"{author_user.mention} *{phrase}* участнику {target_user.mention}")


# =========================
# ⚡ SLASH-КОМАНДЫ
# =========================

@bot.tree.command(name="add_delete", description="Добавляет слово/фразы в banned_words")
@app_commands.describe(words="Слова или фразы через запятую")
async def add_delete(interaction: discord.Interaction, words: str):
    """
    Слэш-команда /add_delete — добавить слова/фразы в список banned_words.

    Использование: /add_delete слово1, слово2, несколько слов
    - Доступно только MY_ID и MY_ID2
    - Слова разделяются запятой, приводятся к нижнему регистру
    - Ответ виден только вызвавшему (ephemeral=True)

    :param words: строка со словами или фразами через запятую
    """
    if interaction.user.id != MY_ID and interaction.user.id != MY_ID2:
        await interaction.response.send_message("У тебя нет прав!", ephemeral=True)
        return

    new_words = [w.strip().lower() for w in words.split(",") if w.strip()]
    banned_words.extend(new_words)
    await interaction.response.send_message(
        f"Добавлены слова/фразы для автоудаления: {', '.join(new_words)}",
        ephemeral=True
    )


# =========================
# 🧹 ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# =========================

async def delete_later(message, delay=3):
    """
    Удаляет сообщение через заданное количество секунд.
    Используется для временных уведомлений которые нужно убрать.

    :param message: объект сообщения Discord для удаления
    :param delay: задержка в секундах перед удалением (по умолчанию 3)
    """
    await asyncio.sleep(delay)
    try:
        await message.delete()
    except:
        pass


# =========================
# 💰 ПЕРЕОПРЕДЕЛЕНИЕ ВСПОМОГАТЕЛЬНЫХ ФУНКЦИЙ
# =========================
# Эти версии работают через глобальный словарь coins (не SQLite).
# Используются в командах: dice, top, give, bal, buy.

def get_coins(uid):
    """
    Возвращает количество монет из глобального словаря coins.
    (Переопределяет SQLite-версию выше для команд экономики.)

    :param uid: ID пользователя (строка или число)
    :return: количество монет (int), 0 если пользователь не найден
    """
    return coins.get(str(uid), 0)


def add_coins(uid, amount):
    """
    Добавляет монеты в глобальный словарь coins и сохраняет в файл.
    Поддерживает отрицательные значения для списания монет.
    (Переопределяет SQLite-версию выше для команд экономики.)

    :param uid: ID пользователя (строка или число)
    :param amount: количество монет (отрицательное — списать)
    """
    uid = str(uid)
    coins[uid] = get_coins(uid) + amount
    save_data()


def add_item(uid, item):
    """
    Добавляет предмет в инвентарь пользователя и сохраняет данные.
    (Переопределяет версию выше.)

    :param uid: ID пользователя (строка или число)
    :param item: название предмета
    """
    uid = str(uid)
    inventory.setdefault(uid, [])
    inventory[uid].append(item)
    save_data()


# =========================
# 🎲 ИГРОВЫЕ КОМАНДЫ
# =========================

@bot.command()
async def dice(ctx):
    """
    Команда !dice — бросить два кубика и получить монеты.

    Бросает два кубика d6, суммирует результат.
    Начисляет монеты равные сумме кубиков (от 2 до 12).
    """
    user = ctx.author
    d1 = random.randint(1, 6)
    d2 = random.randint(1, 6)
    total = d1 + d2
    add_coins(user.id, total)

    await ctx.send(
        f"🎲 {user.mention} кинул кубики!\n"
        f":one:🎲 Кубик 1: {d1}\n"
        f":two:🎲 Кубик 2: {d2}\n"
        f"Сумма: {total}\n"
        f"💰 Получено монет: {total}"
    )


@bot.command()
async def top(ctx):
    """
    Команда !top — показать таблицу лидеров по монетам.

    Отображает топ-10 игроков отсортированных по убыванию монет.
    Показывает упоминание если участник на сервере, иначе его ID.
    """
    if not coins:
        await ctx.send("Нет данных о монетах")
        return

    sorted_coins = sorted(coins.items(), key=lambda x: x[1], reverse=True)
    text = "🏆 Топ игроков:\n"

    for i, (user_id, amount) in enumerate(sorted_coins[:10], start=1):
        user = ctx.guild.get_member(int(user_id))
        name = user.mention if user else f"ID {user_id}"
        text += f"{i}. {name} — {amount} 💰\n"

    await ctx.send(text)


@bot.command()
async def give(ctx, amount: int):
    """
    Команда !give — выдать монеты другому игроку (только для администратора).

    Использование: ответить на сообщение игрока и написать !give <количество>
    - Доступно только MY_ID
    - Нельзя выдать монеты боту
    - Нужно отвечать на сообщение получателя

    :param amount: количество монет для выдачи
    """
    if ctx.author.id != MY_ID:
        return await ctx.send("❌ У тебя нет доступа к этой команде")

    if not ctx.message.reference:
        return await ctx.send("❌ Используй команду, ответив на сообщение игрока")

    msg = await ctx.channel.fetch_message(ctx.message.reference.message_id)
    target = msg.author

    if target.bot:
        return await ctx.send("❌ Нельзя выдавать монеты боту")

    uid = str(target.id)
    coins[uid] = get_coins(target.id) + amount
    save_data()

    await ctx.send(f"💰 {ctx.author.mention} выдал {amount} монет игроку {target.mention}")


@bot.command()
async def bal(ctx):
    """
    Команда !bal — показать свой баланс монет.

    Отображает текущее количество монет у вызвавшего команду.
    """
    await ctx.send(f"{ctx.author.mention} 💰 {get_coins(ctx.author.id)}")


@bot.command()
async def shop(ctx):
    text = (
        "🛒 Магазин:\n"
        "filter — 250 💰\n"
        "banword — 1000 💰\n"
        "delete — 200 💰\n"
        "remove banword — 1500 💰\n\n"
        "📌 Использование (слэш-команда):\n"
        "/buy filter слово ответ\n"
        "/buy banword слово или фраза\n"
        "/buy delete\n"
        "/buy remove banword слово или фраза"
    )
    await ctx.send(text)


@bot.tree.command(name="buy", description="Купить предмет в магазине")
@app_commands.describe(
    item="Предмет: filter / banword / delete / remove banword",
    word="Для filter и banword: слово или фраза-триггер",
    answer="Только для filter: ответ бота на триггер"
)
async def buy(ctx: discord.Interaction, item: str, word: str = "", answer: str = ""):
    uid = str(ctx.user.id)
    item = item.lower().strip()

    if item not in shop_items:
        return await ctx.response.send_message("❌ Нет такого предмета. Используй !shop чтобы увидеть список.", ephemeral=True)

    price = shop_items[item]

    if get_coins(ctx.user.id) < price:
        return await ctx.response.send_message(f"❌ Недостаточно монет. Нужно {price} 💰, у тебя {get_coins(ctx.user.id)} 💰", ephemeral=True)

    if item == "filter":
        if not word or not answer:
            return await ctx.response.send_message("❌ Укажи оба поля: `word` — триггер, `answer` — ответ бота", ephemeral=True)
        filters[word.lower()] = answer
        add_coins(ctx.user.id, -price)
        save_data()
        await ctx.response.send_message(f"✅ Фильтр добавлен: `{word.lower()}` → `{answer}`", ephemeral=True)

    elif item == "banword":
        if not word:
            return await ctx.response.send_message("❌ Укажи слово или фразу в поле `word`", ephemeral=True)
        w = word.lower()
        if w in banned_words:
            return await ctx.response.send_message("❌ Это слово уже в списке", ephemeral=True)
        banned_words.append(w)
        add_coins(ctx.user.id, -price)
        save_data()
        await ctx.response.send_message(f"🚫 Слово добавлено в бан-лист: `{w}`", ephemeral=True)

    elif item == "delete":
        user_items.setdefault(uid, {})
        user_items[uid]["delete"] = user_items[uid].get("delete", 0) + 1
        add_coins(ctx.user.id, -price)
        save_data()
        await ctx.response.send_message("🗑️ Куплен 1x `delete`. Используй: ответь на сообщение → `!delete`", ephemeral=True)

    elif item == "remove banword":
        if not word:
            return await ctx.response.send_message("❌ Укажи слово или фразу в поле `word`", ephemeral=True)
        w = word.lower()
        if w not in banned_words:
            return await ctx.response.send_message(f"❌ Слова `{w}` нет в бан-листе", ephemeral=True)
        banned_words.remove(w)
        add_coins(ctx.user.id, -price)
        save_data()
        await ctx.response.send_message(f"✅ Слово `{w}` удалено из бан-листа", ephemeral=True)


# Глобальная переменная для loop
loop_music = False

@bot.command()
async def loop(ctx):
    """Команда !loop — включить/выключить повтор трека"""
    global loop_music

    loop_music = not loop_music
    status = "✅ Включён" if loop_music else "❌ Выключен"
    await ctx.send(f"🔁 Loop {status}")

# Словарь музыки: название -> ссылка на YouTube
music_list = {
    "релз": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "friesenjung": "https://soundcloud.com/krsst/joost-ski-aggu-otto-waalkes-friesenjung",
    "секз": "https://soundcloud.com/lisseleyaa/sex-drugs-etc",
    "сперма": "https://soundcloud.com/eakv5wvm5tnb/bendy-and-the-sperm-machine",
    "азгор": "https://soundcloud.com/dimfima/polnaya-versiya-azgor-zadavil"
    # добавляй свои треки сюда:
    # "название": "ссылка на youtube",
}



# Текущий играющий трек
current_track = {"name": None, "url": None}



YDL_OPTIONS = {
    "format": "bestaudio",
    "quiet": True,
    "noplaylist": True,
}

FFMPEG_OPTIONS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}

def get_audio_url(youtube_url):
    """Получает прямую ссылку на аудио через yt-dlp без скачивания"""
    with yt_dlp.YoutubeDL(YDL_OPTIONS) as ydl:
        info = ydl.extract_info(youtube_url, download=False)
        for f in info["formats"]:
            if f.get("acodec") != "none" and f.get("vcodec") == "none":
                return f["url"]
        return info["url"]


@bot.command()
async def music(ctx, *, name: str = None):
    global current_track, loop_music

    if not name:
        track_list = "\n".join(f"• `{k}`" for k in music_list.keys())
        return await ctx.send(
            f"🎵 Доступные треки:\n{track_list}\n\n"
            f"Использование: `!music <название>`"
        )

    name = name.lower().strip()

    if name not in music_list:
        track_list = "\n".join(f"• `{k}`" for k in music_list.keys())
        return await ctx.send(f"❌ Трек `{name}` не найден. Доступные треки:\n{track_list}")

    if not ctx.author.voice:
        return await ctx.send("❌ Ты должен быть в голосовом канале!")

    voice_channel = ctx.author.voice.channel
    voice_client = ctx.guild.voice_client

    if voice_client and voice_client.is_connected():
        await voice_client.move_to(voice_channel)
    else:
        voice_client = await voice_channel.connect()

    if voice_client.is_playing():
        voice_client.stop()

    msg = await ctx.send(f"⏳ Загружаю трек `{name}`...")

    try:
        loop = asyncio.get_event_loop()
        audio_url = await loop.run_in_executor(None, get_audio_url, music_list[name])

        current_track["name"] = name
        current_track["url"] = audio_url

        def play_next(error):
            if error:
                print(f"Ошибка воспроизведения: {error}")
            if loop_music and current_track["url"] and voice_client.is_connected():
                try:
                    new_source = discord.FFmpegPCMAudio(current_track["url"], **FFMPEG_OPTIONS)
                    voice_client.play(new_source, after=play_next)
                except Exception as e:
                    print(f"Ошибка loop: {e}")

        source = discord.FFmpegPCMAudio(audio_url, **FFMPEG_OPTIONS)
        voice_client.play(source, after=play_next)

        loop_status = " 🔁" if loop_music else ""
        await msg.edit(content=f"🎵 Играет: **{name}**{loop_status}")

    except Exception as e:
        await msg.edit(content=f"❌ Ошибка при загрузке трека: {e}")


@bot.command()
async def stop(ctx):
    """Команда !stop — остановить музыку и выйти из канала"""
    global current_track

    voice_client = ctx.guild.voice_client

    if not voice_client or not voice_client.is_connected():
        return await ctx.send("❌ Бот не в голосовом канале!")

    current_track = {"name": None, "url": None}
    await voice_client.disconnect()
    await ctx.send("⏹️ Музыка остановлена")


@bot.command()
async def pause(ctx):
    """Команда !pause — поставить музыку на паузу"""
    voice_client = ctx.guild.voice_client

    if not voice_client or not voice_client.is_playing():
        return await ctx.send("❌ Сейчас ничего не играет!")

    voice_client.pause()
    await ctx.send("⏸️ Музыка на паузе. Напиши `!resume` чтобы продолжить")


@bot.command()
async def resume(ctx):
    """Команда !resume — продолжить музыку после паузы"""
    voice_client = ctx.guild.voice_client

    if not voice_client or not voice_client.is_paused():
        return await ctx.send("❌ Музыка не на паузе!")

    voice_client.resume()
    await ctx.send("▶️ Музыка продолжается!")


@bot.command()
async def restart(ctx):
    global current_track, loop_music

    voice_client = ctx.guild.voice_client

    if not voice_client or not voice_client.is_connected():
        return await ctx.send("❌ Бот не в голосовом канале!")

    if not current_track["url"]:
        return await ctx.send("❌ Нет трека для перезапуска!")

    voice_client.stop()
    msg = await ctx.send("🔄 Перезапускаю трек...")

    try:
        def play_next(error):
            if error:
                print(f"Ошибка воспроизведения: {error}")
            if loop_music and current_track["url"] and voice_client.is_connected():
                try:
                    new_source = discord.FFmpegPCMAudio(current_track["url"], **FFMPEG_OPTIONS)
                    voice_client.play(new_source, after=play_next)
                except Exception as e:
                    print(f"Ошибка loop: {e}")

        source = discord.FFmpegPCMAudio(current_track["url"], **FFMPEG_OPTIONS)
        voice_client.play(source, after=play_next)

        loop_status = " 🔁" if loop_music else ""
        await msg.edit(content=f"🔄 Трек **{current_track['name']}** перезапущен!{loop_status}")

    except Exception as e:
        await msg.edit(content=f"❌ Ошибка: {e}")


@bot.command()
async def nowplaying(ctx):
    """Команда !nowplaying — показать что сейчас играет"""
    voice_client = ctx.guild.voice_client

    if not voice_client or not voice_client.is_connected():
        return await ctx.send("❌ Бот не в голосовом канале!")

    if not current_track["name"]:
        return await ctx.send("❌ Сейчас ничего не играет!")

    status = "▶️ Играет" if voice_client.is_playing() else "⏸️ На паузе"
    await ctx.send(f"{status}: **{current_track['name']}**")

@bot.tree.command(name="add_music", description="Добавить трек в список музыки")
@app_commands.describe(
    name="Название трека",
    url="Ссылка на YouTube или SoundCloud"
)
async def add_music(interaction: discord.Interaction, name: str, url: str):

    name = name.lower().strip()

    if name in music_list:
        return await interaction.response.send_message(
            f"❌ Трек `{name}` уже существует!", ephemeral=True
        )

    if not url.startswith("https://"):
        return await interaction.response.send_message(
            "❌ Ссылка должна начинаться с https://", ephemeral=True
        )

    music_list[name] = url
    save_data()  # ← сохраняем в файл
    await interaction.response.send_message(
        f"✅ Трек добавлен!\n🎵 Название: `{name}`\n🔗 URL: {url}",
        ephemeral=True
    )

# Глобальная переменная плейлистов
playlists = {}

# Текущая очередь плейлиста
playlist_queue = []
playlist_current_index = 0


@bot.tree.command(name="add_playlist", description="Создать плейлист или добавить треки в существующий")
@app_commands.describe(
    name="Название плейлиста",
    track1="Название трека 1",
    track2="Название трека 2",
    track3="Название трека 3",
    track4="Название трека 4",
    track5="Название трека 5",
    track6="Название трека 6",
    track7="Название трека 7",
    track8="Название трека 8",
    track9="Название трека 9",
    track10="Название трека 10",
)
async def add_playlist(
    interaction: discord.Interaction,
    name: str,
    track1: str, track2: str = None, track3: str = None,
    track4: str = None, track5: str = None, track6: str = None,
    track7: str = None, track8: str = None, track9: str = None,
    track10: str = None
):
    if interaction.user.id != MY_ID:
        return await interaction.response.send_message("❌ У тебя нет доступа!", ephemeral=True)

    name = name.lower().strip()

    # Собираем все треки
    tracks = [t.lower().strip() for t in [track1, track2, track3, track4, track5, track6, track7, track8, track9, track10] if t]

    # Проверяем что все треки есть в music_list
    not_found = [t for t in tracks if t not in music_list]
    if not_found:
        return await interaction.response.send_message(
            f"❌ Треки не найдены в music_list: {', '.join(f'`{t}`' for t in not_found)}\n"
            f"Сначала добавь их через `/add_music`",
            ephemeral=True
        )

    # Если плейлист уже существует — добавляем треки
    if name in playlists:
        playlists[name].extend(tracks)
        save_data()
        return await interaction.response.send_message(
            f"✅ В плейлист `{name}` добавлено **{len(tracks)}** треков!\n"
            f"📋 Всего треков: **{len(playlists[name])}**\n"
            f"🎵 Добавлены: {', '.join(f'`{t}`' for t in tracks)}",
            ephemeral=True
        )

    # Создаём новый плейлист
    playlists[name] = tracks
    save_data()
    await interaction.response.send_message(
        f"✅ Плейлист `{name}` создан!\n"
        f"🎵 Треки: {', '.join(f'`{t}`' for t in tracks)}",
        ephemeral=True
    )


@bot.command()
async def playlist(ctx, *, name: str = None):
    global playlist_queue, playlist_current_index, current_track

    if not name:
        if not playlists:
            return await ctx.send("❌ Нет плейлистов!")
        playlist_list = "\n".join(
            f"• `{k}` — {len(v)} треков: {', '.join(f'`{t}`' for t in v)}"
            for k, v in playlists.items()
        )
        return await ctx.send(f"📋 Плейлисты:\n{playlist_list}\n\nИспользование: `!playlist <название>`")

    name = name.lower().strip()

    if name not in playlists:
        return await ctx.send(f"❌ Плейлист `{name}` не найден!")

    if not ctx.author.voice:
        return await ctx.send("❌ Ты должен быть в голосовом канале!")

    voice_channel = ctx.author.voice.channel
    voice_client = ctx.guild.voice_client

    if voice_client and voice_client.is_connected():
        await voice_client.move_to(voice_channel)
    else:
        voice_client = await voice_channel.connect()

    if voice_client.is_playing():
        voice_client.stop()

    playlist_queue = playlists[name].copy()
    playlist_current_index = 0

    msg = await ctx.send(f"📋 Запускаю плейлист **{name}** ({len(playlist_queue)} треков)...")

    async def play_next_in_playlist(index):
        global playlist_current_index

        if index >= len(playlist_queue):
            playlist_current_index = 0
            await ctx.send("✅ Плейлист закончился!")
            return

        track_name = playlist_queue[index]
        playlist_current_index = index

        # Берём URL из music_list по названию
        if track_name not in music_list:
            await ctx.send(f"❌ Трек `{track_name}` не найден в music_list, пропускаю...")
            await play_next_in_playlist(index + 1)
            return

        try:
            loop = asyncio.get_event_loop()
            audio_url = await loop.run_in_executor(None, get_audio_url, music_list[track_name])

            current_track["name"] = track_name
            current_track["url"] = audio_url

            def after_play(error):
                if error:
                    print(f"Ошибка: {error}")
                asyncio.run_coroutine_threadsafe(
                    play_next_in_playlist(index + 1),
                    bot.loop
                )

            source = discord.FFmpegPCMAudio(audio_url, **FFMPEG_OPTIONS)
            voice_client.play(source, after=after_play)
            await ctx.send(f"🎵 **{index + 1}/{len(playlist_queue)}**: **{track_name}**")

        except Exception as e:
            await ctx.send(f"❌ Ошибка трека `{track_name}`: {e}, пропускаю...")
            await play_next_in_playlist(index + 1)

    await play_next_in_playlist(0)
    await msg.delete()

# Глобальная переменная
autodel_settings = {}  # {channel_id: [user_id1, user_id2]}

@bot.tree.command(name="autodel", description="Автоматически удалять сообщения участника в канале")
@app_commands.describe(
    channel="Канал где удалять сообщения",
    member="Участник чьи сообщения удалять"
)
async def autodel(interaction: discord.Interaction, channel: discord.TextChannel, member: discord.Member):
    if interaction.user.id != MY_ID:
        return await interaction.response.send_message("❌ У тебя нет доступа!", ephemeral=True)

    channel_id = str(channel.id)
    user_id = member.id

    if channel_id not in autodel_settings:
        autodel_settings[channel_id] = []

    # Toggle — если уже есть убираем
    if user_id in autodel_settings[channel_id]:
        autodel_settings[channel_id].remove(user_id)

        # Если канал пустой — удаляем из словаря
        if not autodel_settings[channel_id]:
            del autodel_settings[channel_id]

        save_data()
        return await interaction.response.send_message(
            f"✅ Автоудаление для {member.mention} в {channel.mention} **выключено**",
            ephemeral=True
        )

    autodel_settings[channel_id].append(user_id)
    save_data()
    await interaction.response.send_message(
        f"✅ Автоудаление для {member.mention} в {channel.mention} **включено**",
        ephemeral=True
    )


@bot.tree.command(name="autodel_list", description="Список участников с автоудалением")
async def autodel_list(interaction: discord.Interaction):
    if interaction.user.id != MY_ID:
        return await interaction.response.send_message("❌ У тебя нет доступа!", ephemeral=True)

    if not autodel_settings:
        return await interaction.response.send_message("❌ Список пуст!", ephemeral=True)

    text = "🗑️ Автоудаление:\n"
    for channel_id, user_ids in autodel_settings.items():
        channel = bot.get_channel(int(channel_id))
        channel_name = channel.mention if channel else f"Канал ID {channel_id}"
        text += f"\n📌 {channel_name}:\n"
        for uid in user_ids:
            text += f"  • <@{uid}>\n"

    await interaction.response.send_message(text, ephemeral=True)


@bot.tree.command(name="autodel_clear", description="Очистить всё автоудаление в канале")
@app_commands.describe(channel="Канал для очистки")
async def autodel_clear(interaction: discord.Interaction, channel: discord.TextChannel):
    if interaction.user.id != MY_ID:
        return await interaction.response.send_message("❌ У тебя нет доступа!", ephemeral=True)

    channel_id = str(channel.id)

    if channel_id not in autodel_settings or not autodel_settings[channel_id]:
        return await interaction.response.send_message(
            f"❌ В {channel.mention} нет автоудалений!", ephemeral=True
        )

    del autodel_settings[channel_id]
    save_data()
    await interaction.response.send_message(
        f"✅ Автоудаление в {channel.mention} полностью очищено!", ephemeral=True
    )

# =========================
# 🚀 ЗАПУСК БОТА
# =========================

@bot.event
async def on_ready():
    load_data()
    await bot.tree.sync()  # ← добавь эту строку
    print(f"Bot ready: {bot.user}")


bot.run(os.environ['DISCORD_TOKEN'])
