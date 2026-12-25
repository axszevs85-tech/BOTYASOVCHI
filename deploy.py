import time, threading
from core import db, MAX_BOTS, is_admin
from codecheck import make_requirements
import gh, railway

PROCFILE = "worker: python main.py\n"
_lock = threading.Lock()


def create_bot(uid, username, token, code, reqs):
    """Repo yaratadi, fayllarni yuklaydi, Railway xizmatini ochadi. Xato bo'lsa hammasini tozalaydi."""
    with _lock:   # ketma-ket bosishda limitdan oshib ketmaslik uchun
        n = db.execute("SELECT COUNT(*) FROM bots WHERE uid=?", (uid,)).fetchone()[0]
        if n >= MAX_BOTS and not is_admin(uid):
            raise RuntimeError(f"Limit: {MAX_BOTS} ta bot.")
        cur = db.execute("INSERT INTO bots(uid, username, created) VALUES(?,?,?)", (uid, username, time.time()))
        db.commit()
    bid = cur.lastrowid
    name, repo, svc, env = f"ub{bid}", None, None, None
    try:
        repo = gh.create_repo(name)
        gh.put_file(repo, "main.py", code, "bot kodi")
        gh.put_file(repo, "requirements.txt", make_requirements(reqs), "requirements")
        gh.put_file(repo, "Procfile", PROCFILE, "procfile")
        svc, env = railway.create_service(name, repo, token, uid)
        db.execute("UPDATE bots SET repo=?, service_id=?, env_id=? WHERE id=?", (repo, svc, env, bid))
        db.commit()
        return bid
    except Exception:
        for fn, args in ((railway.delete_service, (svc, env)), (gh.delete_repo, (repo,))):
            if args[0]:
                try:
                    fn(*args)
                except Exception:
                    pass
        db.execute("DELETE FROM bots WHERE id=?", (bid,))
        db.commit()
        raise


def update_code(bot_row, code, reqs):
    gh.put_file(bot_row["repo"], "main.py", code, "kod yangilandi")
    gh.put_file(bot_row["repo"], "requirements.txt", make_requirements(reqs), "requirements")


def save_backup(bot_row):
    """Qo'lda yangilashdan oldin eski kodni saqlaydi."""
    old = gh.get_file(bot_row["repo"], "main.py")
    db.execute("INSERT INTO backups(bid, ts, code) VALUES(?,?,?)", (bot_row["id"], time.time(), old))
    db.execute("DELETE FROM backups WHERE bid=? AND ts NOT IN (SELECT ts FROM backups WHERE bid=? ORDER BY ts DESC LIMIT 5)",
               (bot_row["id"], bot_row["id"]))
    db.commit()


def remove_bot(bot_row):
    """Xato bo'lsa yozuv bazada qoladi, keyin qayta urinish mumkin."""
    for fn, args in ((railway.delete_service, (bot_row["service_id"], bot_row["env_id"])), (gh.delete_repo, (bot_row["repo"],))):
        try:
            fn(*args)
        except Exception as e:
            text = str(e).lower()
            if "not found" not in text and "404" not in text:
                raise
    db.execute("DELETE FROM bots WHERE id=?", (bot_row["id"],))
    db.commit()


def wait_ready(service_id, timeout=240):
    end, st = time.time() + timeout, None
    while time.time() < end:
        d = railway.latest(service_id)
        st = d["status"] if d else None
        if st in ("SUCCESS", "FAILED", "CRASHED"):
            return st
        time.sleep(10)
    return st or "UNKNOWN"
    
