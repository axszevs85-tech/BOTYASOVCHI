import time, requests
from core import RAILWAY_API_TOKEN, PROJECT_ID

URL = "https://backboard.railway.com/graphql/v2"
_env = None


def gql(query, variables=None):
    r = requests.post(URL, json={"query": query, "variables": variables or {}}, timeout=30,
                      headers={"Authorization": f"Bearer {RAILWAY_API_TOKEN}", "Content-Type": "application/json"})
    try:
        j = r.json()
    except ValueError:
        raise RuntimeError(f"Railway {r.status_code}: {r.text[:200]}")
    if j.get("errors"):
        raise RuntimeError("Railway: " + j["errors"][0].get("message", "xato"))
    return j["data"]


def env_id():
    global _env
    if not _env:
        d = gql("query($p:String!){environments(projectId:$p){edges{node{id name}}}}", {"p": PROJECT_ID})
        nodes = [e["node"] for e in d["environments"]["edges"]]
        _env = ([n for n in nodes if n["name"] == "production"] or nodes)[0]["id"]
    return _env


def create_service(name, repo, bot_token, owner_id):
    env, last = env_id(), None
    for _ in range(4):  # GitHub yangi repoga ulanishi uchun biroz vaqt kerak bo'lishi mumkin
        try:
            d = gql("mutation($i:ServiceCreateInput!){serviceCreate(input:$i){id}}",
                    {"i": {"projectId": PROJECT_ID, "name": name, "environmentId": env, "branch": "main",
                           "source": {"repo": repo},
                           "variables": {"BOT_TOKEN": bot_token, "OWNER_ID": str(owner_id), "PYTHONUNBUFFERED": "1"}}})
            return d["serviceCreate"]["id"], env
        except RuntimeError as e:
            last = e
            time.sleep(6)
    raise last


def latest(service_id):
    d = gql("query($i:DeploymentListInput!){deployments(input:$i,first:1){edges{node{id status}}}}",
            {"i": {"projectId": PROJECT_ID, "serviceId": service_id}})
    edges = d["deployments"]["edges"]
    return edges[0]["node"] if edges else None


def logs(deployment_id, limit=40):
    d = gql("query($d:String!,$l:Int){deploymentLogs(deploymentId:$d,limit:$l){message}}",
            {"d": deployment_id, "l": limit})
    return "\n".join(x["message"] for x in d["deploymentLogs"])


def redeploy(service_id, env):
    gql("mutation($s:String!,$e:String!){serviceInstanceRedeploy(serviceId:$s,environmentId:$e)}",
        {"s": service_id, "e": env})


def stop(service_id):
    dep = latest(service_id)
    if dep:
        gql("mutation($i:String!){deploymentStop(id:$i)}", {"i": dep["id"]})


def delete_service(service_id, env):
    gql("mutation($i:String!,$e:String){serviceDelete(id:$i,environmentId:$e)}", {"i": service_id, "e": env})
    
