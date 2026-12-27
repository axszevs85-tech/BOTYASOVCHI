"""Bot kategoriyalari: tayyor shablonlar va AI bilan moslashtirish."""
from aigen import edit_code, generate_checked

CATS = {
    "kino": "🎬 Kino bot",
    "musiqa": "🎵 Musiqa bot",
    "dokon": "🛍 Do'kon bot",
    "anketa": "📝 Anketa bot",
    "aloqa": "💬 Murojaat bot",
    "boshqa": "✨ Boshqa (o'zim yozaman)",
}

HEAD = '''import os
import io
import json
import logging
import asyncio
from telegram import Update
from telegram.error import BadRequest
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters

OWNER = int(os.environ["OWNER_ID"])
'''

# Ma'lumot bot egasi chatida qadalgan baza.json faylida saqlanadi: qayta deploy'da o'chmaydi
STORE = '''
DB = {"items": {}}
LOCK = asyncio.Lock()


async def load(app):
    try:
        chat = await app.bot.get_chat(OWNER)
    except BadRequest:
        return  # egasi hali /start bosmagan
    msg = chat.pinned_message
    if msg and msg.document and msg.document.file_name == "baza.json":
        f = await msg.document.get_file()
        DB.update(json.loads(bytes(await f.download_as_bytearray())))


async def save(bot):
    async with LOCK:
        chat = await bot.get_chat(OWNER)
        old = chat.pinned_message
        data = io.BytesIO(json.dumps(DB, ensure_ascii=False).encode())
        msg = await bot.send_document(OWNER, data, filename="baza.json", disable_notification=True,
                                      caption="Baza nusxasi. O'chirmang!")
        await bot.pin_chat_message(OWNER, msg.message_id, disable_notification=True)
        if old and old.document and old.document.file_name == "baza.json":
            try:
                await bot.delete_message(OWNER, old.message_id)
            except BadRequest:
                pass
'''

KINO = '''

async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = "Kino kodini yuboring."
    if update.effective_user.id == OWNER:
        text = "Kino qo'shish: videoni izohiga «kod nomi» yozib yuboring.\\nO'chirish: /del kod"
    await update.message.reply_text(text)


async def add(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    parts = (msg.caption or "").split(maxsplit=1)
    if not parts:
        return await msg.reply_text("Videoni izoh bilan yuboring: kod nomi")
    media = msg.video or msg.document
    DB["items"][parts[0]] = {"file": media.file_id, "video": bool(msg.video), "name": parts[-1]}
    await save(ctx.bot)
    await msg.reply_text(f"Qo'shildi. Kodi: {parts[0]}")


async def delete(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if ctx.args and DB["items"].pop(ctx.args[0], None):
        await save(ctx.bot)
        return await update.message.reply_text("O'chirildi.")
    await update.message.reply_text("Bunday kod yo'q. Masalan: /del 12")


async def find(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    item = DB["items"].get(update.message.text.strip())
    if not item:
        return await update.message.reply_text("Bunday kodli kino topilmadi.")
    if item["video"]:
        await update.message.reply_video(item["file"], caption=item["name"])
    else:
        await update.message.reply_document(item["file"], caption=item["name"])
'''

MUSIQA = '''

async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = "Qo'shiq yoki ijrochi nomini yozing."
    if update.effective_user.id == OWNER:
        text = "Musiqa qo'shish: audio faylni yuboring.\\nO'chirish: /del nomi"
    await update.message.reply_text(text)


async def add(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    a = update.message.audio
    name = update.message.caption or " - ".join(x for x in (a.performer, a.title) if x) or a.file_name or "nomsiz"
    DB["items"][name.lower()] = {"file": a.file_id, "name": name}
    await save(ctx.bot)
    await update.message.reply_text(f"Qo'shildi: {name}")


async def delete(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if DB["items"].pop(" ".join(ctx.args).lower(), None):
        await save(ctx.bot)
        return await update.message.reply_text("O'chirildi.")
    await update.message.reply_text("Topilmadi. To'liq nomini yozing: /del nomi")


async def find(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.message.text.strip()
    found = [v for k, v in DB["items"].items() if q.lower() in k][:5]
    for item in found:
        await update.message.reply_audio(item["file"], caption=item["name"])
    if found:
        return
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as http:
            r = await http.get("https://itunes.apple.com/search",
                               params={"term": q, "media": "music", "entity": "song", "limit": 5})
            songs = [x for x in r.json().get("results", []) if x.get("previewUrl")][:3]
            if not songs:
                return await update.message.reply_text("Hech narsa topilmadi.")
            for x in songs:
                data = (await http.get(x["previewUrl"])).content
                await update.message.reply_audio(
                    data, filename="preview.m4a", title=x.get("trackName"), performer=x.get("artistName"),
                    caption=f"30 soniyalik parcha. To'liq: {x.get('trackViewUrl', '')}")
    except Exception:
        logging.exception("search")
        await update.message.reply_text("Qidiruv ishlamadi, birozdan keyin urinib ko'ring.")
'''

