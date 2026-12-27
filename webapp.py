import json, time, hmac, hashlib, asyncio, logging, os, re, secrets, requests
from types import SimpleNamespace
from urllib.parse import parse_qsl
from aiohttp import web
from telegram import MenuButtonWebApp, WebAppInfo
from core import *
from deploy import remove_bot, create_bot, update_code, save_backup
from categories import CATS, build
from aigen import generate_checked, fix_code, review
from codecheck import check
import pay, railway, gh, admin, flow
from aiedit import ai_edit, ai_revert

HERE = os.path.dirname(os.path.abspath(__file__))
WEBAPP_URL = os.getenv("WEBAPP_URL", "")   # masalan https://botfabrika.up.railway.app
TOK = re.compile(r"^\d{6,12}:[\w-]{30,}$")


def verify_init(init_data):
    """Telegram initData imzosini tekshiradi, foydalanuvchi ma'lumotini qaytaradi."""
    try:
        d = dict(parse_qsl(init_data, keep_blank_values=True))
        got = d.pop("hash")
        check_s = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
        secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(hmac.new(secret, check_s.encode(), hashlib.sha256).hexdigest(), got):
            return None
        if time.time() - int(d.get("auth_date", 0)) > 86400:
            return None
        return json.loads(d["user"])
    except Exception:
        return None


def err(msg, status=400, **extra):
    return web.json_response({"error": msg, **extra}, status=status)


def auth(request):
    return verify_init(request.headers.get("X-Init-Data", ""))


def who(u):
    name = f"{u.get('first_name', '')} {u.get('last_name', '')}".strip() or str(u["id"])
    return SimpleNamespace(id=u["id"], username=u.get("username"), full_name=name)


def access(uid):
    return "admin" if is_admin(uid) else "sub" if has_sub(uid) else "allowed" if is_allowed(uid) else "none"


def gate(request, need_use=True):
    u = auth(request)
    if not u:
        return None, err("Ruxsat yo'q", 401)
    if need_use and not can_use(u["id"]):
        return None, err("Avval obuna oling.", 402)
    return u, None


def owned(u, bid):
    row = db.execute("SELECT * FROM bots WHERE id=?", (bid,)).fetchone()
    return row if row and (row["uid"] == u["id"] or is_admin(u["id"])) else None


async def vet(code):
    """Qoidalar + AI xavfsizlik tekshiruvi. (ok, sabab, paketlar, AI tuzata oladimi)"""
    ok, why, reqs = check(code)
    if not ok:
        return False, why, [], True
    try:
        ok, why = await asyncio.to_thread(review, code)
    except Exception:
        logging.exception("review")
        return False, "Tekshiruv ishlamadi, birozdan keyin urinib ko'ring.", [], False
    return ok, (why or "Kod xavfsizlik tekshiruvidan o'tmadi."), reqs, True


JOBS, TASKS = {}, set()


def bg(handler):
    """Uzoq ishni fonda bajaradi: so'rov darrov job id qaytaradi, natijani /api/job orqali olinadi.
    (Telegram oynasida uzoq ushlab turilgan so'rovlar uzilib, 'Failed to fetch' chiqardi.)"""
    async def wrapper(request):
        u = auth(request)
        if not u:
            return err("Ruxsat yo'q", 401)
        await request.read()          # tanani oldindan o'qib, keshlaymiz
        now = time.time()
        for k in [k for k, j in JOBS.items() if now - j["t"] > 1800]:
            JOBS.pop(k, None)
        jid = secrets.token_hex(8)
        JOBS[jid] = {"uid": u["id"], "t": now, "done": False}

        async def run():
            try:
                r = await handler(request)
                JOBS[jid].update(done=True, status=r.status, body=json.loads(r.text or "{}"))
            except Exception as ex:
                logging.exception("job")
                JOBS[jid].update(done=True, status=500, body={"error": str(ex)[:200]})
        t = asyncio.create_task(run())
        TASKS.add(t)
        t.add_done_callback(TASKS.discard)
        return web.json_response({"job": jid})
    return wrapper


async def api_job(request):
    u = auth(request)
    j = JOBS.get(request.query.get("id", ""))
    if not u or not j or j["uid"] != u["id"]:
        return err("Topilmadi", 404)
    if not j["done"]:
        return web.json_response({"pending": True}, status=202)
    return web.json_response(j["body"], status=j["status"])


async def index(request):
    r = web.FileResponse(os.path.join(HERE, "index.html"))
    r.headers["Cache-Control"] = "no-cache"
    return r


async def api_help(request):
    return web.json_response({"text": flow.HELP, "template": flow.TEMPLATE})


