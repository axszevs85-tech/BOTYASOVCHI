"""Erkin AI suhbat: AI bilan gaplashib bot yaratish va o'zgartirish."""
import io, re, asyncio, logging, requests
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as K
from core import *
from aigen import ask_ai, fix_code, review, CODE_MODEL, GEN
from codecheck import check, strip_fences, TOKEN_RE

FENCE = re.compile(r"```(?:python|py)?[ \t]*\n(.*?)```", re.S)
SYS = ("Sen BotFabrika ichidagi aqlli va samimiy AI yordamchisan. Foydalanuvchi bilan uning tilida tabiiy suhbatlash: "
       "savollariga javob ber, g'oyasini aniqlashtir, maslahat ber. Bot kerak bo'lsa va talab tushunarli bo'lsa, "
       "bitta ```python blok ichida TO'LIQ main.py yoz (o'zgartirishda ham to'liq) va qisqa tushuntir. "
       "Aniq bo'lmasa, avval bitta savol ber. Zararli botlarni (spam, fishing, hujum) rad et. "
       "Deployni o'zing qilmaysan: tizim tugma ko'rsatadi. Token so'rama, tizim o'zi so'raydi.\n\n"
       "Quyidagilar faqat kod uchun qoidalar:\n" + GEN.split("Qoidalar:", 1)[1])


async def send_long(msg, text):
    for i in range(0, len(text), 4000):
        await msg.reply_text(text[i:i + 4000])


async def take_token(msg, f, tok):
    try:
        await msg.delete()   # token chatda qolmasin
    except Exception:
        pass
    if tok == BOT_TOKEN:
        return await msg.reply_text("Bu token mumkin emas.")
    try:
        r = await asyncio.to_thread(lambda: requests.get(f"https://api.telegram.org/bot{tok}/getMe", timeout=10).json())
    except Exception:
        return await msg.reply_text("Tokenni tekshirib bo'lmadi, qayta yuboring.")
    if not r.get("ok"):
        return await msg.reply_text("Bu token ishlamadi.")
    f.update(token=tok, username=r["result"]["username"])
    if f.get("code"):
        return await offer(msg, f)
    await msg.reply_text(f"✅ @{f['username']} ulandi. Bot nima qilsin?")


async def offer(msg, f):
    f["step"] = "confirm"
    if f.get("bot_id"):
        btn = B("♻️ Botni yangilash", callback_data="chatup")
    elif f.get("token"):
        btn = B("🚀 Ishga tushirish", callback_data="deploy")
    else:
        f["step"] = "chat"
        return await msg.reply_text("Kod tayyor ✅ Endi @BotFather → /newbot dan olgan tokenni yuboring.")
    await msg.reply_text("Kod tayyor va tekshirildi ✅", reply_markup=K([[btn]]))


async def talk(msg, user, f, text):
    found = TOKEN_RE.search(text)
    if found:
        return await take_token(msg, f, found.group(0))   # token AI'ga yuborilmaydi
    if not text.strip():
        return
    if f.get("busy"):
        return await msg.reply_text("⏳ Oldingi javobni kuting.")
    if not chat_allowed(user.id):
        return await msg.reply_text("Bugungi suhbat limiti tugadi. Ertaga davom etamiz.")
    f["busy"], f["step"] = True, "chat"
    hist = f.setdefault("hist", [])
    hist.append({"role": "user", "content": text[:20000]})
    wait = await msg.reply_text("⏳ O'ylayapman...")
    try:
        system = SYS + (f"\n\nHozirgi main.py:\n{f['code']}" if f.get("code") else "")
        msgs = hist[-12:]
        while msgs[0]["role"] != "user":
            msgs = msgs[1:]
        ans = await asyncio.to_thread(ask_ai, system, msgs, 8000, CODE_MODEL)
        m = FENCE.search(ans)
        talk_text = FENCE.sub("", ans).strip()
        hist.append({"role": "assistant", "content": talk_text or "Kodni yozdim."})
        del hist[:-12]
        await wait.delete()
        if talk_text:
            await send_long(msg, talk_text)
        if m:
            await handle_code(msg, f, strip_fences(m.group(1)))
    except Exception:
        logging.exception("chat")
        if hist and hist[-1]["role"] == "user":
            hist.pop()
        await msg.reply_text("AI javob bermadi. Birozdan keyin qayta yozing.")
    finally:
        f["busy"] = False


async def handle_code(msg, f, code):
    wait = await msg.reply_text("🔎 Kod tekshirilmoqda...")
    ok, why, reqs = check(code)
    for _ in range(2):
        if ok:
            break
        code = await asyncio.to_thread(fix_code, code, why)
        ok, why, reqs = check(code)
    if ok:
        ok, why = await asyncio.to_thread(review, code)
    await wait.delete()
    if not ok:
        return await msg.reply_text(f"❌ Kod tekshiruvdan o'tmadi: {why}")
    f.update(code=code, reqs=reqs)
    await msg.reply_document(io.BytesIO(code.encode()), filename="main.py")
    await offer(msg, f)
    
