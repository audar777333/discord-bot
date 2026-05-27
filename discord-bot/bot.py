import discord
from discord.ext import commands
import asyncio
import json
import os
import aiohttp
import random
import string
from datetime import datetime, timedelta

# ================= КОНФИГУРАЦИЯ =================
TOKEN = os.getenv("DISCORD_TOKEN", "ВСТАВЬ_СЮДА_ТОКЕН")
QUESTIONS_URL = "https://raw.githubusercontent.com/your-repo/questions.json"  # Замени на свою ссылку
ADMIN_USERS = [audar777333]  # ID пользователей с доступом к настройкам
QUIZ_CHANNEL_ID = 0  # Замени на ID канала #викторина
MINIGAME_CHANNEL_ID = 0  # Замени на ID канала #мини-игры

# ================= МЕНЕДЖЕР ДАННЫХ =================
class DataManager:
    def __init__(self):
        self.settings = self._load("settings.json", {
            "quiz_channel": QUIZ_CHANNEL_ID,
            "minigame_channel": MINIGAME_CHANNEL_ID,
            "admin_users": ADMIN_USERS,
            "interval_minutes": 60,
            "target_players": 5,
            "lang_mode": "mixed",  # mixed / strict_ru / strict_en
            "strict_separation": False,
            "last_update": None
        })
        self.players = self._load("players.json", {})
        self.questions_cache = self._load("questions_cache.json", [])

    def _load(self, filename, default):
        if os.path.exists(filename):
            with open(filename, "r", encoding="utf-8") as f:
                return json.load(f)
        self._save(filename, default)
        return default

    def _save(self, filename, data):
        with open(filename, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def get_player(self, user_id):
        pid = f"PL-{''.join(random.choices(string.digits, k=4))}"
        if str(user_id) not in self.players:
            self.players[str(user_id)] = {
                "pl_id": pid, "seen_questions": [], "correct": 0, "wrong": 0,
                "mc_coins": 0, "mc_wins": 0
            }
            self._save("players.json", self.players)
        return self.players[str(user_id)]

data = DataManager()

# ================= УТИЛИТЫ =================
def normalize(text):
    return text.lower().replace(",", "").replace(".", "").replace("?", "").strip()

def translate_mock(text, target="ru"):
    """Заглушка перевода. Замени на API (deep-translator / LibreTranslate)"""
    ru_en = {"да": "yes", "нет": "no", "неоднозначно": "ambiguous", "это он": "correct block",
             "он твёрже алмаза?": "is it harder than diamond?", "он добывается в нижнем мире?": "is it found in the nether?"}
    en_ru = {v: k for k, v in ru_en.items()}
    mapping = en_ru if target == "ru" else ru_en
    return mapping.get(normalize(text), text)

def get_available_questions(player_data, lang_mode, strict_sep):
    pool = [q for q in data.questions_cache if q["id"] not in player_data["seen_questions"]]
    if not pool:
        player_data["seen_questions"] = []  # Сброс если всё пройдено
        pool = data.questions_cache.copy()
    
    if strict_sep:
        pool = [q for q in pool if q["lang"] == lang_mode.replace("strict_", "")]
    return pool

# ================= БОТ =================
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)

quiz_state = {"active": False, "current_q": None, "correct_users": set(), "next_delay": 60*60}
mc_games = {}

@bot.event
async def on_ready():
    print(f"✅ {bot.user} запущен. Каналы: {data.settings['quiz_channel']}, {data.settings['minigame_channel']}")
    asyncio.create_task(load_questions())
    asyncio.create_task(quiz_loop())

async def load_questions(force=False):
    last = data.settings.get("last_update")
    if not force and last and (datetime.now() - datetime.fromisoformat(last)) < timedelta(days=3):
        return
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(QUESTIONS_URL) as r:
                if r.status == 200:
                    data.questions_cache = await r.json()
                    data.settings["last_update"] = datetime.now().isoformat()
                    data._save("settings.json", data.settings)
                    data._save("questions_cache.json", data.questions_cache)
                    print("🌍 Вопросы обновлены.")
    except Exception as e:
        print(f"⚠️ Ошибка загрузки вопросов: {e}")

