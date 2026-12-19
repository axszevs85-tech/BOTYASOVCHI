import time, asyncio
from core import db
import gh
from aigen import edit_code, review
from codecheck import check
from deploy import update_code


async def ai_edit(row, instruction):
    """Botning joriy kodini AI o'zgartiradi, tekshiradi va saqlaydi. Kod foydalanuvchiga ko'rsatilmaydi.
    Qaytaradi: (ok, xabar). Muvaffaqiyatsiz bo'lsa, bot o'zgarmaydi."""
    old = await asyncio.to_thread(gh.get_file, row["repo"], "main.py")
    new = await asyncio.to_thread(edit_code, old, instruction)
    if new.strip() == old.strip():
        return False, "AI bu talabni bajara olmadi (o'zgarish topilmadi). Boshqacha, aniqroq yozib ko'ring. Bot o'zgarmadi."
    ok, why, reqs = check(new)
    if ok:
        try:
            ok, why = await asyncio.to_thread(review, new)
            why = why or "Xavfsizlik tekshiruvidan o'tmadi."
        except Exception:
            ok, why = False, "Tekshiruv ishlamadi, birozdan keyin urinib ko'ring."
    if not ok:
        return False, f"{why} Bot o'zgarmadi."
    db.execute("INSERT INTO backups(bid, ts, code) VALUES(?,?,?)", (row["id"], time.time(), old))
    db.execute("DELETE FROM backups WHERE bid=? AND ts NOT IN (SELECT ts FROM backups WHERE bid=? ORDER BY ts DESC LIMIT 5)",
               (row["id"], row["id"]))
    db.commit()
    await asyncio.to_thread(update_code, row, new, reqs)
    return True, "OK"


async def ai_revert(row):
    """Oxirgi AI o'zgarishini qaytaradi."""
    b = db.execute("SELECT ts, code FROM backups WHERE bid=? ORDER BY ts DESC LIMIT 1", (row["id"],)).fetchone()
    if not b:
        return False, "Qaytariladigan o'zgarish yo'q."
    ok, why, reqs = check(b["code"])
    await asyncio.to_thread(update_code, row, b["code"], reqs if ok else [])
    db.execute("DELETE FROM backups WHERE bid=? AND ts=?", (row["id"], b["ts"]))
    db.commit()
    return True, "OK"
    