MEDIA_MAIN = '''

app = Application.builder().token(os.environ["BOT_TOKEN"]).post_init(load).build()
app.add_handler(CommandHandler("start", start))
app.add_handler(CommandHandler("del", delete, filters=filters.User(OWNER)))
app.add_handler(MessageHandler(filters.User(OWNER) & ({kind}), add))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, find))
app.run_polling()
'''

DOKON = '''

def catalog():
    rows = [f"{k}. {v}" for k, v in DB["items"].items()]
    return "\\n".join(rows) or "Hozircha mahsulot yo'q."


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = catalog() + "\\n\\nBuyurtma: /buyurtma raqam telefon"
    if update.effective_user.id == OWNER:
        text += "\\n\\nQo'shish: /add nomi va narxi\\nO'chirish: /del raqam"
    await update.message.reply_text(text)


async def add(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        return await update.message.reply_text("Masalan: /add Choynak 50000 so'm")
    num = str(max((int(k) for k in DB["items"]), default=0) + 1)
    DB["items"][num] = " ".join(ctx.args)
    await save(ctx.bot)
    await update.message.reply_text(f"Qo'shildi: {num}")


async def delete(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if ctx.args and DB["items"].pop(ctx.args[0], None):
        await save(ctx.bot)
        return await update.message.reply_text("O'chirildi.")
    await update.message.reply_text("Masalan: /del 1")


async def order(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if len(ctx.args) < 2 or ctx.args[0] not in DB["items"]:
        return await update.message.reply_text("Masalan: /buyurtma 1 +998901234567")
    user = update.effective_user
    await ctx.bot.send_message(OWNER, f"Yangi buyurtma: {DB['items'][ctx.args[0]]}\\n"
                                      f"Tel: {' '.join(ctx.args[1:])}\\n{user.full_name} (id {user.id})")
    await update.message.reply_text("Buyurtma qabul qilindi.")


app = Application.builder().token(os.environ["BOT_TOKEN"]).post_init(load).build()
app.add_handler(CommandHandler(["start", "katalog"], start))
app.add_handler(CommandHandler("add", add, filters=filters.User(OWNER)))
app.add_handler(CommandHandler("del", delete, filters=filters.User(OWNER)))
app.add_handler(CommandHandler("buyurtma", order))
app.run_polling()
'''

ANKETA = '''
QUESTIONS = ["Ismingiz?", "Telefon raqamingiz?", "Murojaatingiz nima haqida?"]


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["answers"] = []
    await update.message.reply_text(QUESTIONS[0])


async def answer(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    got = ctx.user_data.get("answers")
    if got is None:
        return await update.message.reply_text("Anketani boshlash: /start")
    got.append(update.message.text[:500])
    if len(got) < len(QUESTIONS):
        return await update.message.reply_text(QUESTIONS[len(got)])
    text = "\\n".join(f"{q} {a}" for q, a in zip(QUESTIONS, got))
    await ctx.bot.send_message(OWNER, f"Yangi anketa (id {update.effective_user.id}):\\n{text}")
    ctx.user_data.pop("answers")
    await update.message.reply_text("Rahmat, anketa yuborildi.")


app = Application.builder().token(os.environ["BOT_TOKEN"]).build()
app.add_handler(CommandHandler("start", start))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, answer))
app.run_polling()
'''

ALOQA = '''

async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Savolingizni yozing, javob shu yerga keladi.")


async def to_owner(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    msg, user = update.message, update.effective_user
    await ctx.bot.send_message(OWNER, f"ID:{user.id}\\n{user.full_name}\\n\\n{msg.text[:3500]}")
    await msg.reply_text("Yuborildi.")


async def reply(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    src = update.message.reply_to_message
    if not src or not src.text or "ID:" not in src.text:
        return await update.message.reply_text("Javob berish uchun murojaatga «reply» qiling.")
    uid = int(src.text.split("ID:")[1].split()[0])
    await ctx.bot.send_message(uid, update.message.text)
    await update.message.reply_text("Javob yuborildi.")


app = Application.builder().token(os.environ["BOT_TOKEN"]).build()
app.add_handler(CommandHandler("start", start))
app.add_handler(MessageHandler(filters.User(OWNER) & filters.TEXT & ~filters.COMMAND, reply))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, to_owner))
app.run_polling()
'''

TEMPLATES = {
    "kino": HEAD + STORE + KINO + MEDIA_MAIN.replace("{kind}", "filters.VIDEO | filters.Document.VIDEO"),
    "musiqa": HEAD + "import httpx\n" + STORE + MUSIQA + MEDIA_MAIN.replace("{kind}", "filters.AUDIO"),
    "dokon": HEAD + STORE + DOKON,
    "anketa": HEAD + ANKETA,
    "aloqa": HEAD + ALOQA,
}


def build(cat, wish=""):
    """(kod, AI ishlatildimi). Istak bo'lmasa tayyor shablon AI'siz qaytadi."""
    wish = (wish or "").strip()[:1500]
    if cat == "boshqa":
        return generate_checked(wish), True
    if not wish:
        return TEMPLATES[cat], False
    return edit_code(TEMPLATES[cat], wish), True

    
