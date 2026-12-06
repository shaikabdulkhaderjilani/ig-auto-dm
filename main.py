import os
import random
from datetime import datetime, timezone
import httpx
from bson import ObjectId
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pymongo import MongoClient, DESCENDING

app = FastAPI()

VERIFY_TOKEN = os.getenv("VERIFY_TOKEN", "abdi_ig_verify_2026")
PAGE_ACCESS_TOKEN = os.getenv("PAGE_ACCESS_TOKEN", "")
IG_USER_ID = os.getenv("IG_USER_ID", "")
MONGO_URI = os.getenv("MONGO_URI", "")
DASHBOARD_PASSWORD = os.getenv("DASHBOARD_PASSWORD", "abdi2026")

# MongoDB Setup
client = MongoClient(MONGO_URI) if MONGO_URI else None
db = client["ig_auto_dm"] if client is not None else None
rules_col = db["rules"] if db is not None else None
settings_col = db["settings"] if db is not None else None
logs_col = db["logs"] if db is not None else None
sent_col = db["sent_history"] if db is not None else None


def init_defaults():
    if db is None:
        return
    if rules_col.count_documents({}) == 0:
        rules_col.insert_one({
            "keyword": os.getenv("TRIGGER_KEYWORD", "link").lower(),
            "dm_message": os.getenv("DM_MESSAGE", "Hey! Nuvvu adigina link idhigo bro: https://example.com"),
            "active": True,
            "hits": 0,
            "created_at": datetime.now(timezone.utc).isoformat()
        })
    if settings_col.count_documents({"_id": "global"}) == 0:
        settings_col.insert_one({
            "_id": "global",
            "enable_public_reply": True,
            "public_replies": [
                "Sent you a DM! Check your message requests.",
                "Check your DM bro, details pampincha!",
                "Just messaged you the link!",
                "DM check cheyandi, akkada link undhi."
            ]
        })


@app.on_event("startup")
async def startup_event():
    init_defaults()


def check_auth(request: Request):
    token = request.headers.get("X-Admin-Password", "")
    if token != DASHBOARD_PASSWORD:
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.get("/")
async def health_check():
    return {
        "status": "running",
        "service": "ig-comment-to-dm",
        "db_connected": db is not None
    }


# ---------------- WEBHOOK ENDPOINTS ----------------

@app.get("/webhook")
async def verify_webhook(request: Request):
    params = request.query_params
    if params.get("hub.mode") == "subscribe" and params.get("hub.verify_token") == VERIFY_TOKEN:
        return int(params.get("hub.challenge"))
    raise HTTPException(status_code=403, detail="Verification failed")


@app.post("/webhook")
async def handle_webhook(request: Request):
    data = await request.json()
    if data.get("object") == "instagram":
        for entry in data.get("entry", []):
            for change in entry.get("changes", []):
                if change.get("field") == "comments":
                    value = change.get("value", {})
                    raw_text = value.get("text", "")
                    comment_text = raw_text.lower()
                    comment_id = value.get("id")
                    commenter = value.get("from", {})
                    commenter_id = commenter.get("id")
                    commenter_user = commenter.get("username", commenter_id or "unknown")
                    media_id = value.get("media", {}).get("id", "unknown")

                    if not comment_id or commenter_id == IG_USER_ID:
                        continue

                    matched_rule = None
                    if rules_col is not None:
                        for rule in rules_col.find({"active": True}):
                            kw = rule.get("keyword", "").strip().lower()
                            if kw and kw in comment_text:
                                matched_rule = rule
                                break

                    if not matched_rule:
                        continue

                    dedup_key = f"{commenter_id}_{media_id}_{matched_rule['keyword']}"
                    if sent_col is not None and sent_col.find_one({"key": dedup_key}):
                        continue

                    dm_status, dm_resp = await send_private_dm(comment_id, matched_rule["dm_message"])

                    reply_status = None
                    global_cfg = settings_col.find_one({"_id": "global"}) if settings_col is not None else None
                    if global_cfg and global_cfg.get("enable_public_reply", True):
                        replies = global_cfg.get("public_replies") or ["Check your DM!"]
                        reply_status = await reply_to_comment(comment_id, random.choice(replies))

                    if sent_col is not None and dm_status == 200:
                        sent_col.insert_one({"key": dedup_key, "ts": datetime.now(timezone.utc).isoformat()})
                        rules_col.update_one({"_id": matched_rule["_id"]}, {"$inc": {"hits": 1}})

                    if logs_col is not None:
                        logs_col.insert_one({
                            "username": commenter_user,
                            "comment_text": raw_text,
                            "keyword": matched_rule["keyword"],
                            "dm_status": dm_status,
                            "reply_status": reply_status,
                            "error": "" if dm_status == 200 else dm_resp[:200],
                            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
                        })

    return {"status": "ok"}


