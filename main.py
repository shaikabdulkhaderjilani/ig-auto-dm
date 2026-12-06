import os
import random
import hashlib
import secrets
from datetime import datetime, timezone
from urllib.parse import urlencode
import httpx
from bson import ObjectId
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from pymongo import MongoClient, DESCENDING

app = FastAPI()

VERIFY_TOKEN = os.getenv("VERIFY_TOKEN", "abdi_ig_verify_2026")
DEFAULT_PAGE_TOKEN = os.getenv("PAGE_ACCESS_TOKEN", "")
DEFAULT_IG_USER_ID = os.getenv("IG_USER_ID", "")
MONGO_URI = os.getenv("MONGO_URI", "")
META_APP_ID = os.getenv("META_APP_ID", "4382656598691411")
META_APP_SECRET = os.getenv("META_APP_SECRET", "")
META_CONFIG_ID = os.getenv("META_CONFIG_ID", "1502036728504522")
APP_BASE_URL = os.getenv("APP_BASE_URL", "https://ig-auto-dm-alwy.onrender.com").rstrip("/")
SUPER_ADMIN_PASSWORD = os.getenv("DASHBOARD_PASSWORD", "dragon2026")

client = MongoClient(MONGO_URI) if MONGO_URI else None
db = client["ig_auto_dm"] if client is not None else None
users_col = db["users"] if db is not None else None
rules_col = db["rules"] if db is not None else None
settings_col = db["settings"] if db is not None else None
logs_col = db["logs"] if db is not None else None
sent_col = db["sent_history"] if db is not None else None
invites_col = db["invites"] if db is not None else None
platform_col = db["platform_config"] if db is not None else None


def hash_pwd(pwd: str) -> str:
    return hashlib.sha256(f"dropdm_salt_{pwd}".encode()).hexdigest()


