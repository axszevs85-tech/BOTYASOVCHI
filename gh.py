import base64, requests
from core import GITHUB_TOKEN

API = "https://api.github.com"


def _h():
    return {"Authorization": f"Bearer {GITHUB_TOKEN}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"}


def _ok(r):
    if r.status_code >= 300:
        raise RuntimeError(f"GitHub {r.status_code}: {r.text[:200]}")
    return r


def create_repo(name):
    r = _ok(requests.post(f"{API}/user/repos", headers=_h(), timeout=30,
                          json={"name": name, "private": True, "description": "Telegram user bot"}))
    return r.json()["full_name"]


def put_file(repo, path, text, msg):
    url = f"{API}/repos/{repo}/contents/{path}"
    old = requests.get(url, headers=_h(), timeout=30)
    body = {"message": msg, "content": base64.b64encode(text.encode()).decode()}
    if old.status_code == 200:
        body["sha"] = old.json()["sha"]
    _ok(requests.put(url, headers=_h(), json=body, timeout=30))


def delete_repo(repo):
    _ok(requests.delete(f"{API}/repos/{repo}", headers=_h(), timeout=30))


def get_file(repo, path):
    r = _ok(requests.get(f"{API}/repos/{repo}/contents/{path}", headers=_h(), timeout=30))
    return base64.b64decode(r.json()["content"]).decode("utf-8", "replace")
    