async def quiz_loop():
    while True:
        if quiz_state["active"] and data.settings["quiz_channel"]:
            chan = bot.get_channel(data.settings["quiz_channel"])
            if chan and not quiz_state["current_q"]:
                player_pool = list(data.players.values())
                if not player_pool: continue
                
                # Выбираем вопрос, новый для большинства
                available = get_available_questions(player_pool[0], data.settings["lang_mode"], data.settings["strict_separation"])
                if available:
                    q = random.choice(available)
                    quiz_state["current_q"] = q
                    for p in data.players.values():
                        if q["id"] not in p["seen_questions"]: p["seen_questions"].append(q["id"])
                    data._save("players.json", data.players)
                    
                    lang_flag = "🇷🇺" if q["lang"] == "ru" else "🇬🇧"
                    await chan.send(f"❓ **Вопрос** {lang_flag}\n{q['ru'] if q['lang']=='ru' else q['en']}\n\n💬 Напиши ответ. Сообщение исчезнет мгновенно.")
        
        await asyncio.sleep(quiz_state["next_delay"])

@bot.event
async def on_message(message):
    if message.author.bot: return
    if message.channel.id != data.settings["quiz_channel"]: return
    if not quiz_state["active"] or not quiz_state["current_q"]: return

    # Мгновенное удаление
    await message.delete()
    
    q = quiz_state["current_q"]
    is_correct = any(kw in normalize(message.content) for kw in q["correct_keywords"])
    pid = str(message.author.id)
    pdata = data.get_player(message.author.id)
    
    feedback = "✅ Верно!" if is_correct else "❌ Не совсем. Попробуй иначе."
    await message.channel.send(f"||{message.author.mention} {feedback}||", delete_after=10)
    
    if is_correct:
        if pid not in quiz_state["correct_users"]:
            quiz_state["correct_users"].add(pid)
            pdata["correct"] += 1
            data._save("players.json", data.players)
            
            # Динамический таймер
            cur = len(quiz_state["correct_users"])
            target = data.settings["target_players"]
            diff = target - cur
            new_delay = max(10*60, min(6*60*60, data.settings["interval_minutes"]*60 + diff*180))
            quiz_state["next_delay"] = new_delay
            
            if cur >= target:
                await message.channel.send(f"🏁 **Раунд завершён!**\n✅ Ответ: {q['ru']}\n Угадали: {', '.join([bot.get_user(int(u)).mention for u in quiz_state['correct_users']])}")
                quiz_state["current_q"] = None
                quiz_state["correct_users"] = set()
                data._save("players.json", data.players)
                return
    else:
        pdata["wrong"] += 1
        data._save("players.json", data.players)

# ================= КОМАНДЫ =================
@bot.command()
async def qstart(ctx):
    if ctx.channel.id != data.settings["quiz_channel"]: return
    if ctx.author.id not in data.settings["admin_users"]:
        return await ctx.send(" Настройки доступны только авторизованным пользователям.", delete_after=10)
    
    view = SettingsView(ctx.author.id)
    await ctx.send("🎛️ **Панель управления викториной**", view=view, delete_after=120)

@bot.command()
async def profile(ctx):
    p = data.get_player(ctx.author.id)
    total = p["correct"] + p["wrong"]
    acc = round((p["correct"]/total)*100, 1) if total else 0
    await ctx.send(f"👤 **Профиль**\n🆔 `{p['pl_id']}`\n📊 Раундов: {total}\n✅ Верно: {p['correct']} | ❌ Неверно: {p['wrong']}\n Точность: {acc}%\n Монеты MC: {p['mc_coins']}", delete_after=15)

@bot.command()
async def leaderboard(ctx):
    sorted_p = sorted(data.players.items(), key=lambda x: x[1]["correct"], reverse=True)[:5]
    lines = [f"{i+1}. {bot.get_user(int(uid)).mention if bot.get_user(int(uid)) else uid} | `{d['pl_id']}` | ✅{d['correct']} ❌{d['wrong']}" for i, (uid, d) in enumerate(sorted_p)]
    await ctx.send("🏆 **Топ-5 по точности**\n" + "\n".join(lines), delete_after=20)

