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
        tree = ast.parse(code)
    except SyntaxError as e:
        return False, f"Sintaksis xatosi: {e.lineno}-qator, {e.msg}", []
    if re.search(r"\bUpdater\s*\(|\bFilters\.|use_context", code):
        return False, "Kod eski (v13) uslubida. v21 ishlating: Application.builder(), filters (kichik harf), async def.", []
    if "run_polling" not in code:
        return False, "Kod oxirida app.run_polling() bo'lishi kerak.", []
    bad = inspect_tree(tree)
    if bad:
        return False, f"Xavfsizlik tekshiruvi: {bad}", []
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


ALLOWED = {"os", "io", "re", "json", "time", "datetime", "random", "math", "asyncio", "logging", "sqlite3",
           "collections", "html", "urllib", "typing", "uuid", "hashlib", "dataclasses", "enum", "functools",
           "itertools", "string", "csv", "zoneinfo", "contextlib", "calendar", "decimal", "telegram", "aiohttp",
           "httpx", "requests", "bs4", "PIL", "pytz", "dateutil", "aiosqlite"}
BAD_NAMES = {"eval", "exec", "compile", "__import__", "globals", "locals", "vars", "setattr", "delattr",
             "breakpoint", "input", "__builtins__"}
BAD_ATTRS = {"os", "sys", "builtins", "subprocess", "system", "popen", "modules", "create_subprocess_exec",
             "create_subprocess_shell", "open_connection", "start_server", "load_extension",
             "enable_load_extension"}
ENV_OK = {"BOT_TOKEN", "OWNER_ID"}


def _const(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def inspect_tree(tree):
    """Xavfli joy topilsa sababini, aks holda None qaytaradi."""
    parent = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""]
            for m in mods:
                if m.split(".")[0] not in ALLOWED:
                    return f"ruxsat etilmagan modul: {m}"
            if isinstance(n, ast.ImportFrom) and (n.module == "os" or any(a.name in BAD_ATTRS or a.name == "*" for a in n.names)):
                return "xavfli import"
            if isinstance(n, ast.Import) and any(a.name.split(".")[0] == "os" and a.asname for a in n.names):
                return "os ni boshqa nomga o'tkazish"
        elif isinstance(n, ast.Name):
            if n.id in BAD_NAMES:
                return f"{n.id} ishlatish"
            p = parent.get(n)
            if n.id == "os" and not (isinstance(p, ast.Attribute) and p.attr in ("environ", "getenv", "path")):
                return "os modulidan faqat environ, getenv, path mumkin"
            if n.id == "getattr":
                key = _const(p.args[1]) if isinstance(p, ast.Call) and p.func is n and len(p.args) > 1 else None
                if key is None or key.startswith("_") or key in BAD_ATTRS:
                    return "xavfli getattr"
        elif isinstance(n, ast.Attribute):
            owner_is_os = isinstance(n.value, ast.Name) and n.value.id == "os"
            if n.attr in BAD_ATTRS or (n.attr.startswith("__") and n.attr != "__name__"):
                return f"xavfli atribut: {n.attr}"
            if owner_is_os and n.attr in ("environ", "getenv"):
                p = parent.get(n)
                key = None
                if n.attr == "getenv" and isinstance(p, ast.Call) and p.args:
                    key = _const(p.args[0])
                elif isinstance(p, ast.Subscript):
                    key = _const(p.slice)
                elif isinstance(p, ast.Attribute) and p.attr == "get":
                    call = parent.get(p)
                    if isinstance(call, ast.Call) and call.args:
                        key = _const(call.args[0])
                if key not in ENV_OK:
                    return "faqat BOT_TOKEN va OWNER_ID o'qish mumkin"
        elif _const(n) is not None:
            if any(x in n.value for x in ("/proc", "/etc/", "../")):
                return "tizim yo'llariga murojaat"
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open" and n.args:
            if (_const(n.args[0]) or "").startswith("/"):
                return "tizim faylini ochish"
    return None


def requirements(code):
    m = re.search(r"^#\s*requirements:\s*(.+)$", code, re.M)
    return [p for p in re.split(r"[,\s]+", m.group(1).strip().lower()) if p in PKGS] if m else []


def make_requirements(reqs):
    return "\n".join(["python-telegram-bot[job-queue]>=21,<23", *sorted(set(reqs))]) + "\n"

    
