import re, ast
from core import MAX_CODE

PKGS = {"requests", "aiohttp", "httpx", "beautifulsoup4", "pillow", "pytz", "python-dateutil", "aiosqlite"}
BANNED = [
    (r"\bsubprocess\b", "subprocess"),
    (r"os\s*\.\s*(system|popen|exec\w*|spawn\w*)", "os.system"),
    (r"(?<![\w.])(eval|exec|compile)\s*\(", "eval/exec"),
    (r"__import__", "__import__"),
    (r"\b(ctypes|multiprocessing|pty|socket|paramiko)\b", "xavfli modul"),
    (r"os\s*\.\s*environ\s*\.\s*(items|copy|keys|values)|dict\s*\(\s*os\s*\.\s*environ", "muhit o'zgaruvchilarini yig'ish"),
    (r"RAILWAY_|GITHUB_TOKEN|ANTHROPIC|OLLAMA", "begona kalitlarga murojaat"),
    (r"xmrig|stratum\+|cryptonight|minerd", "mining"),
    (r"rmtree|/etc/passwd|\.ssh", "tizim fayllari"),
]
TOKEN_RE = re.compile(r"\b\d{8,12}:[A-Za-z0-9_-]{30,}\b")


def strip_fences(t):
    t = (t or "").strip()
    t = re.sub(r"^```[a-zA-Z]*\n", "", t)
    return re.sub(r"\n```\s*$", "", t).strip()


def check(code):
    """(ok, xabar, paketlar ro'yxati)"""
    if len(code) > MAX_CODE:
        return False, "Kod juda katta (60 KB dan oshmasin).", []
    if TOKEN_RE.search(code):
        return False, "Kodda bot tokeni yozilgan! Tokenni kodga yozmang, os.environ['BOT_TOKEN'] ishlating.", []
    if "BOT_TOKEN" not in code:
        return False, "Kod tokenni os.environ['BOT_TOKEN'] dan olishi kerak.", []
    try:
        ast.parse(code)
    except SyntaxError as e:
        return False, f"Sintaksis xatosi: {e.lineno}-qator, {e.msg}", []
    if re.search(r"\bUpdater\s*\(|\bFilters\.|use_context", code):
        return False, "Kod eski (v13) uslubida. v21 ishlating: Application.builder(), filters (kichik harf), async def.", []
    if "run_polling" not in code:
        return False, "Kod oxirida app.run_polling() bo'lishi kerak.", []
    for pat, name in BANNED:
        if re.search(pat, code, re.I):
            return False, f"Taqiqlangan narsa: {name}", []
    reqs = []
    m = re.search(r"^#\s*requirements:\s*(.+)$", code, re.M)
    if m:
        for p in re.split(r"[,\s]+", m.group(1).strip().lower()):
            if p.startswith("python-telegram-bot"):
                continue
            if p and p not in PKGS:
                return False, f"Ruxsat etilmagan paket: {p}. Ruxsat: {', '.join(sorted(PKGS))}", []
            if p:
                reqs.append(p)
    return True, "OK", reqs


def make_requirements(reqs):
    return "\n".join(["python-telegram-bot[job-queue]>=21,<23", *sorted(set(reqs))]) + "\n"
    
