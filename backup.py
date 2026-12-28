"""Volume'siz saqlash: baza admin chatida qadalgan builder.db faylida turadi."""
import os, io, hashlib, logging, sqlite3, tempfile, asyncio
from telegram.error import BadRequest
from core import db, ADMIN_IDS, init_db

NAME = "builder.db"
TABLES = ("bots", "subs", "allowed", "backups")
_last = None
_lock = asyncio.Lock()


def _rows():
    return [[tuple(r) for r in db.execute(f"SELECT * FROM {t}")] for t in TABLES]


def _sign():
    return hashlib.sha256(repr(_rows()).encode()).hexdigest()


async def _pinned(bot, admin):
    msg = (await bot.get_chat(admin)).pinned_message
    return msg if msg and msg.document and msg.document.file_name == NAME else None


async def restore(bot):
    """Baza bo'sh bo'lsa, oxirgi nusxadan tiklaydi. Tarmoq xatosida bot ishga tushmaydi (nusxa buzilmasin)."""
    global _last
    if not ADMIN_IDS or any(_rows()):
        return
    try:
        msg = await _pinned(bot, min(ADMIN_IDS))
    except BadRequest:
        logging.warning("Admin botga /start bosmagan, nusxa tekshirilmadi")
        return
    if not msg:
        logging.warning("Qadalgan nusxa topilmadi")
        return
    data = await (await msg.document.get_file()).download_as_bytearray()
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, NAME)
        with open(path, "wb") as f:
            f.write(data)
        src = sqlite3.connect(path)
        src.backup(db)
        src.close()
        init_db()   # eski nusxada yangi jadvallar bo'lmasligi mumkin
    _last = _sign()
    logging.info("Baza nusxadan tiklandi")


async def save(bot):
    """Muhim ma'lumot o'zgargan bo'lsa, admin chatga yangi nusxa yuboradi."""
    global _last
    async with _lock:
        if not ADMIN_IDS or not any(_rows()):
            return   # bo'sh baza eski nusxani almashtirmasin
        sign = _sign()
        if sign == _last:
            return
        admin = min(ADMIN_IDS)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, NAME)
                dst = sqlite3.connect(path)
                db.backup(dst)
                dst.close()
                with open(path, "rb") as f:
                    data = io.BytesIO(f.read())
            old = await _pinned(bot, admin)
            msg = await bot.send_document(admin, data, filename=NAME, disable_notification=True,
                                          caption="Baza nusxasi. O'chirmang va boshqa xabar qadamang!")
            await bot.pin_chat_message(admin, msg.message_id, disable_notification=True)
            _last = sign
        except Exception:
            logging.exception("Nusxa saqlanmadi")
            return
        if old:
            try:
                await bot.delete_message(admin, old.message_id)
            except BadRequest:
                pass


async def job(ctx):
    await save(ctx.bot)

    
