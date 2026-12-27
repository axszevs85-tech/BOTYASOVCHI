import io, re, asyncio, logging, requests
from telegram import Update, InlineKeyboardButton as B, InlineKeyboardMarkup as K
from telegram.ext import ContextTypes
from core import *
from codecheck import check, strip_fences
from aigen import generate_checked, fix_code, review
from deploy import create_bot, update_code, wait_ready, save_backup
from categories import CATS, build
from aiedit import ai_edit
import pay, admin, chat

TOK = re.compile(r"^\d{6,12}:[\w-]{30,}$")
TEMPLATE = '''import os
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Salom!")


app = Application.builder().token(os.environ["BOT_TOKEN"]).build()
app.add_handler(CommandHandler("start", start))
app.run_polling()
'''
HELP = ("ℹ️ Bu bot sizga Telegramning o'zida bot yaratib ishga tushirish imkonini beradi.\n\n"
        "Qoidalar:\n• Kategoriya tanlang: bot o'zi tayyorlanib ishga tushadi.\n• Kino, musiqa va do'kon botida avval o'z botingizga /start bosing.\n• Faqat huquqingiz bor kontentni joylang.\n• Kod bitta main.py fayl, python-telegram-bot v21 bilan.\n"
        "• Tokenni kodga yozmang, os.environ['BOT_TOKEN'] ishlating.\n"
        "• Spam, fishing, hujum, mining va boshqa zararli kodlar taqiqlanadi, bot o'chiriladi.\n"
        "• Qo'shimcha paket kerak bo'lsa, kod boshiga yozing: # requirements: requests\n\n"
        "Pastdagi fayl namuna kod.")


def menu_kb():
    return K([[B("💬 AI bilan suhbat", callback_data="chat")],
              [B("➕ Yangi bot yaratish", callback_data="new")],
              [B("🤖 Botlarim", callback_data="list"), B("ℹ️ Yordam", callback_data="help")],
              [B("⭐ Obuna", callback_data="sub")]])


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.pop("f", None)
    uid = update.effective_user.id
    if not can_use(uid):
        return await pay.sub_menu(update.message, uid, intro=True)
    await update.message.reply_text("Salom! Bot yaratamizmi?", reply_markup=menu_kb())


async def admin_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    cmd = update.message.text.split()[0].lstrip("/").split("@")[0]
    if cmd == "obunachilar":
        rows = db.execute("SELECT * FROM subs ORDER BY until DESC").fetchall()
        return await update.message.reply_text(
            "\n".join(f"{r['uid']}: {pay.fmt(r['until'])}" for r in rows) or "Obunachilar yo'q.")
    if cmd == "hammasi":
        rows = db.execute("SELECT * FROM bots WHERE service_id IS NOT NULL").fetchall()
        return await update.message.reply_text("\n".join(f"#{r['id']} @{r['username']} (user {r['uid']})" for r in rows) or "Bo'sh.")
    if not ctx.args or not ctx.args[0].isdigit():
        return await update.message.reply_text(f"/{cmd} <foydalanuvchi_id>")
    uid = int(ctx.args[0])
    if cmd == "allow":
        db.execute("INSERT OR IGNORE INTO allowed VALUES(?)", (uid,))
    else:
        db.execute("DELETE FROM allowed WHERE uid=?", (uid,))
    db.commit()
    await update.message.reply_text("Tayyor.")