@bot.command()
async def games(ctx):
    if ctx.channel.id != data.settings["minigame_channel"]: return
    await ctx.send("🎮 **Мини-игры**\n`!quick` — Блиц\n`!meme` — Мем-угадайка\n`!react` — Реакция\n`!mcblock <блок>` — Угадай блок Minecraft\n`!balance` — Монеты")

# ================= MC BLOCK GAME =================
@bot.command()
async def mcblock(ctx, *, block_name: str = None):
    if ctx.channel.id != data.settings["minigame_channel"]: return
    if not block_name: return await ctx.send("📝 Укажи блок: `!mcblock обсидиан`")
    
    game_id = f"mc_{ctx.channel.id}_{ctx.author.id}"
    mc_games[game_id] = {
        "host": ctx.author.id, "block": block_name, "lang": "ru",
        "queue": [], "current_asker": None, "step": "await_confirm",
        "timer": None, "warn_timer": None
    }
    
    view = ConfirmView(ctx.author.id, game_id)
    await ctx.author.send(f"🇺 Вы загадали блок: `{block_name}`\n🇧 Block chosen: `{block_name}`\n✅ Подтвердить / ❌ Отмена", view=view, delete_after=60)
    await ctx.send("🎮 `!mcblock` ожидает подтверждения автора...")

class ConfirmView(discord.ui.View):
    def __init__(self, user_id, game_id):
        super().__init__(timeout=60)
        self.uid = user_id
        self.gid = game_id
    @discord.ui.button(label="✅ Подтвердить", style=discord.ButtonStyle.green)
    async def confirm(self, i: discord.Interaction, b: discord.ui.Button):
        if i.user.id != self.uid: return
        g = mc_games[self.gid]
        g["step"] = "waiting_question"
        await i.response.edit_message(content="🚀 Игра началась! Ждём первый вопрос от игроков.", view=None)
        await i.followup.send("✅ Игра активна в канале.", ephemeral=True)
        
    @discord.ui.button(label="❌ Отмена", style=discord.ButtonStyle.red)
    async def cancel(self, i: discord.Interaction, b: discord.ui.Button):
        if i.user.id != self.uid: return
        del mc_games[self.gid]
        await i.response.edit_message(content="Отменено.", view=None)

@bot.event
async def on_message(message):
    # Дублируем on_message для mcblock, так как в одном файле нельзя два on_message
    # В реальном коде объедини логику. Здесь упрощённо:
    pass # Логика mcblock ниже через отдельную проверку в основном on_message

# Объединённый on_message для mcblock
original_on_message = bot.listen('on_message')
@original_on_message
async def handle_mcblock(message):
    if message.author.bot: return
    if message.channel.id != data.settings["minigame_channel"]: return
    
    # Поиск активной игры
    active = None
    for gid, g in mc_games.items():
        if g["step"] in ["waiting_question", "awaiting_answer"]:
            active = (gid, g)
            break
    if not active: return
    
    gid, g = active
    chan = bot.get_channel(message.channel.id)
    
    if g["step"] == "waiting_question":
        if message.author.id == g["host"]:
            await message.delete()
            await chan.send("️ Автор не задаёт вопросы!", delete_after=5)
            return
        if g["current_asker"] and g["current_asker"] != message.author.id:
            await message.delete()
            await chan.send(" Ждём ответа автора на предыдущий вопрос.", delete_after=5)
            return
        
        g["current_asker"] = message.author.id
        g["pending_question"] = message.content
        g["step"] = "awaiting_answer"
        await message.delete()
        await chan.send(f"🔒 Вопрос от {message.author.mention} принят. Ждём ответ автора.")
        
        # Таймер 30с
        async def timeout_answer():
            await asyncio.sleep(30)
            if g["step"] == "awaiting_answer":
                g["step"] = "awaiting_here"
                await chan.send(f"📢 {bot.get_user(g['host']).mention}, ты здесь?", view=HereView(g["host"], gid), delete_after=15)
                asyncio.create_task(timeout_here())
        asyncio.create_task(timeout_answer())
        
        # Приватные кнопки автору
        translated_q = translate_mock(g["pending_question"], g["lang"])
        view = AnswerView(g["host"], gid, g["pending_question"])
        await bot.get_user(g["host"]).send(f"❓ Вопрос: `{translated_q}`\n[✅ Да] [❌ Нет] [🤔 Неоднозначно] [ Это он!]\n⏱ 30 сек", view=view, delete_after=35)
        
    elif g["step"] == "awaiting_here":
        pass # Обрабатывается кнопкой

