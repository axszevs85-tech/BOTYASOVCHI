import asyncio, logging
from telegram import Update, InlineKeyboardButton as B, InlineKeyboardMarkup as K
from telegram.ext import ContextTypes
from core import *
from deploy import remove_bot
from aiedit import ai_revert
import railway

STATE = {"SUCCESS": "🟢 Ishlayapti", "BUILDING": "🟡 Qurilmoqda", "DEPLOYING": "🟡 Ishga tushmoqda",
         "INITIALIZING": "🟡 Tayyorlanmoqda", "FAILED": "🔴 Qurishda xato", "CRASHED": "🔴 To'xtab qoldi",
         "REMOVED": "⚪ To'xtatilgan", "REMOVING": "⚪ To'xtatilgan"}


def row_kb(bid):
    return K([[B("📊 Holat", callback_data=f"b:st:{bid}"), B("📜 Loglar", callback_data=f"b:lg:{bid}"),
               B("🔄 Qayta", callback_data=f"b:rs:{bid}")],
              [B("✏️ Kod", callback_data=f"b:up:{bid}"), B("⏹ To'xtat", callback_data=f"b:sp:{bid}"),
               B("🗑 O'chir", callback_data=f"b:dl:{bid}")],
              [B("🤖 AI o'zgartirsin", callback_data=f"b:ai:{bid}"), B("↩️ Qaytarish", callback_data=f"b:rv:{bid}")]])


async def show_list(msg, uid):
    rows = bots_of(uid)
    if not rows:
        return await msg.reply_text("Hali botingiz yo'q. /start bosing.")
    for r in rows:
        await msg.reply_text(f"🤖 @{r['username']} (#{r['id']})", reply_markup=row_kb(r["id"]))


async def dispatch(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if not can_use(uid):
        return
    if q.data == "list":
        return await show_list(q.message, uid)
    _, act, bid = q.data.split(":")
    row = db.execute("SELECT * FROM bots WHERE id=?", (int(bid),)).fetchone()
    if not row or not (row["uid"] == uid or is_admin(uid)):
        return await q.message.reply_text("Bot topilmadi.")
    try:
        await run(q, ctx, act, row)
    except Exception as e:
        logging.exception("manage")
        await q.message.reply_text(f"❌ Xatolik: {str(e)[:250]}")


async def run(q, ctx, act, row):
    msg = q.message
    if act == "st":
        d = await asyncio.to_thread(railway.latest, row["service_id"])
        return await msg.reply_text(f"@{row['username']}: " + (STATE.get(d["status"], d["status"]) if d else "Deploy yo'q"))
    if act == "lg":
        d = await asyncio.to_thread(railway.latest, row["service_id"])
        if not d:
            return await msg.reply_text("Hali log yo'q.")
        text = await asyncio.to_thread(railway.logs, d["id"], 40)
        return await msg.reply_text((text or "Log bo'sh.")[-3500:])
    if act == "rs":
        await asyncio.to_thread(railway.redeploy, row["service_id"], row["env_id"])
        return await msg.reply_text("🔄 Qayta ishga tushirilmoqda.")
    if act == "sp":
        await asyncio.to_thread(railway.stop, row["service_id"])
        return await msg.reply_text("⏹ To'xtatildi. Qayta yoqish uchun «🔄 Qayta» ni bosing.")
    if act == "up":
        ctx.user_data["f"] = {"step": "upcode", "bot_id": row["id"]}
        return await msg.reply_text("Yangi main.py faylini yoki kodni yuboring.")
    if act == "ai":
        ctx.user_data["f"] = {"step": "aiedit", "bot_id": row["id"]}
        return await msg.reply_text("Botingizda nimani o'zgartirish kerak? Oddiy so'z bilan yozing. "
                                    "AI kodni o'zi o'zgartiradi va botni yangilaydi, kod ko'rsatilmaydi.")
    if act == "rv":
        ok, why = await ai_revert(row)
        return await msg.reply_text("↩️ Oxirgi o'zgarish qaytarildi. Railway qayta ishga tushiradi." if ok else why)
    if act == "dl":
        return await msg.reply_text(f"@{row['username']} butunlay o'chiriladi (kod va xizmat). Ishonchingiz komilmi?",
                                    reply_markup=K([[B("Ha, o'chir", callback_data=f"b:dk:{row['id']}"),
                                                     B("Yo'q", callback_data="menu")]]))
    if act == "dk":
        await asyncio.to_thread(remove_bot, row)
        return await msg.reply_text("🗑 O'chirildi.")
             