async def flow_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid, d = q.from_user.id, q.data
    if d == "sub":
        return await pay.sub_menu(q.message, uid)
    if not can_use(uid):
        return await pay.sub_menu(q.message, uid, intro=True)
    if d == "menu" or d == "cancel":
        ctx.user_data.pop("f", None)
        return await q.message.reply_text("Menyu:", reply_markup=menu_kb())
    if d == "help":
        await q.message.reply_text(HELP)
        return await q.message.reply_document(io.BytesIO(TEMPLATE.encode()), filename="main.py")
    if d == "chat":
        ctx.user_data["f"] = {"step": "chat", "hist": []}
        return await q.message.reply_text("Salom! Qanday bot xohlaysiz? Oddiy so'z bilan yozing.")
    if d == "new":
        why = create_block(uid)
        if why:
            return await blocked(ctx.bot, q.from_user, q.message, why)
        ctx.user_data["f"] = {"step": "token"}
        return await q.message.reply_text(
            "Bot tokenini yuboring (@BotFather → /newbot). Xavfsizlik uchun xabarni o'chirib yuboraman.")
    f = ctx.user_data.get("f")
    if not f:
        return await q.message.reply_text("Avval /start bosing.")
    if f.get("step") == "busy":
        return await q.message.reply_text("⏳ Kuting, bot tayyorlanmoqda.")
    if d.startswith("cat:") and d[4:] in CATS:
        if d[4:] == "boshqa":
            f["step"] = "desc"
            return await q.message.reply_text("Botingiz nima qilishi kerak? Yozing, AI yaratib, o'zi ishga tushiradi.")
        f.update(step="wish", cat=d[4:])
        return await q.message.reply_text(
            f"{CATS[d[4:]]}. Qo'shimcha istagingiz bo'lsa yozing yoki tugmani bosing.",
            reply_markup=K([[B("⚡ Tayyor holida ishga tushirish", callback_data="ready")]]))
    if d == "ready" and f.get("step") == "wish":
        return await make_bot(q.message, q.from_user, ctx, f, f["cat"], "")
    if d == "mode:code":
        f["step"] = "code"
        return await q.message.reply_text("main.py faylini yuboring yoki kodni matn qilib yuboring.")
    if d == "mode:ai":
        f["step"] = "desc"
        return await q.message.reply_text("Botingiz nima qilishi kerak? Batafsil yozing.")
    if d == "aifix" and f.get("step") == "fix":
        if not ai_allowed(uid):
            await admin.limit_hit(ctx.bot, q.from_user, "ai")
            return await q.message.reply_text("Bugungi AI limiti tugadi. Kodni o'zingiz tuzatib yuboring.")
        wait = await q.message.reply_text("⏳ AI tuzatmoqda...")
        try:
            code = await asyncio.to_thread(fix_code, f["code"], f["problem"])
        except Exception as e:
            logging.exception("fix")
            return await wait.edit_text(f"AI xatosi: {str(e)[:200]}")
        await wait.delete()
        f["step"] = f.get("prev", "code")
        return await prepare(q.message, ctx, f, code)
    if d == "chatup" and f.get("step") == "confirm":
        row = db.execute("SELECT * FROM bots WHERE id=? AND uid=?", (f["bot_id"], uid)).fetchone()
        if not row:
            return await q.message.reply_text("Bot topilmadi.")
        f["step"] = "chat"
        try:
            await asyncio.to_thread(save_backup, row)
            await asyncio.to_thread(update_code, row, f["code"], f["reqs"])
        except Exception as e:
            return await q.message.reply_text(f"❌ Xatolik: {str(e)[:250]}")
        return await q.message.reply_text("✅ Yangilandi. Railway 1-2 daqiqada qayta ishga tushiradi.")
    if d == "deploy" and f.get("step") == "confirm":
        return await deploy(q.message, q.from_user, ctx, f)


async def blocked(bot, user, msg, why):
    """Limit tugaganda foydalanuvchiga javob beradi va adminga xabar yuboradi."""
    await admin.limit_hit(bot, user, why)
    if why == "total":
        return await msg.reply_text("Hozir yangi botlar uchun joy qolmagan. Birozdan keyin urinib ko'ring.")
    return await msg.reply_text(f"Limit: {MAX_BOTS} ta bot. Eskisini o'chiring.")


async def read_code(msg):
    if msg.document:
        doc = msg.document
        if not (doc.file_name or "").endswith(".py") or (doc.file_size or 0) > MAX_CODE:
            return None
        data = await (await doc.get_file()).download_as_bytearray()
        return bytes(data).decode("utf-8", "replace")
    return strip_fences(msg.text or "")