async def api_me(request):
    u, e = gate(request, False)
    if e:
        return e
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
    u, e = gate(request, False)
    if e:
        return e
    b = await request.json()
    row = owned(u, b.get("id"))
    if not row:
        return err("Bot topilmadi", 404)
    act = b.get("act")
    if act == "restart" and not can_use(u["id"]):
        return err("Avval obuna oling.", 402)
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
    except Exception as ex:
        return err(str(ex)[:200], 502)
    return web.json_response({"ok": True})


async def api_invoice(request):
    u, e = gate(request, False)
    if e:
        return e
    try:
        return web.json_response({"url": await asyncio.to_thread(pay.invoice_link, u["id"])})
    except Exception as ex:
        return err(str(ex)[:200], 502)


async def api_token(request):
    u, e = gate(request)
    if e:
        return e
    tok = ((await request.json()).get("token") or "").strip()
    if not TOK.match(tok) or tok == BOT_TOKEN:
        return err("Token noto'g'ri. @BotFather bergan to'liq tokenni yuboring.")
    r = await asyncio.to_thread(lambda: requests.get(f"https://api.telegram.org/bot{tok}/getMe", timeout=10).json())
    if not r.get("ok"):
        return err("Bu token ishlamadi. Qayta tekshiring.")
    return web.json_response({"username": r["result"]["username"]})


async def ai_gate(request, u):
    if not ai_allowed(u["id"]):
        await admin.limit_hit(request.app["bot"], who(u), "ai")
        return err("Bugungi AI limiti tugadi. Kodni o'zingiz yozing yoki ertaga urining.", 429)


async def api_gen(request):
    u, e = gate(request)
    if e:
        return e
    desc = ((await request.json()).get("desc") or "").strip()[:2000]
    if len(desc) < 5:
        return err("Bot nima qilishini batafsilroq yozing.")
    if (lim := await ai_gate(request, u)):
        return lim
    try:
        return web.json_response({"code": await asyncio.to_thread(generate_checked, desc)})
    except Exception as ex:
        logging.exception("gen")
        return err(f"AI xatosi: {str(ex)[:200]}", 502)


async def api_fix(request):
    u, e = gate(request)
    if e:
        return e
    b = await request.json()
    if (lim := await ai_gate(request, u)):
        return lim
    try:
        return web.json_response({"code": await asyncio.to_thread(fix_code, b.get("code") or "", b.get("note") or "")})
    except Exception as ex:
        logging.exception("fix")
        return err(f"AI xatosi: {str(ex)[:200]}", 502)


async def api_create(request):
    u, e = gate(request)
    if e:
        return e
    b, bot = await request.json(), request.app["bot"]
    tok, code = (b.get("token") or "").strip(), b.get("code") or ""
    why = create_block(u["id"])
    if why:
        await admin.limit_hit(bot, who(u), why)
        return err("Hozir yangi botlar uchun joy qolmagan. Birozdan keyin urinib ko'ring." if why == "total"
                   else f"Limit: {MAX_BOTS} ta bot. Eskisini o'chiring.", 403)
    if not TOK.match(tok) or tok == BOT_TOKEN:
        return err("Token noto'g'ri.")
    r = await asyncio.to_thread(lambda: requests.get(f"https://api.telegram.org/bot{tok}/getMe", timeout=10).json())
    if not r.get("ok"):
        return err("Bu token ishlamadi.")
    cat, used_ai = b.get("cat"), True
    if cat:
        wish = (b.get("wish") or "").strip()
        if cat not in CATS or (cat == "boshqa" and len(wish) < 5):
            return err("Kategoriyani tanlang va botni batafsilroq tasvirlang.")
        if (wish or cat == "boshqa") and (lim := await ai_gate(request, u)):
            return lim
        code, used_ai = await asyncio.to_thread(build, cat, wish)
    if not cat and not chat_allowed(u["id"]):
        return err("Bugungi tekshiruv limiti tugadi.", 429)
    if used_ai:
        ok, why, reqs, fx = await vet(code)
    else:
        ok, why, reqs = check(code)
        fx = False
    if not ok:
        return err(why, 422, fixable=fx and not cat)
    username = r["result"]["username"]
    try:
        bid = await asyncio.to_thread(create_bot, u["id"], username, tok, code, reqs)
    except Exception as ex:
        logging.exception("create")
        hint = "\nRailway balansi yoki limitini tekshiring." if "Railway" in str(ex) else ""
        await admin.notify(bot, f"❗ Bot yaratib bo'lmadi (user {u['id']}): {str(ex)[:300]}{hint}", "deployfail", 3600)
        return err(f"Yaratib bo'lmadi: {str(ex)[:250]}", 502)
    await admin.capacity_check(bot)
    return web.json_response({"id": bid, "username": username})