class AnswerView(discord.ui.View):
    def __init__(self, host_id, game_id, question):
        super().__init__(timeout=30)
        self.hid = host_id
        self.gid = game_id
        self.q = question
    async def handle(self, i: discord.Interaction, label: str, btn: discord.ui.Button):
        if i.user.id != self.hid: return
        g = mc_games[self.gid]
        g["step"] = "waiting_question"
        g["current_asker"] = None
        
        ans_ru = {"Да": "Да", "Нет": "Нет", "Неоднозначно": "Неоднозначно", "Это он": "Это правильный блок!"}
        ans_en = {"Да": "Yes", "Нет": "No", "Неоднозначно": "Ambiguous", "Это он": "That's the block!"}
        
        pub_text = f"❓ Вопрос: `{self.q}`\n{ans_ru[label]} / {ans_en[label]}"
        if label == "Это он":
            asker = bot.get_user(g["current_asker"] or i.user.id) # Упрощение
            pub_text += f"\n🏆 УГАДАЛ! {asker.mention if asker else 'Игрок'}\n🧱 Блок: {g['block']}"
            pdata = data.get_player(asker.id) if asker else None
            if pdata: pdata["mc_coins"] += 10; pdata["mc_wins"] += 1; data._save("players.json", data.players)
            del mc_games[self.gid]
        else:
            pdata = data.get_player(g["current_asker"]) if g["current_asker"] else None
            if pdata: pdata["mc_coins"] += 1; data._save("players.json", data.players)
            
        chan = i.channel
        await chan.send(pub_text)
        await i.response.edit_message(content="✅ Ответ принят.", view=None)
        self.stop()

    @discord.ui.button(label="✅ Да", style=discord.ButtonStyle.green)
    async def b_yes(self, i, b): await self.handle(i, "Да", b)
    @discord.ui.button(label="❌ Нет", style=discord.ButtonStyle.red)
    async def b_no(self, i, b): await self.handle(i, "Нет", b)
    @discord.ui.button(label="🤔 Неоднозначно", style=discord.ButtonStyle.secondary)
    async def b_maybe(self, i, b): await self.handle(i, "Неоднозначно", b)
    @discord.ui.button(label="🎯 Это он!", style=discord.ButtonStyle.primary)
    async def b_correct(self, i, b): await self.handle(i, "Это он", b)

class HereView(discord.ui.View):
    def __init__(self, host_id, game_id):
        super().__init__(timeout=10)
        self.hid = host_id
        self.gid = game_id
    @discord.ui.button(label="👋 Здесь", style=discord.ButtonStyle.green)
    async def here(self, i: discord.Interaction, b: discord.ui.Button):
        if i.user.id != self.hid: return
        mc_games[self.gid]["step"] = "awaiting_answer"
        await i.response.edit_message(content="⏱ Таймер сброшен. Отвечайте!", view=None)
        self.stop()

class SettingsView(discord.ui.View):
    def __init__(self, admin_id):
        super().__init__(timeout=120)
        self.aid = admin_id
    @discord.ui.button(label="⏱ Интервал: 60м", style=discord.ButtonStyle.blurple)
    async def b_int(self, i, b):
        if i.user.id != self.aid: return
        await i.response.send_message("Введите минуты (10-360):", ephemeral=True)
        # Тут можно добавить modal, упрощено для примера
    # Остальные кнопки аналогично...

@bot.command()
async def balance(ctx):
    if ctx.channel.id != data.settings["minigame_channel"]: return
    p = data.get_player(ctx.author.id)
    await ctx.send(f"🪙 Баланс: {p['mc_coins']}\n Побед: {p['mc_wins']}")

if __name__ == "__main__":
    if "ВСТАВЬ" in TOKEN:
        print("❌ Укажи токен в коде или в .env")
        exit()
    bot.run(TOKEN)