async def on_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    msg, uid = update.message, update.effective_user.id
    f = ctx.user_data.get("f")
    if not can_use(uid):
        return await msg.reply_text("Menyu uchun /start bosing.")
    if not f:   # hech narsa tanlanmagan bo'lsa ham AI bilan suhbat
        f = ctx.user_data["f"] = {"step": "chat", "hist": []}
    step = f["step"]
    if step in ("chat", "mode", "confirm"):
        text = msg.text or ""
        if msg.document:
            text = await read_code(msg)
            if not text:
                return await msg.reply_text("Faqat .py fayl (60 KB gacha).")
            text = (msg.caption or "Mana kodim:") + "\n" + text
        return await chat.talk(msg, update.effective_user, f, text)
    if step == "token":
        tok = (msg.text or "").strip()
        try:
            await msg.delete()
        except Exception:
            pass
        if not TOK.match(tok) or tok == BOT_TOKEN:
            return await msg.reply_text("Token noto'g'ri. @BotFather bergan to'liq tokenni yuboring.")
        r = await asyncio.to_thread(lambda: requests.get(f"https://api.telegram.org/bot{tok}/getMe", timeout=10).json())
        if not r.get("ok"):
            return await msg.reply_text("Bu token ishlamadi. Qayta tekshiring.")
        f.update(token=tok, username=r["result"]["username"], step="mode")
        return await msg.reply_text(
            f"✅ @{f['username']} topildi. Kodni qanday olamiz?",
            reply_markup=K([[B(name, callback_data=f"cat:{key}")] for key, name in CATS.items()] +
                           [[B("✍️ Kodni o'zim yuboraman", callback_data="mode:code")]]))
    if step in ("code", "upcode"):
        code = await read_code(msg)
        if not code:
            return await msg.reply_text("Faqat .py fayl (60 KB gacha) yoki matn yuboring.")
        return await prepare(msg, ctx, f, code)
    if step == "aiedit":
        if not ai_allowed(uid):
            await admin.limit_hit(ctx.bot, update.effective_user, "ai")
            return await msg.reply_text("Bugungi AI limiti tugadi. Ertaga urinib ko'ring.")
        row = db.execute("SELECT * FROM bots WHERE id=?", (f["bot_id"],)).fetchone()
        ctx.user_data.pop("f", None)
        wait = await msg.reply_text("⏳ AI botni o'zgartirmoqda (1 daqiqagacha)...")
        try:
            ok, why = await ai_edit(row, msg.text or "")
        except Exception as e:
            logging.exception("ai_edit")
            return await wait.edit_text(f"❌ Xatolik: {str(e)[:200]}. Bot o'zgarmadi.")
        return await wait.edit_text("✅ Bot yangilandi. Railway 1-2 daqiqada qayta ishga tushiradi. "
                                    "Yoqmasa, «↩️ Qaytarish» ni bosing." if ok else f"❌ {why}")
    if step == "busy":
        return await msg.reply_text("⏳ Kuting, bot tayyorlanmoqda.")
    if step in ("desc", "wish"):
        cat = "boshqa" if step == "desc" else f["cat"]
        return await make_bot(msg, update.effective_user, ctx, f, cat, msg.text or "")


async def make_bot(msg, user, ctx, f, cat, wish):
    """Kategoriya bo'yicha kod tayyorlaydi, tekshiradi va o'zi ishga tushiradi."""
    why = create_block(user.id)
    if why:
        return await blocked(ctx.bot, user, msg, why)
    if (wish or cat == "boshqa") and not ai_allowed(user.id):
        await admin.limit_hit(ctx.bot, user, "ai")
        return await msg.reply_text("Bugungi AI limiti tugadi. Ertaga urining yoki tayyor shablonni tanlang.")
    step, f["step"] = f["step"], "busy"
    wait = await msg.reply_text("⏳ Kod tayyorlanmoqda va xavfsizligi tekshirilmoqda...")
    try:
        code, used_ai = await asyncio.to_thread(build, cat, wish)
        ok, why, reqs = check(code)
        if ok and used_ai:
            ok, why = await asyncio.to_thread(review, code)
    except Exception:
        logging.exception("make_bot")
        ok, why = False, "AI ishlamadi, birozdan keyin urinib ko'ring."
    if not ok:
        f["step"] = step
        return await wait.edit_text(f"❌ {why or 'Kod tekshiruvdan otmadi.'}\nIstakni boshqacha yozib ko'ring.")
    await wait.delete()
    f.update(code=code, reqs=reqs)
    await deploy(msg, user, ctx, f)
    if f.get("step") == "busy":
        f["step"] = step