def init_defaults():
    if db is None:
        return
    for code, note, uses in [
        ("RAHILVIP", "Rahil Dubai VIP Access", 1),
        ("TESTVIP2026", "Internal Testing Key", 2),
        ("DRAGONMASTER2026", "Master Account Key", 5),
    ]:
        if not invites_col.find_one({"code": code}):
            invites_col.insert_one({
                "code": code,
                "note": note,
                "tier": "VIP Unlimited",
                "max_uses": uses,
                "used_count": 0,
                "active": True,
                "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            })
    if not platform_col.find_one({"_id": "main"}):
        platform_col.insert_one({
            "_id": "main",
            "allow_signups": True,
            "hero_badge": "Private Invite-Only Engine • Official Meta Graph API"
        })


@app.on_event("startup")
async def startup_event():
    init_defaults()


def check_super_admin(request: Request):
    pwd = request.headers.get("X-Super-Admin", "")
    if pwd != SUPER_ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Invalid Admin Password")


def get_current_user(request: Request):
    auth = request.headers.get("Authorization", "")
    token = auth.replace("Bearer ", "").strip()
    if not token or users_col is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    user = users_col.find_one({"session_token": token})
    if not user:
        raise HTTPException(status_code=401, detail="Invalid session")
    return user


def get_user_ig_creds(user: dict):
    ig_id = user.get("ig_user_id") or ""
    token = user.get("ig_access_token") or ""
    ig_username = user.get("ig_username") or "Not Connected"
    return ig_id, token, ig_username


@app.get("/health")
async def health():
    return {"status": "running", "db_connected": db is not None}


# ---------------- SUPER ADMIN APIs ----------------

@app.get("/api/admin/overview")
async def admin_overview(request: Request):
    check_super_admin(request)
    invites = [{
        "id": str(i["_id"]),
        "code": i["code"],
        "note": i.get("note", ""),
        "tier": i.get("tier", "VIP Unlimited"),
        "max_uses": i.get("max_uses", 1),
        "used_count": i.get("used_count", 0),
        "active": i.get("active", True),
        "created_at": i.get("created_at", "")
    } for i in invites_col.find().sort("_id", DESCENDING)]

    users = [{
        "id": str(u["_id"]),
        "name": u.get("name", ""),
        "email": u.get("email", ""),
        "ig_username": u.get("ig_username") or "Not Connected",
        "ig_user_id": u.get("ig_user_id") or "",
        "tier": u.get("tier", "VIP Unlimited"),
        "blocked": u.get("blocked", False),
        "rules_count": rules_col.count_documents({"user_id": str(u["_id"])}),
        "dms_sent": logs_col.count_documents({"user_id": str(u["_id"]), "dm_status": 200})
    } for u in users_col.find().sort("_id", DESCENDING)]

    cfg = platform_col.find_one({"_id": "main"}) or {"allow_signups": True, "hero_badge": ""}
    return {
        "invites": invites,
        "users": users,
        "config": {
            "allow_signups": cfg.get("allow_signups", True),
            "hero_badge": cfg.get("hero_badge", "")
        }
    }


@app.post("/api/admin/invites")
async def admin_create_invite(request: Request):
    check_super_admin(request)
    body = await request.json()
    code = (body.get("code") or "").strip().upper()
    if not code:
        code = "VIP" + secrets.token_hex(3).upper()
    if invites_col.find_one({"code": code}):
        raise HTTPException(status_code=400, detail="Code already exists")
    invites_col.insert_one({
        "code": code,
        "note": (body.get("note") or "Client Invite").strip(),
        "tier": "VIP Unlimited",
        "max_uses": int(body.get("max_uses") or 1),
        "used_count": 0,
        "active": True,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    })
    return {"ok": True, "code": code}


@app.post("/api/admin/invites/{inv_id}/toggle")
async def admin_toggle_invite(inv_id: str, request: Request):
    check_super_admin(request)
    inv = invites_col.find_one({"_id": ObjectId(inv_id)})
    if inv:
        invites_col.update_one({"_id": ObjectId(inv_id)}, {"$set": {"active": not inv.get("active", True)}})
    return {"ok": True}


@app.delete("/api/admin/invites/{inv_id}")
async def admin_delete_invite(inv_id: str, request: Request):
    check_super_admin(request)
    invites_col.delete_one({"_id": ObjectId(inv_id)})
    return {"ok": True}


@app.post("/api/admin/users/{uid}/toggle-block")
async def admin_toggle_user(uid: str, request: Request):
    check_super_admin(request)
    u = users_col.find_one({"_id": ObjectId(uid)})
    if u:
        users_col.update_one({"_id": ObjectId(uid)}, {"$set": {"blocked": not u.get("blocked", False)}})
    return {"ok": True}


@app.delete("/api/admin/users/{uid}")
async def admin_delete_user(uid: str, request: Request):
    check_super_admin(request)
    users_col.delete_one({"_id": ObjectId(uid)})
    rules_col.delete_many({"user_id": uid})
    return {"ok": True}


@app.post("/api/admin/config")
async def admin_update_config(request: Request):
    check_super_admin(request)
    body = await request.json()
    platform_col.update_one(
        {"_id": "main"},
        {"$set": {
            "allow_signups": bool(body.get("allow_signups", True)),
            "hero_badge": (body.get("hero_badge") or "").strip()
        }},
        upsert=True
    )
    return {"ok": True}


# ---------------- AUTH & META OAUTH ----------------

@app.post("/api/auth/signup")
async def signup(request: Request):
    cfg = platform_col.find_one({"_id": "main"}) if platform_col is not None else None
    if cfg and not cfg.get("allow_signups", True):
        raise HTTPException(status_code=403, detail="New activations are currently paused by admin.")

    body = await request.json()
    name = (body.get("name") or "").strip()
    email = (body.get("email") or "").strip().lower()
    password = body.get("password") or ""
    invite_code = (body.get("invite_code") or "").strip().upper()

    if not name or not email or len(password) < 4:
        raise HTTPException(status_code=400, detail="Name, email & 4+ char password required")
    if users_col.find_one({"email": email}):
        raise HTTPException(status_code=400, detail="Email already registered")

    inv = invites_col.find_one({"code": invite_code}) if invites_col is not None else None
    if not inv or not inv.get("active", True) or inv.get("used_count", 0) >= inv.get("max_uses", 1):
        raise HTTPException(status_code=403, detail="Invalid, expired, or already-used Invite Code.")

    invites_col.update_one({"_id": inv["_id"]}, {"$inc": {"used_count": 1}})
    tier = inv.get("tier", "VIP Unlimited")

    token = secrets.token_hex(24)
    is_master = (invite_code == "DRAGONMASTER2026") and (users_col.count_documents({"ig_user_id": DEFAULT_IG_USER_ID}) == 0)
    doc = {
        "name": name,
        "email": email,
        "password_hash": hash_pwd(password),
        "session_token": token,
        "tier": tier,
        "blocked": False,
        "ig_user_id": DEFAULT_IG_USER_ID if is_master else "",
        "ig_username": "dragoncj_official" if is_master else "",
        "ig_access_token": DEFAULT_PAGE_TOKEN if is_master else "",
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    res = users_col.insert_one(doc)
    uid = str(res.inserted_id)
    if is_master:
        rules_col.update_many({"user_id": {"$exists": False}}, {"$set": {"user_id": uid}})
    settings_col.update_one(
        {"_id": uid},
        {"$setOnInsert": {
            "enable_public_reply": True,
            "public_replies": [
                "Sent you a DM! Check your message requests.",
                "Check your DM, details sent!",
                "Just messaged you the link!"
            ]
        }},
        upsert=True
    )
    return {"token": token, "name": name}


@app.post("/api/auth/login")
async def login(request: Request):
    body = await request.json()
    email = (body.get("email") or "").strip().lower()
    password = body.get("password") or ""
    user = users_col.find_one({"email": email, "password_hash": hash_pwd(password)})
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if user.get("blocked"):
        raise HTTPException(status_code=403, detail="Account suspended. Contact admin.")
    token = secrets.token_hex(24)
    users_col.update_one({"_id": user["_id"]}, {"$set": {"session_token": token}})
    return {"token": token, "name": user.get("name", "Creator")}


@app.get("/api/ig/connect-url")
async def ig_connect_url(request: Request):
    user = get_current_user(request)
    redirect_uri = f"{APP_BASE_URL}/auth/callback"
    params = {
        "client_id": META_APP_ID,
        "config_id": META_CONFIG_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "state": str(user["_id"])
    }
    return {"url": f"https://www.facebook.com/v21.0/dialog/oauth?{urlencode(params)}"}


@app.get("/auth/callback")
async def ig_oauth_callback(code: str = "", state: str = ""):
    if not code or not state or not META_APP_SECRET:
        return RedirectResponse("/dashboard?ig_error=missing_secret_or_code")
    redirect_uri = f"{APP_BASE_URL}/auth/callback"
    async with httpx.AsyncClient() as http:
        t_res = await http.get(
            "https://graph.facebook.com/v21.0/oauth/access_token",
            params={"client_id": META_APP_ID, "client_secret": META_APP_SECRET, "redirect_uri": redirect_uri, "code": code}
        )
        short_token = t_res.json().get("access_token")
        if not short_token:
            return RedirectResponse("/dashboard?ig_error=token_exchange_failed")

        ll_res = await http.get(
            "https://graph.facebook.com/v21.0/oauth/access_token",
            params={"grant_type": "fb_exchange_token", "client_id": META_APP_ID, "client_secret": META_APP_SECRET, "fb_exchange_token": short_token}
        )
        long_token = ll_res.json().get("access_token", short_token)

        pages_res = await http.get(
            "https://graph.facebook.com/v21.0/me/accounts",
            params={"fields": "id,name,access_token,instagram_business_account{id,username}", "access_token": long_token}
        )
        pages = pages_res.json().get("data", [])
        ig_id, ig_user, page_tok = "", "", long_token
        for p in pages:
            ig_obj = p.get("instagram_business_account")
            if ig_obj and ig_obj.get("id"):
                ig_id = str(ig_obj["id"])
                ig_user = ig_obj.get("username", "instagram_creator")
                page_tok = p.get("access_token", long_token)
                await http.post(
                    f"https://graph.facebook.com/v21.0/{ig_id}/subscribed_apps",
                    params={"subscribed_fields": "comments", "access_token": page_tok}
                )
                break

        if ig_id and users_col is not None:
            users_col.update_one(
                {"_id": ObjectId(state)},
                {"$set": {"ig_user_id": ig_id, "ig_username": ig_user, "ig_access_token": page_tok}}
            )
            return RedirectResponse("/dashboard?ig_connected=1")
    return RedirectResponse("/dashboard?ig_error=no_business_account")


# ---------------- MULTI-TENANT WEBHOOK ----------------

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
            target_ig_id = str(entry.get("id") or DEFAULT_IG_USER_ID)
            owner = users_col.find_one({"ig_user_id": target_ig_id}) if users_col is not None else None
            if owner and owner.get("blocked"):
                continue
            owner_id = str(owner["_id"]) if owner else "default"
            access_token = (owner.get("ig_access_token") if owner else None) or DEFAULT_PAGE_TOKEN

            for change in entry.get("changes", []):
                if change.get("field") == "comments":
                    value = change.get("value", {})
                    raw_text = value.get("text", "")
                    comment_text = raw_text.lower()
                    comment_id = value.get("id")
                    commenter = value.get("from", {})
                    commenter_id = commenter.get("id")
                    commenter_user = commenter.get("username", commenter_id or "unknown")
                    media_id = str(value.get("media", {}).get("id", "unknown"))

                    if not comment_id or commenter_id == target_ig_id:
                        continue

                    query = {"active": True}
                    if owner:
                        query["user_id"] = owner_id
                    active_rules = list(rules_col.find(query)) if rules_col is not None else []

                    matched_rule = None
                    for rule in active_rules:
                        if str(rule.get("media_id") or "ALL") == media_id and rule.get("keyword", "").lower() in comment_text:
                            matched_rule = rule
                            break
                    if not matched_rule:
                        for rule in active_rules:
                            if str(rule.get("media_id") or "ALL") == "ALL" and rule.get("keyword", "").lower() in comment_text:
                                matched_rule = rule
                                break

                    if not matched_rule:
                        continue

                    dedup_key = f"{commenter_id}_{media_id}_{matched_rule['keyword']}_{matched_rule['_id']}"
                    if sent_col is not None and sent_col.find_one({"key": dedup_key}):
                        continue

                    dm_status, _ = await send_private_dm(target_ig_id, access_token, comment_id, matched_rule["dm_message"])

                    cfg = settings_col.find_one({"_id": owner_id}) or settings_col.find_one({"_id": "global"})
                    if cfg and cfg.get("enable_public_reply", True):
                        replies = cfg.get("public_replies") or ["Check your DM!"]
                        await reply_to_comment(access_token, comment_id, random.choice(replies))

                    if sent_col is not None and dm_status == 200:
                        sent_col.insert_one({"key": dedup_key, "ts": datetime.now(timezone.utc).isoformat()})
                        rules_col.update_one({"_id": matched_rule["_id"]}, {"$inc": {"hits": 1}})

                    if logs_col is not None:
                        logs_col.insert_one({
                            "user_id": owner_id,
                            "username": commenter_user,
                            "comment_text": raw_text,
                            "keyword": matched_rule["keyword"],
                            "media_label": matched_rule.get("media_label", "All Posts & Reels"),
                            "dm_status": dm_status,
                            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
                        })
    return {"status": "ok"}


async def send_private_dm(ig_id: str, token: str, comment_id: str, message_text: str):
    url = f"https://graph.facebook.com/v21.0/{ig_id}/messages"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    payload = {"recipient": {"comment_id": comment_id}, "message": {"text": message_text}}
    async with httpx.AsyncClient() as http:
        res = await http.post(url, json=payload, headers=headers)
        return res.status_code, res.text


async def reply_to_comment(token: str, comment_id: str, reply_text: str):
    url = f"https://graph.facebook.com/v21.0/{comment_id}/replies"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    async with httpx.AsyncClient() as http:
        res = await http.post(url, json={"message": reply_text}, headers=headers)
        return res.status_code


# ---------------- CLIENT DASHBOARD APIs ----------------

@app.get("/api/media")
async def get_ig_media(request: Request):
    user = get_current_user(request)
    ig_id, token, _ = get_user_ig_creds(user)
    if not ig_id or not token:
        return {"media": []}
    url = f"https://graph.facebook.com/v21.0/{ig_id}/media"
    params = {"fields": "id,caption,media_type,media_product_type,thumbnail_url,media_url", "limit": 50, "access_token": token}
    async with httpx.AsyncClient() as http:
        res = await http.get(url, params=params)
        if res.status_code != 200:
            return {"media": []}
        formatted = []
        for m in res.json().get("data", []):
            caption = (m.get("caption") or "No caption").strip().replace("\n", " ")
            short_cap = caption[:50] + ("..." if len(caption) > 50 else "")
            m_type = m.get("media_product_type") or m.get("media_type") or "POST"
            formatted.append({
                "id": str(m["id"]),
                "label": f"[{m_type}] {short_cap}",
                "caption": caption,
                "media_type": m_type,
                "thumb": m.get("thumbnail_url") or m.get("media_url") or ""
            })
        return {"media": formatted}


@app.get("/api/state")
async def get_state(request: Request):
    user = get_current_user(request)
    uid = str(user["_id"])
    ig_id, _, ig_username = get_user_ig_creds(user)

    rules = [{
        "id": str(r["_id"]),
        "keyword": r["keyword"],
        "dm_message": r["dm_message"],
        "media_id": str(r.get("media_id") or "ALL"),
        "media_label": r.get("media_label") or "All Posts & Reels",
        "active": r.get("active", True),
        "hits": r.get("hits", 0)
    } for r in rules_col.find({"user_id": uid}).sort("created_at", DESCENDING)]

    cfg = settings_col.find_one({"_id": uid}) or {"enable_public_reply": True, "public_replies": []}
    logs = [{
        "username": l.get("username", ""),
        "comment_text": l.get("comment_text", ""),
        "keyword": l.get("keyword", ""),
        "media_label": l.get("media_label", "All Posts & Reels"),
        "dm_status": l.get("dm_status", 0),
        "created_at": l.get("created_at", "")
    } for l in logs_col.find({"user_id": uid}).sort("_id", DESCENDING).limit(25)]

    return {
        "user": {"name": user.get("name"), "email": user.get("email"), "ig_username": ig_username, "ig_connected": bool(ig_id), "tier": user.get("tier", "VIP Unlimited")},
        "rules": rules,
        "settings": {"enable_public_reply": cfg.get("enable_public_reply", True), "public_replies": cfg.get("public_replies", [])},
        "logs": logs
    }


@app.post("/api/rules")
async def save_rule(request: Request):
    user = get_current_user(request)
    uid = str(user["_id"])
    body = await request.json()
    rule_id = body.get("id")
    keyword = (body.get("keyword") or "").strip().lower()
    dm_message = (body.get("dm_message") or "").strip()
    media_id = str(body.get("media_id") or "ALL").strip()
    media_label = (body.get("media_label") or "All Posts & Reels").strip()
    if not keyword or not dm_message:
        raise HTTPException(status_code=400, detail="Keyword and message required")
    if rule_id:
        rules_col.update_one({"_id": ObjectId(rule_id), "user_id": uid}, {"$set": {"keyword": keyword, "dm_message": dm_message, "media_id": media_id, "media_label": media_label}})
    else:
        rules_col.insert_one({"user_id": uid, "keyword": keyword, "dm_message": dm_message, "media_id": media_id, "media_label": media_label, "active": True, "hits": 0, "created_at": datetime.now(timezone.utc).isoformat()})
    return {"ok": True}


@app.post("/api/rules/{rule_id}/toggle")
async def toggle_rule(rule_id: str, request: Request):
    user = get_current_user(request)
    r = rules_col.find_one({"_id": ObjectId(rule_id), "user_id": str(user["_id"])})
    if r:
        rules_col.update_one({"_id": ObjectId(rule_id)}, {"$set": {"active": not r.get("active", True)}})
    return {"ok": True}


@app.delete("/api/rules/{rule_id}")
async def delete_rule(rule_id: str, request: Request):
    user = get_current_user(request)
    rules_col.delete_one({"_id": ObjectId(rule_id), "user_id": str(user["_id"])})
    return {"ok": True}


@app.post("/api/settings")
async def save_settings(request: Request):
    user = get_current_user(request)
    body = await request.json()
    settings_col.update_one(
        {"_id": str(user["_id"])},
        {"$set": {"enable_public_reply": bool(body.get("enable_public_reply", True)), "public_replies": [x.strip() for x in body.get("public_replies", []) if x.strip()]}},
        upsert=True
    )
    return {"ok": True}


# ---------------- FRONTEND PAGES ----------------

LANDING_HTML = """<!DOCTYPE html>
<html lang="en" class="scroll-smooth">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>DropDM — Private Instagram Automation Engine</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body { background: #000; color: #f5f5f7; font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Inter", sans-serif; overflow-x: hidden; }
    .glass { background: rgba(22, 22, 24, 0.72); backdrop-filter: blur(24px); -webkit-backdrop-filter: blur(24px); border: 1px solid rgba(255,255,255,0.09); }
    .hero-grad { background: linear-gradient(180deg, #ffffff 0%, #a1a1aa 100%); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }
    .accent-grad { background: linear-gradient(135deg, #6366f1 0%, #ec4899 50%, #f59e0b 100%); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }
    .reveal { opacity: 0; transform: translateY(32px) scale(0.98); transition: all 0.9s cubic-bezier(0.16, 1, 0.3, 1); }
    .reveal.visible { opacity: 1; transform: translateY(0) scale(1); }
    .bento-card { transition: transform 0.5s cubic-bezier(0.16, 1, 0.3, 1), border-color 0.4s ease; }
    .bento-card:hover { transform: translateY(-6px) scale(1.01); border-color: rgba(255,255,255,0.22); }
    @keyframes floatSlow { 0%, 100% { transform: translateY(0px); } 50% { transform: translateY(-10px); } }
    .float-phone { animation: floatSlow 6s ease-in-out infinite; }
    @keyframes popIn { 0% { opacity: 0; transform: translateY(12px) scale(0.94); } 100% { opacity: 1; transform: translateY(0) scale(1); } }
    .msg-pop { animation: popIn 0.45s cubic-bezier(0.16, 1, 0.3, 1) forwards; }
  </style>
</head>
<body>
  <nav class="fixed top-0 inset-x-0 z-50 glass border-b border-white/5">
    <div class="max-w-6xl mx-auto px-6 h-14 flex items-center justify-between">
      <a href="/" class="font-semibold tracking-tight text-base flex items-center gap-2">
        <span class="w-2.5 h-2.5 rounded-full bg-gradient-to-tr from-indigo-500 to-pink-500"></span>
        DropDM
      </a>
      <div class="hidden md:flex items-center gap-8 text-xs text-zinc-400">
        <a href="#demo" class="hover:text-white transition">Live Simulator</a>
        <a href="#features" class="hover:text-white transition">Capabilities</a>
        <a href="#workflow" class="hover:text-white transition">Workflow</a>
      </div>
      <div class="flex items-center gap-3">
        <a href="/login" class="text-xs text-zinc-300 hover:text-white px-3 py-1.5 transition">Client Login</a>
        <a href="/signup" class="bg-white text-black hover:bg-zinc-200 text-xs font-semibold px-4 py-1.5 rounded-full transition">Activate Invite</a>
      </div>
    </div>
  </nav>

  <section class="relative pt-36 pb-24 px-6 text-center max-w-5xl mx-auto">
    <div class="absolute top-24 left-1/2 -translate-x-1/2 w-[540px] h-[260px] bg-indigo-600/20 blur-[130px] rounded-full pointer-events-none"></div>
    <div class="reveal inline-flex items-center gap-2 px-3.5 py-1 rounded-full glass text-[11px] text-zinc-300 mb-7">
      <span class="w-1.5 h-1.5 rounded-full bg-amber-400 animate-ping"></span>
      __HERO_BADGE__
    </div>
    <h1 class="reveal text-5xl md:text-7xl font-bold tracking-tight leading-[1.05] hero-grad">
      Turn every comment.<br />Into an instant <span class="accent-grad">DM.</span>
    </h1>
    <p class="reveal text-zinc-400 text-base md:text-xl max-w-2xl mx-auto mt-6 font-normal leading-relaxed">
      Lock custom links to unlimited individual Reels and Posts. When followers comment your keyword, DropDM delivers the link and replies publicly in under a second.
    </p>
    <div class="reveal mt-9 flex flex-wrap items-center justify-center gap-4">
      <a href="/signup" class="bg-white text-black hover:bg-zinc-200 font-semibold text-sm px-7 py-3.5 rounded-full transition shadow-lg shadow-white/10">
        Enter Invite Code →
      </a>
      <a href="#demo" class="glass hover:bg-white/10 text-sm font-medium px-7 py-3.5 rounded-full transition">
        Try Interactive Demo ↓
      </a>
    </div>
  </section>

  <section id="demo" class="py-16 px-6 max-w-5xl mx-auto">
    <div class="reveal glass rounded-[2.5rem] p-8 md:p-14 grid md:grid-cols-2 gap-12 items-center">
      <div class="space-y-5">
        <span class="text-xs font-semibold uppercase tracking-widest text-indigo-400">Interactive Preview</span>
        <h2 class="text-3xl md:text-4xl font-bold tracking-tight">See it trigger in real time.</h2>
        <p class="text-sm text-zinc-400 leading-relaxed">
          Click any keyword below to simulate a follower commenting on your Reel. Watch how DropDM instantly sends the private DM and posts a public reply.
        </p>
        <div class="flex flex-wrap gap-2.5 pt-2">
          <button onclick="triggerSim('LINK')" class="bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold px-4 py-2.5 rounded-full transition">Comment "LINK"</button>
          <button onclick="triggerSim('PRICE')" class="glass hover:bg-white/10 text-xs font-semibold px-4 py-2.5 rounded-full transition">Comment "PRICE"</button>
          <button onclick="triggerSim('DROP')" class="glass hover:bg-white/10 text-xs font-semibold px-4 py-2.5 rounded-full transition">Comment "DROP"</button>
        </div>
      </div>

      <div class="float-phone mx-auto w-full max-w-[310px] bg-zinc-950 border-[3px] border-zinc-800 rounded-[2.6rem] p-4 shadow-2xl">
        <div class="w-24 h-5 bg-black rounded-full mx-auto mb-4"></div>
        <div class="bg-zinc-900/90 rounded-2xl p-3.5 mb-3 border border-white/5">
          <div class="flex items-center gap-2 mb-2">
            <div class="w-6 h-6 rounded-full bg-gradient-to-tr from-amber-500 to-pink-600"></div>
            <span class="text-xs font-semibold">@your_brand</span>
            <span class="text-[10px] text-zinc-500 ml-auto">Reel</span>
          </div>
          <p class="text-xs text-zinc-300">Comment <span class="text-indigo-400 font-semibold">"LINK"</span> below and I’ll DM you the direct details!</p>
        </div>
        <div id="simFeed" class="space-y-2.5 min-h-[190px] flex flex-col justify-end text-xs">
          <div class="text-center text-[11px] text-zinc-500 py-8">Tap a keyword button to test →</div>
        </div>
      </div>
    </div>
  </section>

  <section id="features" class="py-20 px-6 max-w-6xl mx-auto">
    <div class="reveal text-center mb-14">
      <h2 class="text-3xl md:text-5xl font-bold tracking-tight">Engineered for scale.</h2>
      <p class="text-zinc-400 text-sm md:text-base mt-3">Unlimited Posts & Reels. Built for high-converting creator & brand funnels.</p>
    </div>
    <div class="grid md:grid-cols-3 gap-5">
      <div class="reveal bento-card glass rounded-3xl p-7 md:col-span-2">
        <span class="text-xs text-indigo-400 font-semibold">Unlimited Reel-Locked Triggers</span>
        <h3 class="text-xl font-bold mt-2">Unique automation for every single Reel & Post.</h3>
        <p class="text-xs text-zinc-400 mt-2 leading-relaxed">Select any post or Reel directly from your live Instagram feed picker and bind custom keywords and DM links with zero cross-triggering.</p>
      </div>
      <div class="reveal bento-card glass rounded-3xl p-7">
        <span class="text-xs text-pink-400 font-semibold">Sub-Second Webhook</span>
        <h3 class="text-xl font-bold mt-2">Instant delivery.</h3>
        <p class="text-xs text-zinc-400 mt-2 leading-relaxed">Powered by async FastAPI webhooks—your prospect gets the DM while still watching your Reel.</p>
      </div>
      <div class="reveal bento-card glass rounded-3xl p-7">
        <span class="text-xs text-amber-400 font-semibold">Smart Deduplication</span>
        <h3 class="text-xl font-bold mt-2">Zero spam loops.</h3>
        <p class="text-xs text-zinc-400 mt-2 leading-relaxed">Automatically prevents duplicate DMs if a user comments multiple times on the same post.</p>
      </div>
      <div class="reveal bento-card glass rounded-3xl p-7 md:col-span-2">
        <span class="text-xs text-emerald-400 font-semibold">Algorithm Boost</span>
        <h3 class="text-xl font-bold mt-2">Rotating public comment replies.</h3>
        <p class="text-xs text-zinc-400 mt-2 leading-relaxed">Automatically replies publicly under each comment with natural variations—doubling engagement signals and pushing Reels higher.</p>
      </div>
    </div>
  </section>

  <section id="workflow" class="py-16 px-6 max-w-5xl mx-auto">
    <div class="reveal glass rounded-[2.5rem] p-8 md:p-12 text-center space-y-8">
      <h2 class="text-3xl md:text-4xl font-bold tracking-tight">Live in 60 seconds.</h2>
      <div class="grid md:grid-cols-3 gap-6 text-left">
        <div class="bg-black/40 border border-white/5 rounded-2xl p-6">
          <div class="text-xs font-bold text-indigo-400 mb-2">STEP 01</div>
          <h3 class="font-semibold text-base">Connect Instagram</h3>
          <p class="text-xs text-zinc-400 mt-1.5 leading-relaxed">One-click official Meta login connects your Business or Creator page securely.</p>
        </div>
        <div class="bg-black/40 border border-white/5 rounded-2xl p-6">
          <div class="text-xs font-bold text-pink-400 mb-2">STEP 02</div>
          <h3 class="font-semibold text-base">Lock Posts & Reels</h3>
          <p class="text-xs text-zinc-400 mt-1.5 leading-relaxed">Pick unlimited Reels or Posts and configure dedicated keywords & DM responses.</p>
        </div>
        <div class="bg-black/40 border border-white/5 rounded-2xl p-6">
          <div class="text-xs font-bold text-emerald-400 mb-2">STEP 03</div>
          <h3 class="font-semibold text-base">24/7 Lead Capture</h3>
          <p class="text-xs text-zinc-400 mt-1.5 leading-relaxed">Every comment converts into a private DM conversation automatically around the clock.</p>
        </div>
      </div>
      <div class="pt-2">
        <a href="/login" class="inline-block bg-white text-black hover:bg-zinc-200 font-semibold text-sm px-8 py-3.5 rounded-full transition">Open Client Studio →</a>
      </div>
    </div>
  </section>

  <footer class="border-t border-white/10 py-10 px-6 text-xs text-zinc-500 mt-12">
    <div class="max-w-6xl mx-auto flex flex-wrap items-center justify-between gap-4">
      <span>© 2026 DropDM • Private Automation Infrastructure</span>
      <div class="flex gap-6">
        <a href="/privacy" class="hover:text-zinc-300">Privacy Policy</a>
        <a href="/terms" class="hover:text-zinc-300">Terms of Service</a>
        <a href="/admin" class="hover:text-zinc-300">Admin</a>
      </div>
    </div>
  </footer>

  <script>
    const obs = new IntersectionObserver(entries => {
      entries.forEach(e => { if (e.isIntersecting) e.target.classList.add("visible"); });
    }, { threshold: 0.12 });
    document.querySelectorAll(".reveal").forEach(el => obs.observe(el));

    const repliesMap = {
      LINK: "Hey! Here is your direct link & brochure: https://yourbrand.com/details 🔥",
      PRICE: "Just sent full pricing & availability details to your inbox!",
      DROP: "VIP access unlocked! Check the exclusive link here: https://yourbrand.com/vip"
    };
    function triggerSim(kw) {
      const feed = document.getElementById("simFeed");
      feed.innerHTML = `<div class="msg-pop bg-zinc-900 border border-white/10 rounded-xl px-3 py-2 self-start"><span class="text-zinc-400">@prospect:</span> <b>${kw}</b></div>`;
      setTimeout(() => {
        feed.innerHTML += `<div class="msg-pop bg-zinc-800/80 rounded-xl px-3 py-1.5 self-start text-[11px] text-zinc-300">↳ <b>@your_brand:</b> Sent you a DM! Check message requests ✨</div>`;
      }, 350);
      setTimeout(() => {
        feed.innerHTML += `<div class="msg-pop bg-indigo-600 text-white rounded-2xl rounded-br-sm px-3.5 py-2.5 self-end max-w-[85%] shadow-lg"><div class="text-[10px] opacity-75 mb-0.5">Instagram DM • Just now</div>${repliesMap[kw]}</div>`;
      }, 750);
    }
  </script>
</body>
</html>"""

AUTH_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>DropDM — Client Access</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body { background: #000; color: #f5f5f7; font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif; }
    .glass { background: rgba(24, 24, 27, 0.78); backdrop-filter: blur(24px); border: 1px solid rgba(255,255,255,0.1); }
  </style>
</head>
<body class="min-h-screen flex items-center justify-center p-4">
  <div class="glass rounded-3xl p-8 w-full max-w-sm shadow-2xl">
    <a href="/" class="text-xs text-zinc-400 hover:text-white">← Back to DropDM</a>
    <h1 id="authTitle" class="text-2xl font-bold mt-4">Client Sign In</h1>
    <p id="authSub" class="text-xs text-zinc-400 mt-1 mb-6">Access your private Instagram automation studio</p>

    <div class="space-y-3">
      <input id="inviteInput" type="text" placeholder="Private Invite Code" class="hidden w-full bg-black/60 border border-amber-500/40 rounded-xl px-4 py-3 text-sm uppercase tracking-wider focus:outline-none focus:border-amber-400" />
      <input id="nameInput" type="text" placeholder="Your Name / Brand" class="hidden w-full bg-black/60 border border-zinc-800 rounded-xl px-4 py-3 text-sm focus:outline-none focus:border-indigo-500" />
      <input id="emailInput" type="email" placeholder="Email address" class="w-full bg-black/60 border border-zinc-800 rounded-xl px-4 py-3 text-sm focus:outline-none focus:border-indigo-500" />
      <input id="pwdInput" type="password" placeholder="Password" class="w-full bg-black/60 border border-zinc-800 rounded-xl px-4 py-3 text-sm focus:outline-none focus:border-indigo-500" />
      <button onclick="submitAuth()" id="submitBtn" class="w-full bg-white text-black hover:bg-zinc-200 font-semibold py-3 rounded-full text-sm transition mt-2">Sign In</button>
    </div>

    <p id="errMsg" class="text-red-400 text-xs mt-3 hidden"></p>
    <p class="text-xs text-zinc-400 mt-6 text-center">
      <span id="switchText">Have a private invite code?</span>
      <button onclick="toggleMode()" id="switchBtn" class="text-white font-semibold ml-1 underline">Activate Account</button>
    </p>
  </div>

  <script>
    let isSignup = window.location.pathname === "/signup";
    function renderMode() {
      document.getElementById("authTitle").innerText = isSignup ? "Activate VIP Access" : "Client Sign In";
      document.getElementById("authSub").innerText = isSignup ? "Enter your private invite code to unlock unlimited Reels & Posts" : "Access your private Instagram automation studio";
      document.getElementById("inviteInput").classList.toggle("hidden", !isSignup);
      document.getElementById("nameInput").classList.toggle("hidden", !isSignup);
      document.getElementById("submitBtn").innerText = isSignup ? "Activate & Enter Studio" : "Sign In";
      document.getElementById("switchText").innerText = isSignup ? "Already activated?" : "Have a private invite code?";
      document.getElementById("switchBtn").innerText = isSignup ? "Sign In" : "Activate Account";
    }
    function toggleMode() { isSignup = !isSignup; renderMode(); }
    renderMode();

    async function submitAuth() {
      const err = document.getElementById("errMsg");
      err.classList.add("hidden");
      const endpoint = isSignup ? "/api/auth/signup" : "/api/auth/login";
      const payload = {
        invite_code: document.getElementById("inviteInput").value,
        name: document.getElementById("nameInput").value,
        email: document.getElementById("emailInput").value,
        password: document.getElementById("pwdInput").value
      };
      const res = await fetch(endpoint, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      const data = await res.json();
      if (!res.ok) { err.innerText = data.detail || "Auth failed"; err.classList.remove("hidden"); return; }
      localStorage.setItem("DropDM_token", data.token);
      window.location.href = "/dashboard";
    }
  </script>
</body>
</html>"""

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>DropDM VIP Studio</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body { background: #000; color: #f5f5f7; font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif; }
    .glass { background: rgba(24, 24, 27, 0.78); backdrop-filter: blur(24px); border: 1px solid rgba(255,255,255,0.09); }
  </style>
</head>
<body class="min-h-screen">
  <nav class="glass border-b border-white/10 sticky top-0 z-40">
    <div class="max-w-5xl mx-auto px-6 h-14 flex items-center justify-between">
      <div class="flex items-center gap-3">
        <a href="/" class="font-semibold text-sm flex items-center gap-2">
          <span class="w-2.5 h-2.5 rounded-full bg-gradient-to-tr from-indigo-500 to-pink-500"></span>
          DropDM Studio
        </a>
        <span id="igBadge" class="text-[11px] px-2.5 py-0.5 rounded-full bg-zinc-800 text-zinc-300">Loading...</span>
        <span class="hidden sm:inline-block text-[10px] px-2.5 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30 font-semibold">VIP UNLIMITED</span>
      </div>
      <div class="flex items-center gap-3">
        <button onclick="connectIG()" id="connectBtn" class="bg-gradient-to-r from-indigo-600 to-pink-600 hover:opacity-90 text-xs font-semibold px-4 py-1.5 rounded-full">Connect Instagram</button>
        <button onclick="logout()" class="text-xs text-zinc-400 hover:text-white">Logout</button>
      </div>
    </div>
  </nav>

  <main class="max-w-5xl mx-auto p-6 space-y-8">
    <section class="glass rounded-3xl p-6 space-y-4">
      <div class="flex items-center justify-between">
        <h2 id="formTitle" class="text-base font-semibold">New Post / Reel Automation</h2>
        <span class="text-[11px] text-zinc-400">Unlimited Posts & Reels Enabled</span>
      </div>
      <input type="hidden" id="editRuleId" />
      <div class="grid md:grid-cols-2 gap-4">
        <div>
          <label class="block text-xs text-zinc-400 mb-1.5">1. Target Post or Reel</label>
          <select id="mediaSelect" class="w-full bg-black/70 border border-zinc-800 rounded-xl px-4 py-2.5 text-sm">
            <option value="ALL">All Posts & Reels (Global)</option>
          </select>
        </div>
        <div>
          <label class="block text-xs text-zinc-400 mb-1.5">2. Trigger Keyword</label>
          <input id="kwInput" type="text" placeholder="e.g. link, price, drop" class="w-full bg-black/70 border border-zinc-800 rounded-xl px-4 py-2.5 text-sm" />
        </div>
      </div>
      <div>
        <label class="block text-xs text-zinc-400 mb-1.5">3. Auto-DM Message & Link</label>
        <textarea id="dmInput" rows="2" placeholder="Hey! Here is your link: https://..." class="w-full bg-black/70 border border-zinc-800 rounded-xl px-4 py-2.5 text-sm"></textarea>
      </div>
      <div class="flex gap-3">
        <button onclick="saveRule()" class="bg-white text-black hover:bg-zinc-200 px-5 py-2.5 rounded-full text-xs font-semibold">Save Automation</button>
        <button id="cancelBtn" onclick="resetForm()" class="hidden bg-zinc-800 px-4 py-2.5 rounded-full text-xs">Cancel</button>
      </div>
    </section>

    <section class="space-y-3">
      <h2 class="text-base font-semibold">Your Active Automations</h2>
      <div id="rulesList" class="grid md:grid-cols-2 gap-4"></div>
    </section>

    <section class="glass rounded-3xl p-6 space-y-4">
      <div class="flex items-center justify-between">
        <div>
          <h2 class="text-base font-semibold">Public Comment Auto-Replies</h2>
          <p class="text-xs text-zinc-400">Replies publicly with rotating variations after sending the DM</p>
        </div>
        <input id="publicReplyToggle" type="checkbox" class="w-5 h-5 accent-indigo-500" />
      </div>
      <textarea id="repliesTextarea" rows="3" class="w-full bg-black/70 border border-zinc-800 rounded-xl px-4 py-2.5 text-sm"></textarea>
      <button onclick="saveSettings()" class="bg-zinc-800 hover:bg-zinc-700 px-5 py-2 rounded-full text-xs font-semibold">Save Reply Settings</button>
    </section>

    <section class="glass rounded-3xl p-6">
      <h2 class="text-base font-semibold mb-4">Recent Auto-DM Activity</h2>
      <div class="overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="text-zinc-400 border-b border-zinc-800">
            <tr><th class="pb-3">User</th><th class="pb-3">Comment</th><th class="pb-3">Rule</th><th class="pb-3">Status</th><th class="pb-3">Time</th></tr>
          </thead>
          <tbody id="logsTable" class="divide-y divide-zinc-800/60"></tbody>
        </table>
      </div>
    </section>
  </main>

  <script>
    const token = localStorage.getItem("DropDM_token");
    if (!token) window.location.href = "/login";
    let igMediaMap = {};

    async function api(path, method = "GET", body = null) {
      const opts = { method, headers: { "Authorization": "Bearer " + token, "Content-Type": "application/json" } };
      if (body) opts.body = JSON.stringify(body);
      const res = await fetch(path, opts);
      if (res.status === 401) { logout(); throw new Error("Unauthorized"); }
      return res.json();
    }

    function logout() { localStorage.removeItem("DropDM_token"); window.location.href = "/login"; }

    async function connectIG() {
      const res = await api("/api/ig/connect-url");
      window.location.href = res.url;
    }

    async function init() {
      const mRes = await api("/api/media");
      const sel = document.getElementById("mediaSelect");
      (mRes.media || []).forEach(m => {
        igMediaMap[m.id] = m;
        const opt = document.createElement("option");
        opt.value = m.id; opt.textContent = m.label;
        sel.appendChild(opt);
      });
      await loadState();
    }

    async function loadState() {
      const data = await api("/api/state");
      const badge = document.getElementById("igBadge");
      badge.textContent = data.user.ig_connected ? `@${data.user.ig_username}` : "IG Not Connected";
      if (data.user.ig_connected) document.getElementById("connectBtn").textContent = "Reconnect IG";

      document.getElementById("rulesList").innerHTML = data.rules.length ? data.rules.map(r => `
        <div class="glass rounded-2xl p-5 flex flex-col justify-between gap-3">
          <div>
            <div class="flex justify-between items-center mb-2">
              <span class="bg-indigo-500/20 text-indigo-300 px-3 py-0.5 rounded-full text-xs font-semibold">#${r.keyword}</span>
              <span class="text-xs text-zinc-400">${r.hits} DMs sent</span>
            </div>
            <div class="text-[11px] text-amber-300 mb-2">${r.media_id === 'ALL' ? 'All Posts & Reels' : 'Locked: ' + r.media_label}</div>
            <p class="text-sm text-zinc-200 whitespace-pre-wrap">${r.dm_message}</p>
          </div>
          <div class="flex justify-between pt-3 border-t border-white/10 text-xs">
            <button onclick="toggleRule('${r.id}')" class="${r.active ? 'text-emerald-400' : 'text-zinc-500'} font-semibold">${r.active ? '● Active' : '○ Paused'}</button>
            <div class="space-x-2">
              <button onclick='editRule(${JSON.stringify(r)})' class="text-zinc-300">Edit</button>
              <button onclick="deleteRule('${r.id}')" class="text-red-400">Delete</button>
            </div>
          </div>
        </div>
      `).join("") : `<div class="text-xs text-zinc-500 col-span-2 py-4">No automations yet — create your first Post or Reel trigger above!</div>`;

      document.getElementById("publicReplyToggle").checked = data.settings.enable_public_reply;
      document.getElementById("repliesTextarea").value = (data.settings.public_replies || []).join("\\n");
      document.getElementById("logsTable").innerHTML = data.logs.length ? data.logs.map(l => `
        <tr>
          <td class="py-3 font-medium">@${l.username}</td>
          <td class="py-3 text-zinc-300">${l.comment_text}</td>
          <td class="py-3 text-indigo-300">#${l.keyword}</td>
          <td class="py-3">${l.dm_status === 200 ? '<span class="text-emerald-400">200 Sent</span>' : l.dm_status}</td>
          <td class="py-3 text-zinc-500">${l.created_at}</td>
        </tr>
      `).join("") : `<tr><td colspan="5" class="py-6 text-center text-zinc-500">No DMs logged yet</td></tr>`;
    }

    async function saveRule() {
      const id = document.getElementById("editRuleId").value || null;
      const keyword = document.getElementById("kwInput").value;
      const dm_message = document.getElementById("dmInput").value;
      const sel = document.getElementById("mediaSelect");
      const media_id = sel.value || "ALL";
      const media_label = media_id === "ALL" ? "All Posts & Reels" : (igMediaMap[media_id]?.label || media_id);
      await api("/api/rules", "POST", { id, keyword, dm_message, media_id, media_label });
      resetForm(); loadState();
    }

    function editRule(r) {
      document.getElementById("formTitle").innerText = "Edit Automation";
      document.getElementById("editRuleId").value = r.id;
      document.getElementById("kwInput").value = r.keyword;
      document.getElementById("dmInput").value = r.dm_message;
      document.getElementById("mediaSelect").value = r.media_id;
      document.getElementById("cancelBtn").classList.remove("hidden");
    }

    function resetForm() {
      document.getElementById("formTitle").innerText = "New Post / Reel Automation";
      document.getElementById("editRuleId").value = "";
      document.getElementById("kwInput").value = "";
      document.getElementById("dmInput").value = "";
      document.getElementById("mediaSelect").value = "ALL";
      document.getElementById("cancelBtn").classList.add("hidden");
    }

    async function toggleRule(id) { await api(`/api/rules/${id}/toggle`, "POST"); loadState(); }
    async function deleteRule(id) { if (confirm("Delete rule?")) { await api(`/api/rules/${id}`, "DELETE"); loadState(); } }
    async function saveSettings() {
      await api("/api/settings", "POST", {
        enable_public_reply: document.getElementById("publicReplyToggle").checked,
        public_replies: document.getElementById("repliesTextarea").value.split("\\n")
      });
      alert("Saved!");
    }
    init();
  </script>
</body>
</html>"""

SUPER_ADMIN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>DropDM — Super Admin Control</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body { background: #000; color: #f5f5f7; font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif; }
    .glass { background: rgba(24, 24, 27, 0.78); backdrop-filter: blur(24px); border: 1px solid rgba(255,255,255,0.1); }
  </style>
</head>
<body class="min-h-screen">
  <!-- Login Gate -->
  <div id="gateBox" class="min-h-screen flex items-center justify-center p-4">
    <div class="glass rounded-3xl p-8 w-full max-w-sm shadow-2xl">
      <a href="/" class="text-xs text-zinc-400 hover:text-white">← Back to DropDM</a>
      <h1 class="text-2xl font-bold mt-4">Owner Admin Panel</h1>
      <p class="text-xs text-zinc-400 mt-1 mb-6">Generate private invite keys & manage all users</p>
      <input id="adminPwd" type="password" placeholder="Super Admin Password" class="w-full bg-black/70 border border-zinc-800 rounded-xl px-4 py-3 text-sm mb-4 focus:outline-none focus:border-indigo-500" />
      <button onclick="unlockAdmin()" class="w-full bg-white text-black hover:bg-zinc-200 font-semibold py-3 rounded-full text-sm transition">Unlock Control Panel</button>
      <p id="gateErr" class="text-red-400 text-xs mt-3 hidden">Wrong admin password bro!</p>
    </div>
  </div>

  <!-- Admin Dashboard -->
  <div id="panelBox" class="hidden max-w-6xl mx-auto p-6 space-y-8">
    <header class="flex flex-wrap items-center justify-between gap-4 border-b border-white/10 pb-5">
      <div>
        <h1 class="text-2xl font-bold flex items-center gap-2">
          <span class="w-2.5 h-2.5 rounded-full bg-amber-400"></span>
          DropDM Owner Control Panel
        </h1>
        <p class="text-xs text-zinc-400 mt-1">Create private invite codes, manage connected IG accounts & live settings</p>
      </div>
      <div class="flex gap-3">
        <button onclick="loadAdmin()" class="glass hover:bg-white/10 px-4 py-2 rounded-full text-xs">Refresh</button>
        <button onclick="lockAdmin()" class="text-xs text-zinc-400 hover:text-white px-3 py-2">Logout</button>
      </div>
    </header>

    <!-- Generate New Private Invite Code -->
    <section class="glass rounded-3xl p-6 space-y-4">
      <h2 class="text-base font-semibold">Generate New Private Invite Key</h2>
      <div class="grid md:grid-cols-4 gap-3">
        <input id="newCode" type="text" placeholder="Custom Code (or leave blank)" class="bg-black/70 border border-zinc-800 rounded-xl px-4 py-2.5 text-sm uppercase" />
        <input id="newNote" type="text" placeholder="Client Name / Note (e.g. Rahil)" class="bg-black/70 border border-zinc-800 rounded-xl px-4 py-2.5 text-sm" />
        <input id="newUses" type="number" value="1" min="1" placeholder="Max Uses" class="bg-black/70 border border-zinc-800 rounded-xl px-4 py-2.5 text-sm" />
        <button onclick="createInvite()" class="bg-indigo-600 hover:bg-indigo-500 font-semibold rounded-xl text-sm py-2.5">+ Generate Key</button>
      </div>

      <div class="overflow-x-auto pt-2">
        <table class="w-full text-left text-xs">
          <thead class="text-zinc-400 border-b border-zinc-800">
            <tr><th class="pb-3">Invite Code</th><th class="pb-3">Client / Note</th><th class="pb-3">Usage</th><th class="pb-3">Status</th><th class="pb-3">Actions</th></tr>
          </thead>
          <tbody id="invitesTable" class="divide-y divide-zinc-800/60"></tbody>
        </table>
      </div>
    </section>

    <!-- Connected Users & Instagram Pages -->
    <section class="glass rounded-3xl p-6 space-y-4">
      <h2 class="text-base font-semibold">Registered Users & Connected Instagram Pages</h2>
      <div class="overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="text-zinc-400 border-b border-zinc-800">
            <tr><th class="pb-3">User</th><th class="pb-3">Instagram Page</th><th class="pb-3">Rules</th><th class="pb-3">DMs Sent</th><th class="pb-3">Status</th><th class="pb-3">Actions</th></tr>
          </thead>
          <tbody id="usersTable" class="divide-y divide-zinc-800/60"></tbody>
        </table>
      </div>
    </section>

    <!-- Global Website Controls -->
    <section class="glass rounded-3xl p-6 space-y-4">
      <h2 class="text-base font-semibold">Live Website Settings (No Code Deploy Needed)</h2>
      <div class="flex items-center justify-between">
        <div>
          <p class="text-sm font-medium">Allow New Invite Activations</p>
          <p class="text-xs text-zinc-400">Turn OFF to pause all new signups instantly</p>
        </div>
        <input id="allowSignupsChk" type="checkbox" class="w-5 h-5 accent-indigo-500" />
      </div>
      <div>
        <label class="block text-xs text-zinc-400 mb-1.5">Homepage Top Badge Text</label>
        <input id="heroBadgeInput" type="text" class="w-full bg-black/70 border border-zinc-800 rounded-xl px-4 py-2.5 text-sm" />
      </div>
      <button onclick="savePlatformConfig()" class="bg-white text-black hover:bg-zinc-200 px-5 py-2.5 rounded-full text-xs font-semibold">Save Live Website Settings</button>
    </section>
  </div>

  <script>
    let sPwd = localStorage.getItem("dropdm_super_admin") || "";

    async function adminApi(path, method = "GET", body = null) {
      const opts = { method, headers: { "X-Super-Admin": sPwd, "Content-Type": "application/json" } };
      if (body) opts.body = JSON.stringify(body);
      const res = await fetch(path, opts);
      if (res.status === 401) { lockAdmin(); throw new Error("Unauthorized"); }
      return res.json();
    }

    async function unlockAdmin() {
      sPwd = document.getElementById("adminPwd").value;
      try {
        await loadAdmin();
        localStorage.setItem("dropdm_super_admin", sPwd);
        document.getElementById("gateBox").classList.add("hidden");
        document.getElementById("panelBox").classList.remove("hidden");
      } catch {
        document.getElementById("gateErr").classList.remove("hidden");
      }
    }

    function lockAdmin() {
      localStorage.removeItem("dropdm_super_admin");
      sPwd = "";
      document.getElementById("panelBox").classList.add("hidden");
      document.getElementById("gateBox").classList.remove("hidden");
    }

    async function loadAdmin() {
      const data = await adminApi("/api/admin/overview");
      document.getElementById("invitesTable").innerHTML = data.invites.map(i => `
        <tr>
          <td class="py-3 font-mono font-bold text-amber-300">${i.code}</td>
          <td class="py-3 text-zinc-300">${i.note}</td>
          <td class="py-3">${i.used_count} / ${i.max_uses}</td>
          <td class="py-3">${i.active && i.used_count < i.max_uses ? '<span class="text-emerald-400">Available</span>' : '<span class="text-zinc-500">Used / Paused</span>'}</td>
          <td class="py-3 space-x-3">
            <button onclick="copyCode('${i.code}')" class="text-indigo-400 hover:underline">Copy</button>
            <button onclick="toggleInvite('${i.id}')" class="text-zinc-300 hover:underline">${i.active ? 'Disable' : 'Enable'}</button>
            <button onclick="deleteInvite('${i.id}')" class="text-red-400 hover:underline">Delete</button>
          </td>
        </tr>
      `).join("");

      document.getElementById("usersTable").innerHTML = data.users.map(u => `
        <tr>
          <td class="py-3"><div class="font-semibold">${u.name}</div><div class="text-zinc-500">${u.email}</div></td>
          <td class="py-3 text-indigo-300">${u.ig_username !== 'Not Connected' ? '@' + u.ig_username : '<span class="text-zinc-500">Not Connected</span>'}</td>
          <td class="py-3">${u.rules_count}</td>
          <td class="py-3">${u.dms_sent}</td>
          <td class="py-3">${u.blocked ? '<span class="text-red-400">Blocked</span>' : '<span class="text-emerald-400">Active</span>'}</td>
          <td class="py-3 space-x-3">
            <button onclick="toggleUser('${u.id}')" class="text-amber-300 hover:underline">${u.blocked ? 'Unblock' : 'Suspend'}</button>
            <button onclick="deleteUser('${u.id}')" class="text-red-400 hover:underline">Delete</button>
          </td>
        </tr>
      `).join("");

      document.getElementById("allowSignupsChk").checked = data.config.allow_signups;
      document.getElementById("heroBadgeInput").value = data.config.hero_badge;
    }

    function copyCode(c) { navigator.clipboard.writeText(c); alert("Copied: " + c); }

    async function createInvite() {
      const code = document.getElementById("newCode").value;
      const note = document.getElementById("newNote").value;
      const max_uses = document.getElementById("newUses").value;
      const res = await adminApi("/api/admin/invites", "POST", { code, note, max_uses });
      document.getElementById("newCode").value = "";
      document.getElementById("newNote").value = "";
      alert("Created Invite Key: " + res.code);
      loadAdmin();
    }

    async function toggleInvite(id) { await adminApi(`/api/admin/invites/${id}/toggle`, "POST"); loadAdmin(); }
    async function deleteInvite(id) { if (confirm("Delete invite key?")) { await adminApi(`/api/admin/invites/${id}`, "DELETE"); loadAdmin(); } }
    async function toggleUser(id) { await adminApi(`/api/admin/users/${id}/toggle-block`, "POST"); loadAdmin(); }
    async function deleteUser(id) { if (confirm("Delete user & rules?")) { await adminApi(`/api/admin/users/${id}`, "DELETE"); loadAdmin(); } }

    async function savePlatformConfig() {
      await adminApi("/api/admin/config", "POST", {
        allow_signups: document.getElementById("allowSignupsChk").checked,
        hero_badge: document.getElementById("heroBadgeInput").value
      });
      alert("Live website settings updated!");
    }

    if (sPwd) {
      document.getElementById("adminPwd").value = sPwd;
      unlockAdmin();
    }
  </script>
</body>
</html>"""

LEGAL_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>DropDM — Legal</title><script src="https://cdn.tailwindcss.com"></script></head>
<body class="bg-black text-zinc-300 max-w-3xl mx-auto p-8 font-sans space-y-6">
  <a href="/" class="text-xs text-indigo-400">← Back to DropDM</a>
  <h1 class="text-3xl font-bold text-white">Privacy Policy & Terms of Service</h1>
  <p class="text-sm leading-relaxed">DropDM uses the official Meta Instagram Graph API solely to read comment events on connected Instagram Business/Creator accounts and send user-configured automated Direct Messages and comment replies.</p>
  <p class="text-sm leading-relaxed">We do not sell, rent, or share Instagram user data or access tokens with third parties. Users may disconnect their Instagram account or delete all stored rules and logs at any time from their dashboard.</p>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
async def landing_page():
    cfg = platform_col.find_one({"_id": "main"}) if platform_col is not None else None
    badge = (cfg.get("hero_badge") if cfg else None) or "Private Invite-Only Engine • Official Meta Graph API"
    return LANDING_HTML.replace("__HERO_BADGE__", badge)


@app.get("/login", response_class=HTMLResponse)
async def login_page():
    return AUTH_HTML


@app.get("/signup", response_class=HTMLResponse)
async def signup_page():
    return AUTH_HTML


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page():
    return DASHBOARD_HTML


@app.get("/admin", response_class=HTMLResponse)
async def super_admin_page():
    return SUPER_ADMIN_HTML


@app.get("/privacy", response_class=HTMLResponse)
async def privacy_page():
    return LEGAL_HTML


@app.get("/terms", response_class=HTMLResponse)
async def terms_page():
    return LEGAL_HTML
