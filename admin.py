import time, logging
from telegram import Update, InlineKeyboardButton as B, InlineKeyboardMarkup as K
from telegram.ext import ContextTypes
from core import *

PAGE = 15


def fmt(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts)) if ts else "-"


def who(u):
    tag = f" @{u.username}" if u.username else ""
    return f"{u.full_name}{tag} (id {u.id})"


# ---------- foydalanuvchilarni yozib borish ----------
async def track(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    if u and not u.is_bot:
        try:
            touch_user(u.id, u.username or "", u.full_name or "")
        except Exception:
            logging.exception("track")


# ---------- adminga xabar ----------
async def notify(bot, text, key=None, cooldown=21600):
    """key berilsa, shu ogohlantirish cooldown (soniya) ichida qayta yuborilmaydi."""
    if key and not alert_due(key, cooldown):
        return
    for aid in ADMIN_IDS:
        try:
            await bot.send_message(aid, text)
        except Exception:
            logging.warning("Adminga xabar yuborilmadi: %s", aid)


async def limit_hit(bot, user, kind):
    if kind == "bots":
        await notify(bot, f"⚠️ Limit tugadi: {who(user)} bot limitiga ({MAX_BOTS} ta) yetdi.",
                     f"bots:{user.id}", 86400)
    elif kind == "ai":
        await notify(bot, f"⚠️ Limit tugadi: {who(user)} bugungi AI limitiga ({AI_DAILY} ta) yetdi.",
                     f"ai:{user.id}:{time.strftime('%Y-%m-%d')}", 86400)
    elif kind == "total":
        await notify(bot, f"🚨 Umumiy sig'im to'ldi: {total_bots()}/{MAX_TOTAL} bot. Yangi botlar bloklandi.\n"
                          f"Yaratmoqchi bo'lgan: {who(user)}.\n"
                          "Railway rejasini oshiring va MAX_TOTAL_BOTS ni yangilang.", "total", 21600)


async def capacity_check(bot):
    n = total_bots()
    if MAX_TOTAL and MAX_TOTAL * 0.8 <= n < MAX_TOTAL:
        await notify(bot, f"📈 Sig'im 80% dan oshdi: {n}/{MAX_TOTAL} bot. Railway xarajatini tekshiring.",
                     "cap80", 86400)


# ---------- panel ----------
def main_text():
    now = time.time()
    one = lambda q, *a: db.execute(q, a).fetchone()[0]
    subs = one("SELECT COUNT(*) FROM subs WHERE until>?", now)
    return (f"🛠 Admin panel\n\n"
            f"👥 Foydalanuvchilar: {one('SELECT COUNT(*) FROM users')}\n"
            f"⭐ Faol obunachilar: {subs} (≈ {subs * SUB_STARS} Stars / oy)\n"
            f"✅ Ruxsat berilganlar: {one('SELECT COUNT(*) FROM allowed')}\n"
            f"🤖 Botlar: {total_bots()}/{MAX_TOTAL}\n"
            f"🧠 Bugungi AI so'rovlar: {ai_used_today()}\n\n"
            f"Limitlar: {MAX_BOTS} bot / foydalanuvchi, {AI_DAILY} AI / kun")


def main_kb():
    return K([[B("👥 Foydalanuvchilar", callback_data="adm:users:0"), B("⭐ Obunachilar", callback_data="adm:subs")],
              [B("🤖 Botlar", callback_data="adm:bots"), B("🔄 Yangilash", callback_data="adm:main")]])


def back_row(*extra):
    return K([list(extra), [B("⬅️ Panel", callback_data="adm:main")]] if extra else [[B("⬅️ Panel", callback_data="adm:main")]])


def users_page(page):
    total = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    pages = max(1, (total + PAGE - 1) // PAGE)
    page = min(max(page, 0), pages - 1)
    rows = db.execute(
        "SELECT u.*, (SELECT COUNT(*) FROM bots b WHERE b.uid=u.uid AND b.service_id IS NOT NULL) AS nb "
        "FROM users u ORDER BY last DESC LIMIT ? OFFSET ?", (PAGE, page * PAGE)).fetchall()
    lines = []
    for r in rows:
        mark = "⭐" if has_sub(r["uid"]) else ("✅" if is_allowed(r["uid"]) else "▫️")
        name = (r["name"] or "-")[:20] + (f" @{r['username']}" if r["username"] else "")
        lines.append(f"{mark} {name} · {r['uid']} · 🤖{r['nb']}")
    text = f"👥 Foydalanuvchilar ({total}), {page + 1}/{pages}-sahifa\n⭐ obuna  ✅ ruxsat  ▫️ oddiy\n\n" + \
           ("\n".join(lines) or "Hali yo'q.")
    nav = []
    if page > 0:
        nav.append(B("◀️", callback_data=f"adm:users:{page - 1}"))
    if page < pages - 1:
        nav.append(B("▶️", callback_data=f"adm:users:{page + 1}"))
    return text, back_row(*nav)


def subs_text():
    now = time.time()
    rows = db.execute("SELECT s.*, u.name, u.username FROM subs s LEFT JOIN users u ON u.uid=s.uid "
                      "ORDER BY until DESC LIMIT 40").fetchall()
    lines = [f"{'🟢' if r['until'] > now else '🔴'} {(r['name'] or '-')[:20]} · {r['uid']} · {fmt(r['until'])}"
             for r in rows]
    return "⭐ Obunachilar (🟢 faol, 🔴 tugagan)\n\n" + ("\n".join(lines) or "Obunachilar yo'q.")


def bots_text():
    rows = db.execute("SELECT b.*, u.name FROM bots b LEFT JOIN users u ON u.uid=b.uid "
                      "WHERE b.service_id IS NOT NULL ORDER BY b.id DESC LIMIT 40").fetchall()
    lines = [f"#{r['id']} @{r['username']} · {(r['name'] or '-')[:15]} ({r['uid']})" for r in rows]
    return f"🤖 Botlar ({total_bots()}/{MAX_TOTAL})\n\n" + ("\n".join(lines) or "Bo'sh.")


async def panel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    await update.message.reply_text(main_text(), reply_markup=main_kb())


async def cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin(q.from_user.id):
        return
    parts = q.data.split(":")
    act = parts[1]
    if act == "users":
        text, kb = users_page(int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0)
    elif act == "subs":
        text, kb = subs_text(), back_row()
    elif act == "bots":
        text, kb = bots_text(), back_row()
    else:
        text, kb = main_text(), main_kb()
    try:
        await q.edit_message_text(text, reply_markup=kb)
    except Exception:
        pass  # "message is not modified" kabi xatolarni e'tiborsiz qoldiramiz
