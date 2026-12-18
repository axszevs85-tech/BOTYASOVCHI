import json, time, hmac, hashlib, asyncio, logging, os
from urllib.parse import parse_qsl
from aiohttp import web
from telegram import MenuButtonWebApp, WebAppInfo
from core import *
from deploy import remove_bot
import pay, railway

HERE = os.path.dirname(os.path.abspath(__file__))
WEBAPP_URL = os.getenv("WEBAPP_URL", "")   # masalan https://botfabrika.up.railway.app


def verify_init(init_data):
    """Telegram initData imzosini tekshiradi, foydalanuvchi ma'lumotini qaytaradi."""
    try:
        d = dict(parse_qsl(init_data, keep_blank_values=True))
        got = d.pop("hash")
        check = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
        secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), got):
            return None
        if time.time() - int(d.get("auth_date", 0)) > 86400:
            return None
        return json.loads(d["user"])
    except Exception:
        return None


def err(msg, status=400):
    return web.json_response({"error": msg}, status=status)


def auth(request):
    return verify_init(request.headers.get("X-Init-Data", ""))


def access(uid):
    return "admin" if is_admin(uid) else "sub" if has_sub(uid) else "allowed" if is_allowed(uid) else "none"


async def index(request):
    return web.FileResponse(os.path.join(HERE, "index.html"))


async def api_me(request):
    u = auth(request)
    if not u:
        return err("Ruxsat yo'q", 401)
    uid = u["id"]
    rows = bots_of(uid)

    async def status(r):
        try:
            d = await asyncio.to_thread(railway.latest, r["service_id"])
            return d["status"] if d else ""
        except Exception:
            return "?"
    sts = await asyncio.gather(*(status(r) for r in rows))
    return web.json_response({
        "uid": uid, "name": u.get("first_name", ""), "is_admin": is_admin(uid), "access": access(uid),
        "until": sub_until(uid) or 0, "price": SUB_STARS, "max": MAX_BOTS,
        "bots": [{"id": r["id"], "username": r["username"], "status": s} for r, s in zip(rows, sts)]})


async def api_bot(request):
    u = auth(request)
    if not u:
        return err("Ruxsat yo'q", 401)
    b = await request.json()
    row = db.execute("SELECT * FROM bots WHERE id=?", (b.get("id"),)).fetchone()
    if not row or (row["uid"] != u["id"] and not is_admin(u["id"])):
        return err("Bot topilmadi", 404)
    act = b.get("act")
    try:
        if act == "logs":
            d = await asyncio.to_thread(railway.latest, row["service_id"])
            text = await asyncio.to_thread(railway.logs, d["id"], 60) if d else ""
            return web.json_response({"text": (text or "Log bo'sh.")[-6000:]})
        if act == "restart":
            await asyncio.to_thread(railway.redeploy, row["service_id"], row["env_id"])
        elif act == "stop":
            await asyncio.to_thread(railway.stop, row["service_id"])
        elif act == "delete":
            await asyncio.to_thread(remove_bot, row)
        else:
            return err("Noma'lum amal")
    except Exception as e:
        return err(str(e)[:200], 502)
    return web.json_response({"ok": True})


async def api_invoice(request):
    u = auth(request)
    if not u:
        return err("Ruxsat yo'q", 401)
    try:
        return web.json_response({"url": await asyncio.to_thread(pay.invoice_link, u["id"])})
    except Exception as e:
        return err(str(e)[:200], 502)


async def api_admin(request):
    u = auth(request)
    if not u or not is_admin(u["id"]):
        return err("Ruxsat yo'q", 403)
    now = time.time()
    rows = db.execute(
        "SELECT u.uid, u.name, u.username, (SELECT COUNT(*) FROM bots b WHERE b.uid=u.uid AND b.service_id IS NOT NULL) nb, "
        "(SELECT until FROM subs s WHERE s.uid=u.uid) su FROM users u ORDER BY u.last DESC LIMIT 300").fetchall()
    users = [{"uid": r["uid"], "name": r["name"] or "-", "username": r["username"] or "", "bots": r["nb"],
              "tag": "Obuna" if r["su"] and r["su"] > now else "Ruxsat" if is_allowed(r["uid"]) else "Oddiy"} for r in rows]
    subs = db.execute("SELECT COUNT(*) FROM subs WHERE until>?", (now,)).fetchone()[0]
    return web.json_response({"users": users, "stats": {
        "users": db.execute("SELECT COUNT(*) FROM users").fetchone()[0], "subs": subs, "income": subs * SUB_STARS,
        "ai": ai_used_today(), "bots": total_bots(), "max_total": MAX_TOTAL}})


async def start_web(app):
    """bot.py: Application.builder()...post_init(webapp.start_web)"""
    w = web.Application()
    w.add_routes([web.get("/", index), web.get("/api/me", api_me), web.post("/api/bot", api_bot),
                  web.get("/api/invoice", api_invoice), web.get("/api/admin", api_admin)])
    runner = web.AppRunner(w)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", "8080"))).start()
    if WEBAPP_URL:
        try:
            await app.bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="BotFabrika", web_app=WebAppInfo(url=WEBAPP_URL)))
        except Exception:
            logging.exception("Menyu tugmasi o'rnatilmadi")