async def prepare(msg, ctx, f, code):
    if not chat_allowed(msg.chat.id):
        return await msg.reply_text("Bugungi tekshiruv limiti tugadi. Ertaga urinib ko'ring.")
    ok, why, reqs = check(code)
    if ok:
        wait = await msg.reply_text("🔎 Kod tekshirilmoqda...")
        try:
            ok, why = await asyncio.to_thread(review, code)
            why = why or "Kod xavfsizlik tekshiruvidan o'tmadi."
        except Exception:
            logging.exception("review")
            ok, why = False, "Tekshiruv ishlamadi, birozdan keyin urinib ko'ring."
        await wait.delete()
    if not ok:
        f["prev"] = f.get("prev", "code") if f["step"] == "fix" else f["step"]
        f.update(code=code, problem=why, step="fix")
        await msg.reply_document(io.BytesIO(code.encode()), filename="main.py")
        return await msg.reply_text(
            f"❌ {why}", reply_markup=K([[B("🤖 AI tuzatsin", callback_data="aifix")],
                                        [B("✏️ Kodni o'zim yuboraman", callback_data="mode:code")]]))
    f.update(code=code, reqs=reqs)
    if f["step"] == "upcode":
        row = db.execute("SELECT * FROM bots WHERE id=?", (f["bot_id"],)).fetchone()
        ctx.user_data.pop("f", None)
        try:
            await asyncio.to_thread(save_backup, row)
            await asyncio.to_thread(update_code, row, code, reqs)
        except Exception as e:
            return await msg.reply_text(f"❌ Xatolik: {str(e)[:250]}")
        return await msg.reply_text("✅ Kod yangilandi. Railway bir daqiqada qayta ishga tushiradi.")
    f["step"] = "confirm"
    await msg.reply_document(io.BytesIO(code.encode()), filename="main.py")
    await msg.reply_text("Kod tekshiruvdan o'tdi. Ishga tushiramizmi?",
                         reply_markup=K([[B("🚀 Ishga tushirish", callback_data="deploy")],
                                         [B("✖️ Bekor qilish", callback_data="cancel")]]))


async def deploy(message, user, ctx, f):
    uid = user.id
    why = create_block(uid)
    if why:
        return await blocked(ctx.bot, user, message, why)
    f["step"] = "busy"
    msg = await message.reply_text("⏳ Bot yaratilmoqda (GitHub → Railway)...")
    try:
        bid = await asyncio.to_thread(create_bot, uid, f["username"], f["token"], f["code"], f["reqs"])
    except Exception as e:
        logging.exception("deploy")
        hint = "\nRailway balansi yoki limitini tekshiring." if "Railway" in str(e) else ""
        await admin.notify(ctx.bot, f"❗ Bot yaratib bo'lmadi (user {uid}): {str(e)[:300]}{hint}", "deployfail", 3600)
        ctx.user_data.pop("f", None)
        return await msg.edit_text(f"❌ Yaratib bo'lmadi: {str(e)[:300]}")
    if "hist" in f:   # suhbat davom etadi, keyingi o'zgarishlar shu botga
        ctx.user_data["f"] = {"step": "chat", "hist": f["hist"], "code": f["code"], "bot_id": bid}
    else:
        ctx.user_data.pop("f", None)
    await msg.edit_text(f"✅ @{f['username']} yaratildi. Ishga tushmoqda, 1-3 daqiqa kuting...")
    await admin.capacity_check(ctx.bot)
    row = db.execute("SELECT * FROM bots WHERE id=?", (bid,)).fetchone()
    st = await asyncio.to_thread(wait_ready, row["service_id"])
    txt = {"SUCCESS": "🟢 Ishlayapti! Botingizga /start yuboring.",
           "FAILED": "🔴 Qurishda xato. «Botlarim» → Loglar bo'limini ko'ring.",
           "CRASHED": "🔴 Bot ishga tushib to'xtadi. «Botlarim» → Loglar bo'limini ko'ring."}.get(
        st, "🟡 Hali ishga tushmoqda. «Botlarim» orqali holatni ko'ring.")
    await msg.reply_text(f"@{f['username']}: {txt}")


    