async def send_private_dm(comment_id: str, message_text: str):
    url = f"https://graph.facebook.com/v21.0/{IG_USER_ID}/messages"
    headers = {"Authorization": f"Bearer {PAGE_ACCESS_TOKEN}", "Content-Type": "application/json"}
    payload = {"recipient": {"comment_id": comment_id}, "message": {"text": message_text}}
    async with httpx.AsyncClient() as client_http:
        res = await client_http.post(url, json=payload, headers=headers)
        print("Private DM Status:", res.status_code, res.text)
        return res.status_code, res.text


async def reply_to_comment(comment_id: str, reply_text: str):
    url = f"https://graph.facebook.com/v21.0/{comment_id}/replies"
    headers = {"Authorization": f"Bearer {PAGE_ACCESS_TOKEN}", "Content-Type": "application/json"}
    payload = {"message": reply_text}
    async with httpx.AsyncClient() as client_http:
        res = await client_http.post(url, json=payload, headers=headers)
        print("Comment Reply Status:", res.status_code, res.text)
        return res.status_code


# ---------------- ADMIN API ENDPOINTS ----------------

@app.get("/api/state")
async def get_state(request: Request):
    check_auth(request)
    rules = []
    for r in rules_col.find().sort("created_at", DESCENDING):
        rules.append({
            "id": str(r["_id"]),
            "keyword": r["keyword"],
            "dm_message": r["dm_message"],
            "active": r.get("active", True),
            "hits": r.get("hits", 0)
        })
    cfg = settings_col.find_one({"_id": "global"}) or {"enable_public_reply": True, "public_replies": []}
    logs = []
    for l in logs_col.find().sort("_id", DESCENDING).limit(30):
        logs.append({
            "username": l.get("username", ""),
            "comment_text": l.get("comment_text", ""),
            "keyword": l.get("keyword", ""),
            "dm_status": l.get("dm_status", 0),
            "error": l.get("error", ""),
            "created_at": l.get("created_at", "")
        })
    return {
        "rules": rules,
        "settings": {
            "enable_public_reply": cfg.get("enable_public_reply", True),
            "public_replies": cfg.get("public_replies", [])
        },
        "logs": logs
    }


@app.post("/api/rules")
async def create_or_update_rule(request: Request):
    check_auth(request)
    body = await request.json()
    rule_id = body.get("id")
    keyword = body.get("keyword", "").strip().lower()
    dm_message = body.get("dm_message", "").strip()
    if not keyword or not dm_message:
        raise HTTPException(status_code=400, detail="Keyword and DM message required")

    if rule_id:
        rules_col.update_one(
            {"_id": ObjectId(rule_id)},
            {"$set": {"keyword": keyword, "dm_message": dm_message}}
        )
    else:
        rules_col.insert_one({
            "keyword": keyword,
            "dm_message": dm_message,
            "active": True,
            "hits": 0,
            "created_at": datetime.now(timezone.utc).isoformat()
        })
    return {"ok": True}