async def api_code(request):
    u, e = gate(request, False)
    if e:
        return e
    row = owned(u, (await request.json()).get("id"))
    if not row:
        return err("Bot topilmadi", 404)
    try:
        return web.json_response({"code": await asyncio.to_thread(gh.get_file, row["repo"], "main.py")})
    except Exception as ex:
        return err(f"Kodni o'qib bo'lmadi: {str(ex)[:200]}", 502)


async def api_update(request):
    u, e = gate(request)
    if e:
        return e
    b = await request.json()
    row = owned(u, b.get("id"))
    if not row:
        return err("Bot topilmadi", 404)
    code = b.get("code") or ""
    if not chat_allowed(u["id"]):
        return err("Bugungi tekshiruv limiti tugadi.", 429)
    ok, why, reqs, fx = await vet(code)
    if not ok:
        return err(why, 422, fixable=fx)
    try:
        await asyncio.to_thread(save_backup, row)
        await asyncio.to_thread(update_code, row, code, reqs)
    except Exception as ex:
        return err(f"Xatolik: {str(ex)[:250]}", 502)
    return web.json_response({"ok": True})


async def api_ai_edit(request):
    u, e = gate(request)
    if e:
        return e
    b = await request.json()
    row = owned(u, b.get("id"))
    if not row:
        return err("Bot topilmadi", 404)
    note = (b.get("note") or "").strip()
    if len(note) < 5:
        return err("Nimani o'zgartirishni batafsilroq yozing.")
    if (lim := await ai_gate(request, u)):
        return lim
    try:
        ok, msg = await ai_edit(row, note)
    except Exception as ex:
        logging.exception("ai_edit")
        return err(f"Xatolik: {str(ex)[:200]}. Bot o'zgarmadi.", 502)
    return web.json_response({"ok": True}) if ok else err(msg, 422)


async def api_revert(request):
    u, e = gate(request)
    if e:
        return e
    row = owned(u, (await request.json()).get("id"))
    if not row:
        return err("Bot topilmadi", 404)
    try:
        ok, msg = await ai_revert(row)
    except Exception as ex:
        return err(f"Xatolik: {str(ex)[:200]}", 502)
    return web.json_response({"ok": True}) if ok else err(msg, 422)


async def api_admin_allow(request):
    u = auth(request)
    if not u or not is_admin(u["id"]):
        return err("Ruxsat yo'q", 403)
    b = await request.json()
    uid = int(b.get("uid"))
    if b.get("on"):
        db.execute("INSERT OR IGNORE INTO allowed VALUES(?)", (uid,))
    else:
        db.execute("DELETE FROM allowed WHERE uid=?", (uid,))
    db.commit()
    return web.json_response({"ok": True})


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
    bots = [{"id": r["id"], "username": r["username"], "uid": r["uid"], "owner": r["name"] or "-"} for r in db.execute(
        "SELECT b.id, b.username, b.uid, u.name FROM bots b LEFT JOIN users u ON u.uid=b.uid "
        "WHERE b.service_id IS NOT NULL ORDER BY b.id DESC LIMIT 100").fetchall()]
    subs = db.execute("SELECT COUNT(*) FROM subs WHERE until>?", (now,)).fetchone()[0]
    return web.json_response({"users": users, "bots": bots, "stats": {
        "users": db.execute("SELECT COUNT(*) FROM users").fetchone()[0], "subs": subs, "income": subs * SUB_STARS,
        "ai": ai_used_today(), "bots": total_bots(), "max_total": MAX_TOTAL}})


async def start_web(app):
    """bot.py: Application.builder()...post_init(webapp.start_web)"""
    w = web.Application()
    w["bot"] = app.bot
    w.add_routes([web.get("/", index), web.get("/api/help", api_help), web.get("/api/me", api_me),
                  web.post("/api/bot", api_bot), web.get("/api/invoice", api_invoice),
                  web.post("/api/token", api_token), web.post("/api/gen", bg(api_gen)), web.post("/api/fix", bg(api_fix)), web.get("/api/job", api_job),
                  web.post("/api/create", bg(api_create)), web.post("/api/code", api_code), web.post("/api/update", bg(api_update)),
                  web.post("/api/ai_edit", bg(api_ai_edit)), web.post("/api/revert", api_revert),
                  web.post("/api/admin_allow", api_admin_allow), web.get("/api/admin", api_admin)])
    runner = web.AppRunner(w)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", "8080"))).start()
    if WEBAPP_URL:
        try:
            await app.bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="BotFabrika", web_app=WebAppInfo(url=WEBAPP_URL)))
        except Exception:
            logging.exception("Menyu tugmasi o'rnatilmadi")


            
