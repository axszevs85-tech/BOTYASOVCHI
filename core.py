import os, time, sqlite3, logging

logging.basicConfig(level=logging.INFO)
for _n in ("httpx", "httpx2", "httpcore", "apscheduler", "aiohttp.access"):
    logging.getLogger(_n).setLevel(logging.WARNING)   # httpx loglarda bot tokenini ko'rsatib yuboradi


def _ids(name):
    return {int(x) for x in os.getenv(name, "").replace(" ", "").split(",") if x.isdigit()}


BOT_TOKEN = os.environ["BOT_TOKEN"]
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
RAILWAY_API_TOKEN = os.getenv("RAILWAY_API_TOKEN", "")
PROJECT_ID = os.getenv("USERBOTS_PROJECT_ID", "")   # foydalanuvchi botlari uchun ALOHIDA Railway loyihasi
ADMIN_IDS = _ids("ADMIN_IDS")
OPEN_MODE = os.getenv("OPEN_MODE", "0") == "1"      # 1 bo'lsa hamma foydalana oladi
MAX_BOTS = int(os.getenv("MAX_BOTS", "2"))          # bitta foydalanuvchi uchun bot limiti
AI_DAILY = int(os.getenv("AI_DAILY", "5"))          # kuniga AI orqali kod yozish limiti
MAX_CODE = 60000
CHAT_DAILY = int(os.getenv("CHAT_DAILY", "30"))     # kuniga AI suhbat / kod tekshiruvi limiti
MAX_TOTAL = int(os.getenv("MAX_TOTAL_BOTS", "50"))    # Railway sig'imi: barcha foydalanuvchi botlari soni
SUB_STARS = int(os.getenv("SUB_STARS", "1000"))      # obuna narxi (Telegram Stars, 60 kun)
SUPPORT = os.getenv("SUPPORT_CONTACT", "admin")     # to'lov bo'yicha murojaat (/paysupport)

# Railway Volume ulangan bo'lsa baza o'sha yerda saqlanadi (deploy'da o'chmaydi)
DB_PATH = os.getenv("DB_PATH") or os.path.join(os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "."), "builder.db")
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.row_factory = sqlite3.Row
def init_db():
    db.executescript("""
CREATE TABLE IF NOT EXISTS bots(id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, username TEXT,
  repo TEXT, service_id TEXT, env_id TEXT, created REAL);
CREATE TABLE IF NOT EXISTS allowed(uid INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS subs(uid INTEGER PRIMARY KEY, until REAL, charge TEXT, stopped INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS users(uid INTEGER PRIMARY KEY, username TEXT, name TEXT, first REAL, last REAL);
CREATE TABLE IF NOT EXISTS alerts(key TEXT PRIMARY KEY, ts REAL);
CREATE TABLE IF NOT EXISTS backups(bid INTEGER, ts REAL, code TEXT);
CREATE TABLE IF NOT EXISTS ai_usage(uid INTEGER, day TEXT, n INTEGER, PRIMARY KEY(uid, day));
CREATE TABLE IF NOT EXISTS chat_usage(uid INTEGER, day TEXT, n INTEGER, PRIMARY KEY(uid, day));
DELETE FROM bots WHERE service_id IS NULL;
INSERT OR IGNORE INTO users(uid, username, name, first, last)
  SELECT uid, '', '', 0, 0 FROM bots UNION SELECT uid, '', '', 0, 0 FROM subs UNION SELECT uid, '', '', 0, 0 FROM allowed;
""")


init_db()


def is_admin(uid):
    return uid in ADMIN_IDS


def is_allowed(uid):
    return db.execute("SELECT 1 FROM allowed WHERE uid=?", (uid,)).fetchone() is not None


def sub_until(uid):
    r = db.execute("SELECT until FROM subs WHERE uid=?", (uid,)).fetchone()
    return r["until"] if r else 0


def has_sub(uid):
    return sub_until(uid) > time.time()


def can_use(uid):
    return is_admin(uid) or OPEN_MODE or is_allowed(uid) or has_sub(uid)


def bots_of(uid):
    return db.execute("SELECT * FROM bots WHERE uid=? AND service_id IS NOT NULL ORDER BY id", (uid,)).fetchall()


def total_bots():
    return db.execute("SELECT COUNT(*) FROM bots WHERE service_id IS NOT NULL").fetchone()[0]


def create_block(uid):
    """None = bot yaratish mumkin; 'bots' = shaxsiy limit; 'total' = umumiy (Railway) sig'im to'lgan."""
    if is_admin(uid):
        return None
    if len(bots_of(uid)) >= MAX_BOTS:
        return "bots"
    if MAX_TOTAL and total_bots() >= MAX_TOTAL:
        return "total"
    return None


def can_create(uid):
    return create_block(uid) is None


def touch_user(uid, username, name):
    now = time.time()
    db.execute("INSERT INTO users(uid, username, name, first, last) VALUES(?,?,?,?,?) ON CONFLICT(uid) DO UPDATE SET "
               "username=excluded.username, name=excluded.name, last=excluded.last", (uid, username, name, now, now))
    db.commit()


def alert_due(key, cooldown):
    """Bir xil ogohlantirish adminga qayta-qayta kelmasligi uchun."""
    now = time.time()
    r = db.execute("SELECT ts FROM alerts WHERE key=?", (key,)).fetchone()
    if r and now - r["ts"] < cooldown:
        return False
    db.execute("INSERT INTO alerts(key, ts) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET ts=excluded.ts", (key, now))
    db.commit()
    return True


def ai_used_today():
    r = db.execute("SELECT SUM(n) FROM ai_usage WHERE day=?", (time.strftime("%Y-%m-%d"),)).fetchone()
    return r[0] or 0


def ai_allowed(uid):
    day = time.strftime("%Y-%m-%d")
    r = db.execute("SELECT n FROM ai_usage WHERE uid=? AND day=?", (uid, day)).fetchone()
    if r and r["n"] >= AI_DAILY and not is_admin(uid):
        return False
    db.execute("INSERT INTO ai_usage VALUES(?,?,1) ON CONFLICT(uid, day) DO UPDATE SET n=n+1", (uid, day))
    db.commit()
    return True


def chat_allowed(uid):
    day = time.strftime("%Y-%m-%d")
    r = db.execute("SELECT n FROM chat_usage WHERE uid=? AND day=?", (uid, day)).fetchone()
    if r and r["n"] >= CHAT_DAILY and not is_admin(uid):
        return False
    db.execute("INSERT INTO chat_usage VALUES(?,?,1) ON CONFLICT(uid, day) DO UPDATE SET n=n+1", (uid, day))
    db.commit()
    return True
    