@app.post("/api/rules/{rule_id}/toggle")
async def toggle_rule(rule_id: str, request: Request):
    check_auth(request)
    r = rules_col.find_one({"_id": ObjectId(rule_id)})
    if r:
        rules_col.update_one({"_id": ObjectId(rule_id)}, {"$set": {"active": not r.get("active", True)}})
    return {"ok": True}


@app.delete("/api/rules/{rule_id}")
async def delete_rule(rule_id: str, request: Request):
    check_auth(request)
    rules_col.delete_one({"_id": ObjectId(rule_id)})
    return {"ok": True}


@app.post("/api/settings")
async def update_settings(request: Request):
    check_auth(request)
    body = await request.json()
    settings_col.update_one(
        {"_id": "global"},
        {"$set": {
            "enable_public_reply": bool(body.get("enable_public_reply", True)),
            "public_replies": [x.strip() for x in body.get("public_replies", []) if x.strip()]
        }},
        upsert=True
    )
    return {"ok": True}


# ---------------- DASHBOARD FRONTEND UI ----------------

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en" class="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>IG Auto-DM Studio</title>
  <script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-zinc-950 text-zinc-100 min-h-screen font-sans">
  <!-- Login Gate -->
  <div id="loginBox" class="min-h-screen flex items-center justify-center p-4">
    <div class="bg-zinc-900 border border-zinc-800 rounded-2xl p-8 w-full max-w-sm shadow-2xl">
      <h1 class="text-xl font-bold mb-1">IG Auto-DM Studio</h1>
      <p class="text-xs text-zinc-400 mb-6">Enter admin password to manage automations</p>
      <input id="pwdInput" type="password" placeholder="Admin Password"
        class="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-4 py-3 text-sm mb-4 focus:outline-none focus:border-indigo-500" />
      <button onclick="login()"
        class="w-full bg-indigo-600 hover:bg-indigo-500 text-white font-semibold py-3 rounded-xl text-sm transition">
        Unlock Dashboard
      </button>
      <p id="loginErr" class="text-red-400 text-xs mt-3 hidden">Wrong password bro!</p>
    </div>
  </div>

  <!-- Main Dashboard -->
  <div id="appBox" class="hidden max-w-5xl mx-auto p-4 md:p-8 space-y-8">
    <header class="flex flex-wrap items-center justify-between gap-4 border-b border-zinc-800 pb-5">
      <div>
        <h1 class="text-2xl font-bold tracking-tight">Instagram Comment-to-DM</h1>
        <p class="text-xs text-zinc-400 mt-1">MongoDB Permanent Storage • @dragoncj_official</p>
      </div>
      <div class="flex items-center gap-3">
        <button onclick="loadState()" class="bg-zinc-800 hover:bg-zinc-700 px-4 py-2 rounded-xl text-xs font-medium">Refresh</button>
        <button onclick="logout()" class="bg-zinc-900 border border-zinc-800 hover:bg-zinc-800 px-4 py-2 rounded-xl text-xs text-zinc-400">Logout</button>
      </div>
    </header>

    <!-- Add / Edit Keyword Rule -->
    <section class="bg-zinc-900/80 border border-zinc-800 rounded-2xl p-6">
      <h2 id="formTitle" class="text-base font-semibold mb-4">Add New Keyword Automation</h2>
      <input type="hidden" id="editRuleId" />
      <div class="grid md:grid-cols-3 gap-4">
        <div>
          <label class="block text-xs text-zinc-400 mb-1.5">Trigger Keyword</label>
          <input id="kwInput" type="text" placeholder="e.g. link, price, drop"
            class="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-4 py-2.5 text-sm focus:outline-none focus:border-indigo-500" />
        </div>
        <div class="md:col-span-2">
          <label class="block text-xs text-zinc-400 mb-1.5">Auto-DM Message & Link</label>
          <textarea id="dmInput" rows="2" placeholder="Hey! Nuvvu adigina link idhigo: https://..."
            class="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-4 py-2.5 text-sm focus:outline-none focus:border-indigo-500"></textarea>
        </div>
      </div>
      <div class="mt-4 flex gap-3">
        <button onclick="saveRule()" class="bg-indigo-600 hover:bg-indigo-500 px-5 py-2.5 rounded-xl text-sm font-semibold">Save Automation</button>
        <button id="cancelEditBtn" onclick="resetForm()" class="hidden bg-zinc-800 px-4 py-2.5 rounded-xl text-sm">Cancel</button>
      </div>
    </section>

    <!-- Active Rules List -->
    <section class="space-y-3">
      <h2 class="text-base font-semibold">Keyword Rules</h2>
      <div id="rulesList" class="grid md:grid-cols-2 gap-4"></div>
    </section>

    <!-- Public Comment Replies Settings -->
    <section class="bg-zinc-900/80 border border-zinc-800 rounded-2xl p-6 space-y-4">
      <div class="flex items-center justify-between">
        <div>
          <h2 class="text-base font-semibold">Public Comment Auto-Replies</h2>
          <p class="text-xs text-zinc-400">DM pampina tarvata comment kindha random public reply peduthundhi</p>
        </div>
        <label class="inline-flex items-center cursor-pointer">
          <input id="publicReplyToggle" type="checkbox" class="sr-only peer" />
          <div class="w-11 h-6 bg-zinc-700 rounded-full peer peer-checked:bg-indigo-600 after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:after:translate-x-full relative"></div>
        </label>
      </div>
      <div>
        <label class="block text-xs text-zinc-400 mb-1.5">Public Reply Variations (One per line)</label>
        <textarea id="repliesTextarea" rows="4"
          class="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-4 py-2.5 text-sm focus:outline-none focus:border-indigo-500"></textarea>
      </div>
      <button onclick="saveSettings()" class="bg-zinc-800 hover:bg-zinc-700 px-5 py-2.5 rounded-xl text-sm font-semibold">Save Reply Settings</button>
    </section>

    <!-- Live DM Logs -->
    <section class="bg-zinc-900/80 border border-zinc-800 rounded-2xl p-6">
      <h2 class="text-base font-semibold mb-4">Recent Auto-DM Activity</h2>
      <div class="overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="text-zinc-400 border-b border-zinc-800">
            <tr>
              <th class="pb-3">User</th>
              <th class="pb-3">Comment</th>
              <th class="pb-3">Matched</th>
              <th class="pb-3">Status</th>
              <th class="pb-3">Time</th>
            </tr>
          </thead>
          <tbody id="logsTable" class="divide-y divide-zinc-800/60"></tbody>
        </table>
      </div>
    </section>
  </div>

  <script>
    let adminPwd = localStorage.getItem("ig_admin_pwd") || "";

    async function api(path, method = "GET", body = null) {
      const opts = { method, headers: { "X-Admin-Password": adminPwd, "Content-Type": "application/json" } };
      if (body) opts.body = JSON.stringify(body);
      const res = await fetch(path, opts);
      if (res.status === 401) { logout(); throw new Error("Unauthorized"); }
      return res.json();
    }

    async function login() {
      adminPwd = document.getElementById("pwdInput").value;
      try {
        await api("/api/state");
        localStorage.setItem("ig_admin_pwd", adminPwd);
        document.getElementById("loginBox").classList.add("hidden");
        document.getElementById("appBox").classList.remove("hidden");
        loadState();
      } catch {
        document.getElementById("loginErr").classList.remove("hidden");
      }
    }

    function logout() {
      localStorage.removeItem("ig_admin_pwd");
      adminPwd = "";
      document.getElementById("appBox").classList.add("hidden");
      document.getElementById("loginBox").classList.remove("hidden");
    }

    async function loadState() {
      const data = await api("/api/state");
      const list = document.getElementById("rulesList");
      list.innerHTML = data.rules.map(r => `
        <div class="bg-zinc-900 border border-zinc-800 rounded-2xl p-5 flex flex-col justify-between gap-4">
          <div>
            <div class="flex items-center justify-between gap-2 mb-2">
              <span class="bg-indigo-500/15 text-indigo-300 border border-indigo-500/30 px-3 py-1 rounded-full text-xs font-semibold">#${r.keyword}</span>
              <span class="text-xs text-zinc-400">${r.hits} DMs sent</span>
            </div>
            <p class="text-sm text-zinc-200 whitespace-pre-wrap break-words">${r.dm_message}</p>
          </div>
          <div class="flex items-center justify-between pt-3 border-t border-zinc-800/80 text-xs">
            <button onclick="toggleRule('${r.id}')" class="px-3 py-1.5 rounded-lg font-medium ${r.active ? 'bg-emerald-500/15 text-emerald-300' : 'bg-zinc-800 text-zinc-400'}">
              ${r.active ? 'Active' : 'Paused'}
            </button>
            <div class="flex gap-2">
              <button onclick='editRule(${JSON.stringify(r)})' class="text-zinc-300 hover:text-white px-2 py-1">Edit</button>
              <button onclick="deleteRule('${r.id}')" class="text-red-400 hover:text-red-300 px-2 py-1">Delete</button>
            </div>
          </div>
        </div>
      `).join("");

      document.getElementById("publicReplyToggle").checked = data.settings.enable_public_reply;
      document.getElementById("repliesTextarea").value = (data.settings.public_replies || []).join("\\n");

      const logsBody = document.getElementById("logsTable");
      logsBody.innerHTML = data.logs.length ? data.logs.map(l => `
        <tr>
          <td class="py-3 font-medium text-zinc-200">@${l.username}</td>
          <td class="py-3 text-zinc-300 max-w-xs truncate">${l.comment_text}</td>
          <td class="py-3"><span class="bg-zinc-800 px-2 py-0.5 rounded text-indigo-300">${l.keyword}</span></td>
          <td class="py-3">${l.dm_status === 200 ? '<span class="text-emerald-400">200 Sent</span>' : '<span class="text-red-400">' + l.dm_status + '</span>'}</td>
          <td class="py-3 text-zinc-500">${l.created_at}</td>
        </tr>
      `).join("") : `<tr><td colspan="5" class="py-6 text-center text-zinc-500">No DMs logged yet</td></tr>`;
    }

    async function saveRule() {
      const id = document.getElementById("editRuleId").value || null;
      const keyword = document.getElementById("kwInput").value;
      const dm_message = document.getElementById("dmInput").value;
      if (!keyword || !dm_message) return alert("Keyword & message rendu ivvu bro!");
      await api("/api/rules", "POST", { id, keyword, dm_message });
      resetForm();
      loadState();
    }

    function editRule(r) {
      document.getElementById("formTitle").innerText = "Edit Keyword Automation";
      document.getElementById("editRuleId").value = r.id;
      document.getElementById("kwInput").value = r.keyword;
      document.getElementById("dmInput").value = r.dm_message;
      document.getElementById("cancelEditBtn").classList.remove("hidden");
    }

    function resetForm() {
      document.getElementById("formTitle").innerText = "Add New Keyword Automation";
      document.getElementById("editRuleId").value = "";
      document.getElementById("kwInput").value = "";
      document.getElementById("dmInput").value = "";
      document.getElementById("cancelEditBtn").classList.add("hidden");
    }

    async function toggleRule(id) { await api(`/api/rules/${id}/toggle`, "POST"); loadState(); }
    async function deleteRule(id) { if (confirm("Delete this rule?")) { await api(`/api/rules/${id}`, "DELETE"); loadState(); } }

    async function saveSettings() {
      const enable_public_reply = document.getElementById("publicReplyToggle").checked;
      const public_replies = document.getElementById("repliesTextarea").value.split("\\n");
      await api("/api/settings", "POST", { enable_public_reply, public_replies });
      alert("Saved bro!");
      loadState();
    }

    if (adminPwd) {
      document.getElementById("pwdInput").value = adminPwd;
      login();
    }
  </script>
</body>
</html>"""


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_ui():
    return DASHBOARD_HTML
