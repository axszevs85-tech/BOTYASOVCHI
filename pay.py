import time, asyncio, logging, requests
from telegram import Update, InlineKeyboardButton as B, InlineKeyboardMarkup as K
from telegram.ext import ContextTypes
from core import *
import railway, admin, backup

PERIOD = 2592000   # 30 kun (Telegram obunalari uchun yagona ruxsat etilgan davr)
GRACE = 6 * 3600   # yangilanish to'lovi kechiksa, botlarni darrov to'xtatmaymiz


def fmt(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def invoice_link(uid):
    r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/createInvoiceLink", timeout=15, json={
        "title": "BotFabrika obunasi", "description": "30 kunlik obuna: Telegramda bot yaratish va ishga tushirish",
        "payload": f"sub:{uid}", "currency": "XTR", "prices": [{"label": "Obuna (30 kun)", "amount": SUB_STARS}],
        "subscription_period": PERIOD}).json()
    if not r.get("ok"):
        raise RuntimeError(r.get("description", "invoice xato"))
    return r["result"]


async def sub_menu(msg, uid, intro=False):
    if is_admin(uid) or is_allowed(uid) or OPEN_MODE:
        return await msg.reply_text("Sizga obuna talab qilinmaydi.")
    until = sub_until(uid)
    if until > time.time():
        return await msg.reply_text(f"⭐ Obuna faol: {fmt(until)} gacha.\n"
                                    "Bekor qilish: Telegram → Sozlamalar → Stars → Obunalar.")
    try:
        link = await asyncio.to_thread(invoice_link, uid)
    except Exception:
        logging.exception("invoice")
        return await msg.reply_text("To'lov havolasini yaratib bo'lmadi. Birozdan keyin /obuna ni bosing.")
    head = "Xizmatdan foydalanish uchun obuna kerak." if intro else "Obuna yo'q."
    await msg.reply_text(
        f"{head}\n\n⭐ {SUB_STARS} Stars / 30 kun\n• Telegramning o'zida bot yaratish va ishga tushirish\n"
        "• Har oy avtomatik yangilanadi, xohlagan payt bekor qilasiz\n• To'lov muammosi: /paysupport",
        reply_markup=K([[B(f"💳 {SUB_STARS} ⭐ bilan obuna bo'lish", url=link)]]))


async def sub_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await sub_menu(update.message, update.effective_user.id)


async def paysupport(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"To'lov bo'yicha savollar uchun: {SUPPORT}")


async def pre_checkout(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.pre_checkout_query
    if q.invoice_payload == f"sub:{q.from_user.id}":
        await q.answer(ok=True)
    else:
        await q.answer(ok=False, error_message="To'lov ma'lumoti noto'g'ri. /obuna orqali qayta urinib ko'ring.")


async def paid(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    sp, uid = update.message.successful_payment, update.effective_user.id
    if not sp.invoice_payload.startswith("sub:"):
        return
    exp = getattr(sp, "subscription_expiration_date", None)
    until = exp.timestamp() if exp else max(time.time(), sub_until(uid)) + PERIOD
    old = db.execute("SELECT stopped FROM subs WHERE uid=?", (uid,)).fetchone()
    db.execute("INSERT INTO subs(uid, until, charge, stopped) VALUES(?,?,?,0) ON CONFLICT(uid) DO UPDATE SET "
               "until=excluded.until, charge=excluded.charge, stopped=0", (uid, until, sp.telegram_payment_charge_id))
    db.commit()
    await backup.save(ctx.bot)   # to'lov darhol nusxaga tushsin
    if old and old["stopped"]:  # obuna tugagan paytda to'xtatilgan botlarni qayta yoqamiz
        for b in bots_of(uid):
            try:
                await asyncio.to_thread(railway.redeploy, b["service_id"], b["env_id"])
            except Exception:
                logging.exception("restart")
    await update.message.reply_text(f"✅ Obuna faol: {fmt(until)} gacha. Menyu: /start")
    await admin.notify(ctx.bot, f"💰 To'lov keldi: {update.effective_user.full_name} (id {uid}), "
                                f"{sp.total_amount} Stars. Obuna {fmt(until)} gacha.")


async def expire_check(ctx: ContextTypes.DEFAULT_TYPE):
    rows = db.execute("SELECT uid FROM subs WHERE until < ? AND stopped=0", (time.time() - GRACE,)).fetchall()
    for r in rows:
        uid = r["uid"]
        db.execute("UPDATE subs SET stopped=1 WHERE uid=?", (uid,))
        db.commit()
        if is_admin(uid) or is_allowed(uid):
            continue
        for b in bots_of(uid):
            try:
                await asyncio.to_thread(railway.stop, b["service_id"])
            except Exception:
                logging.exception("stop")
        try:
            await ctx.bot.send_message(uid, "⭐ Obunangiz tugadi, botlaringiz to'xtatildi. "
                                            "/obuna orqali yangilasangiz, ular avtomatik qayta ishga tushadi.")
        except Exception:
            pass
            
