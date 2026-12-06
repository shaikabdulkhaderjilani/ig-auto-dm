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


# ---------------- SHARED LUXURY DESIGN SYSTEM ----------------

PREMIUM_HEAD = """
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <script src="https://cdn.tailwindcss.com"></script>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@500;600&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg: #050507;
      --surface: rgba(17, 17, 22, 0.68);
      --border: rgba(255, 255, 255, 0.08);
    }
    * { box-sizing: border-box; }
    body {
      background-color: var(--bg);
      color: #f4f4f6;
      font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
      overflow-x: hidden;
      -webkit-font-smoothing: antialiased;
    }
    .mono { font-family: 'JetBrains Mono', monospace; }
    /* Architectural Grid + Aurora Orbs */
    .bg-grid {
      background-image: linear-gradient(to right, rgba(255,255,255,0.03) 1px, transparent 1px),
                        linear-gradient(to bottom, rgba(255,255,255,0.03) 1px, transparent 1px);
      background-size: 56px 56px;
    }
    .aurora {
      position: fixed; inset: 0; pointer-events: none; z-index: 0; overflow: hidden;
    }
    .orb {
      position: absolute; border-radius: 9999px; filter: blur(130px); opacity: 0.42;
      animation: drift 16s ease-in-out infinite alternate;
    }
    .orb-1 { width: 520px; height: 520px; background: radial-gradient(circle, #6366f1, transparent 70%); top: -140px; left: -100px; }
    .orb-2 { width: 480px; height: 480px; background: radial-gradient(circle, #ec4899, transparent 70%); top: 20%; right: -140px; animation-delay: -5s; }
    .orb-3 { width: 420px; height: 420px; background: radial-gradient(circle, #f59e0b, transparent 70%); bottom: -160px; left: 30%; opacity: 0.22; animation-delay: -10s; }
    @keyframes drift {
      0% { transform: translate(0, 0) scale(1); }
      100% { transform: translate(40px, 30px) scale(1.12); }
    }
    /* Luxury Glass + Mouse Spotlight */
    .lux-card {
      position: relative;
      background: linear-gradient(180deg, rgba(26,26,34,0.72) 0%, rgba(12,12,16,0.85) 100%);
      backdrop-filter: blur(28px);
      -webkit-backdrop-filter: blur(28px);
      border: 1px solid rgba(255,255,255,0.09);
      box-shadow: 0 24px 60px -15px rgba(0,0,0,0.75), inset 0 1px 0 0 rgba(255,255,255,0.08);
      transition: transform 0.55s cubic-bezier(0.16, 1, 0.3, 1), border-color 0.4s ease, box-shadow 0.5s ease;
    }
    .lux-card::before {
      content: ""; position: absolute; inset: 0; border-radius: inherit; pointer-events: none;
      background: radial-gradient(500px circle at var(--mx, 50%) var(--my, 0%), rgba(255,255,255,0.07), transparent 45%);
      opacity: 0; transition: opacity 0.4s ease;
    }
    .lux-card:hover::before { opacity: 1; }
    .lux-hover:hover {
      transform: translateY(-5px);
      border-color: rgba(255,255,255,0.2);
      box-shadow: 0 32px 70px -15px rgba(99,102,241,0.18), inset 0 1px 0 0 rgba(255,255,255,0.14);
    }
    /* Shimmer Primary CTA */
    .btn-prime {
      position: relative; overflow: hidden;
      background: linear-gradient(135deg, #ffffff 0%, #e4e4e7 100%);
      color: #09090b; font-weight: 600;
      box-shadow: 0 10px 30px -6px rgba(255,255,255,0.25);
      transition: transform 0.35s cubic-bezier(0.16, 1, 0.3, 1), box-shadow 0.35s ease;
    }
    .btn-prime:hover { transform: translateY(-2px) scale(1.015); box-shadow: 0 16px 38px -6px rgba(255,255,255,0.35); }
    .btn-prime::after {
      content: ""; position: absolute; top: 0; left: -120%; width: 60%; height: 100%;
      background: linear-gradient(90deg, transparent, rgba(255,255,255,0.8), transparent);
      transform: skewX(-20deg); transition: left 0.7s ease;
    }
    .btn-prime:hover::after { left: 160%; }
    /* Inputs */
    .lux-input {
      background: rgba(8, 8, 12, 0.82);
      border: 1px solid rgba(255, 255, 255, 0.1);
      transition: border-color 0.25s ease, box-shadow 0.25s ease, background 0.25s ease;
    }
    .lux-input:focus {
      outline: none;
      border-color: #818cf8;
      background: rgba(12, 12, 18, 0.95);
      box-shadow: 0 0 0 4px rgba(99, 102, 241, 0.15);
    }
    /* Staggered Spring Animations */
    .stagger { opacity: 0; transform: translateY(26px) scale(0.985); transition: opacity 0.85s cubic-bezier(0.16, 1, 0.3, 1), transform 0.85s cubic-bezier(0.16, 1, 0.3, 1); }
    .stagger.in { opacity: 1; transform: translateY(0) scale(1); }
    .hero-title { background: linear-gradient(180deg, #ffffff 25%, #8e8e98 100%); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }
    .grad-text { background: linear-gradient(135deg, #818cf8 0%, #f472b6 50%, #fbbf24 100%); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }
    @keyframes floatPhone { 0%, 100% { transform: translateY(0px) rotate(0deg); } 50% { transform: translateY(-12px) rotate(0.6deg); } }
    .phone-float { animation: floatPhone 7s ease-in-out infinite; }
    @keyframes msgSlide { 0% { opacity: 0; transform: translateY(14px) scale(0.93); } 100% { opacity: 1; transform: translateY(0) scale(1); } }
    .msg-anim { animation: msgSlide 0.5s cubic-bezier(0.16, 1, 0.3, 1) forwards; }
    /* Toast */
    #toast { position: fixed; bottom: 24px; right: 24px; z-index: 9999; transform: translateY(120%); opacity: 0; transition: all 0.4s cubic-bezier(0.16, 1, 0.3, 1); }
    #toast.show { transform: translateY(0); opacity: 1; }
  </style>
"""

PREMIUM_SCRIPTS = """
  <div id="toast" class="lux-card px-4 py-3 rounded-2xl text-xs font-medium text-white flex items-center gap-2.5 border border-indigo-500/30">
    <span class="w-2 h-2 rounded-full bg-emerald-400"></span>
    <span id="toastMsg">Done</span>
  </div>
  <script>
    function showToast(msg) {
      const t = document.getElementById("toast");
      document.getElementById("toastMsg").textContent = msg;
      t.classList.add("show");
      setTimeout(() => t.classList.remove("show"), 2600);
    }
    const io = new IntersectionObserver(entries => {
      entries.forEach((e, idx) => {
        if (e.isIntersecting) {
          setTimeout(() => e.target.classList.add("in"), idx * 70);
        }
      });
    }, { threshold: 0.08 });
    document.querySelectorAll(".stagger").forEach(el => io.observe(el));

    document.addEventListener("mousemove", e => {
      document.querySelectorAll(".lux-card").forEach(card => {
        const r = card.getBoundingClientRect();
        card.style.setProperty("--mx", (e.clientX - r.left) + "px");
        card.style.setProperty("--my", (e.clientY - r.top) + "px");
      });
    });
  </script>
"""


# ---------------- FRONTEND PAGES ----------------

LANDING_HTML = f"""<!DOCTYPE html>
<html lang="en" class="scroll-smooth">
<head>
  <title>DropDM — Private Instagram Automation Studio</title>
  {PREMIUM_HEAD}
</head>
<body class="bg-grid">
  <div class="aurora"><div class="orb orb-1"></div><div class="orb orb-2"></div><div class="orb orb-3"></div></div>

  <!-- Floating Glass Navbar -->
  <nav class="fixed top-4 inset-x-0 z-50 px-4">
    <div class="max-w-5xl mx-auto lux-card rounded-full px-6 h-14 flex items-center justify-between">
      <a href="/" class="font-bold tracking-tight text-sm flex items-center gap-2.5">
        <span class="w-7 h-7 rounded-xl bg-gradient-to-tr from-indigo-500 via-pink-500 to-amber-400 flex items-center justify-center text-white text-xs font-black shadow-lg shadow-indigo-500/30">D</span>
        <span>DropDM</span>
      </a>
      <div class="hidden md:flex items-center gap-8 text-xs font-medium text-zinc-400">
        <a href="#simulator" class="hover:text-white transition">Live Engine</a>
        <a href="#capabilities" class="hover:text-white transition">Architecture</a>
        <a href="#workflow" class="hover:text-white transition">Onboarding</a>
      </div>
      <div class="flex items-center gap-2.5">
        <a href="/login" class="text-xs font-medium text-zinc-300 hover:text-white px-3.5 py-2 rounded-full hover:bg-white/5 transition">Client Login</a>
        <a href="/signup" class="btn-prime text-xs px-4 py-2 rounded-full">Activate Key</a>
      </div>
    </div>
  </nav>

  <!-- Hero -->
  <section class="relative z-10 pt-40 pb-24 px-6 text-center max-w-5xl mx-auto">
    <div class="stagger inline-flex items-center gap-2.5 px-4 py-1.5 rounded-full lux-card text-[11px] font-medium text-zinc-300 mb-8">
      <span class="relative flex h-2 w-2">
        <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-amber-400 opacity-75"></span>
        <span class="relative inline-flex rounded-full h-2 w-2 bg-amber-400"></span>
      </span>
      __HERO_BADGE__
    </div>

    <h1 class="stagger text-5xl sm:text-7xl md:text-[5.25rem] font-extrabold tracking-tight leading-[1.03] hero-title">
      Every comment.<br />An instant <span class="grad-text">private DM.</span>
    </h1>

    <p class="stagger text-zinc-400 text-base md:text-xl max-w-2xl mx-auto mt-7 font-normal leading-relaxed">
      Precision automation built for high-growth creators & brands. Lock dedicated links to individual Reels, boost engagement with rotating public replies, and capture leads 24/7.
    </p>

    <div class="stagger mt-10 flex flex-wrap items-center justify-center gap-4">
      <a href="/signup" class="btn-prime text-sm px-8 py-4 rounded-full">Enter Private Invite Key →</a>
      <a href="#simulator" class="lux-card lux-hover text-sm font-medium px-8 py-4 rounded-full text-zinc-200">Experience Live Demo</a>
    </div>

    <!-- Trust Metrics Strip -->
    <div class="stagger grid grid-cols-3 gap-4 max-w-2xl mx-auto mt-16 pt-10 border-t border-white/10">
      <div>
        <div class="text-2xl md:text-3xl font-bold text-white">&lt; 0.8s</div>
        <div class="text-[11px] text-zinc-500 mt-1 uppercase tracking-wider">Webhook Latency</div>
      </div>
      <div>
        <div class="text-2xl md:text-3xl font-bold grad-text">Unlimited</div>
        <div class="text-[11px] text-zinc-500 mt-1 uppercase tracking-wider">Posts & Reels</div>
      </div>
      <div>
        <div class="text-2xl md:text-3xl font-bold text-white">100%</div>
        <div class="text-[11px] text-zinc-500 mt-1 uppercase tracking-wider">Official Graph API</div>
      </div>
    </div>
  </section>

  <!-- Interactive iPhone Simulator -->
  <section id="simulator" class="relative z-10 py-16 px-6 max-w-5xl mx-auto">
    <div class="stagger lux-card rounded-[2.5rem] p-8 md:p-14 grid md:grid-cols-2 gap-12 items-center">
      <div class="space-y-6">
        <div class="inline-block text-[11px] font-semibold uppercase tracking-[0.2em] text-indigo-400">Real-Time Simulation</div>
        <h2 class="text-3xl md:text-4xl font-bold tracking-tight leading-tight">Watch automation fire in milliseconds.</h2>
        <p class="text-sm text-zinc-400 leading-relaxed">
          Tap any keyword below to simulate a follower commenting on your Reel. See how DropDM dispatches a personalized DM while posting an algorithm-boosting public reply.
        </p>
        <div class="flex flex-wrap gap-3 pt-1">
          <button onclick="runSim('LINK')" class="btn-prime text-xs px-5 py-3 rounded-full">Comment "LINK"</button>
          <button onclick="runSim('PRICE')" class="lux-card lux-hover text-xs font-semibold px-5 py-3 rounded-full">Comment "PRICE"</button>
          <button onclick="runSim('VIP')" class="lux-card lux-hover text-xs font-semibold px-5 py-3 rounded-full">Comment "VIP"</button>
        </div>
      </div>

      <!-- Pro iPhone Frame -->
      <div class="phone-float mx-auto w-full max-w-[320px] rounded-[2.8rem] p-3 bg-gradient-to-b from-zinc-700/40 to-zinc-900/90 border border-white/15 shadow-2xl">
        <div class="bg-[#08080b] rounded-[2.3rem] p-4 border border-white/5">
          <div class="w-24 h-5 bg-black rounded-full mx-auto mb-4 border border-white/5"></div>
          <div class="bg-zinc-900/90 rounded-2xl p-3.5 mb-3.5 border border-white/10">
            <div class="flex items-center gap-2.5 mb-2">
              <div class="w-7 h-7 rounded-full bg-gradient-to-tr from-amber-500 via-pink-500 to-indigo-500 p-[1.5px]">
                <div class="w-full h-full bg-black rounded-full"></div>
              </div>
              <div>
                <div class="text-xs font-semibold leading-none">@your_brand</div>
                <div class="text-[10px] text-zinc-500 mt-0.5">Original Reel</div>
              </div>
              <span class="ml-auto text-[10px] px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400 font-medium">Live</span>
            </div>
            <p class="text-xs text-zinc-300 leading-relaxed">Comment <span class="text-indigo-400 font-semibold">"LINK"</span> below and I’ll DM you the private brochure instantly!</p>
          </div>
          <div id="simFeed" class="space-y-2.5 min-h-[205px] flex flex-col justify-end text-xs">
            <div class="text-center text-[11px] text-zinc-500 py-10">Select a keyword trigger to preview →</div>
          </div>
        </div>
      </div>
    </div>
  </section>

  <!-- Bento Capabilities -->
  <section id="capabilities" class="relative z-10 py-20 px-6 max-w-6xl mx-auto">
    <div class="stagger text-center mb-14">
      <h2 class="text-3xl md:text-5xl font-bold tracking-tight">Built like a flagship instrument.</h2>
      <p class="text-zinc-400 text-sm md:text-base mt-3">Zero clutter. Pure conversion speed across every single Reel and Post.</p>
    </div>
    <div class="grid md:grid-cols-3 gap-5">
      <div class="stagger lux-card lux-hover rounded-3xl p-8 md:col-span-2">
        <div class="w-10 h-10 rounded-2xl bg-indigo-500/15 border border-indigo-500/30 flex items-center justify-center text-indigo-400 font-bold mb-5">01</div>
        <h3 class="text-xl font-bold">Per-Reel & Per-Post Precision Locking</h3>
        <p class="text-xs text-zinc-400 mt-2.5 leading-relaxed max-w-xl">Pick any specific Reel or Post directly from your live Instagram media feed and attach isolated keywords & DM funnels—no accidental cross-triggers on older content.</p>
      </div>
      <div class="stagger lux-card lux-hover rounded-3xl p-8">
        <div class="w-10 h-10 rounded-2xl bg-pink-500/15 border border-pink-500/30 flex items-center justify-center text-pink-400 font-bold mb-5">02</div>
        <h3 class="text-xl font-bold">Sub-Second Webhooks</h3>
        <p class="text-xs text-zinc-400 mt-2.5 leading-relaxed">Async FastAPI architecture delivers your DM while the viewer is still watching your Reel.</p>
      </div>
      <div class="stagger lux-card lux-hover rounded-3xl p-8">
        <div class="w-10 h-10 rounded-2xl bg-amber-500/15 border border-amber-500/30 flex items-center justify-center text-amber-400 font-bold mb-5">03</div>
        <h3 class="text-xl font-bold">Anti-Spam Deduplication</h3>
        <p class="text-xs text-zinc-400 mt-2.5 leading-relaxed">Intelligent state tracking ensures a follower receives one clean DM per post even if they comment repeatedly.</p>
      </div>
      <div class="stagger lux-card lux-hover rounded-3xl p-8 md:col-span-2">
        <div class="w-10 h-10 rounded-2xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center text-emerald-400 font-bold mb-5">04</div>
        <h3 class="text-xl font-bold">Algorithm-Boosting Public Comment Replies</h3>
        <p class="text-xs text-zinc-400 mt-2.5 leading-relaxed max-w-xl">Automatically posts natural, rotating public replies underneath every triggered comment—doubling your comment velocity and signaling the Instagram Explore algorithm.</p>
      </div>
    </div>
  </section>

  <!-- Onboarding Steps -->
  <section id="workflow" class="relative z-10 py-16 px-6 max-w-5xl mx-auto">
    <div class="stagger lux-card rounded-[2.5rem] p-8 md:p-14 text-center space-y-10">
      <div>
        <h2 class="text-3xl md:text-4xl font-bold tracking-tight">Activated in 60 seconds.</h2>
        <p class="text-xs text-zinc-400 mt-2">Official Meta OAuth — your Instagram password never touches our servers.</p>
      </div>
      <div class="grid md:grid-cols-3 gap-6 text-left">
        <div class="bg-black/50 border border-white/10 rounded-2xl p-6">
          <span class="mono text-[11px] text-indigo-400 font-semibold">STEP 01</span>
          <h3 class="font-semibold text-base mt-2">Redeem Invite Key</h3>
          <p class="text-xs text-zinc-400 mt-1.5 leading-relaxed">Unlock your private VIP workspace using your single-use activation code.</p>
        </div>
        <div class="bg-black/50 border border-white/10 rounded-2xl p-6">
          <span class="mono text-[11px] text-pink-400 font-semibold">STEP 02</span>
          <h3 class="font-semibold text-base mt-2">One-Click Meta Login</h3>
          <p class="text-xs text-zinc-400 mt-1.5 leading-relaxed">Authorize your Instagram Business or Creator account via official Meta OAuth.</p>
        </div>
        <div class="bg-black/50 border border-white/10 rounded-2xl p-6">
          <span class="mono text-[11px] text-emerald-400 font-semibold">STEP 03</span>
          <h3 class="font-semibold text-base mt-2">Automate Unlimited Reels</h3>
          <p class="text-xs text-zinc-400 mt-1.5 leading-relaxed">Select Reels, bind keywords, and watch DMs & comment replies fire 24/7.</p>
        </div>
      </div>
      <div>
        <a href="/login" class="btn-prime inline-block text-sm px-9 py-4 rounded-full">Enter Client Studio →</a>
      </div>
    </div>
  </section>

  <footer class="relative z-10 border-t border-white/10 py-10 px-6 text-xs text-zinc-500 mt-12">
    <div class="max-w-6xl mx-auto flex flex-wrap items-center justify-between gap-4">
      <span>© 2026 DropDM • Private Automation Infrastructure</span>
      <div class="flex gap-6">
        <a href="/privacy" class="hover:text-zinc-300 transition">Privacy Policy</a>
        <a href="/terms" class="hover:text-zinc-300 transition">Terms of Service</a>
        <a href="/admin" class="hover:text-zinc-300 transition">Owner Panel</a>
      </div>
    </div>
  </footer>

  {PREMIUM_SCRIPTS}
  <script>
    const simReplies = {{
      LINK: "Hey! Here is your private link & full brochure: https://yourbrand.com/drop 🔥",
      PRICE: "Just sent complete pricing & availability details straight to your inbox!",
      VIP: "VIP priority access unlocked! View the exclusive catalog here: https://yourbrand.com/vip"
    }};
    function runSim(kw) {{
      const feed = document.getElementById("simFeed");
      feed.innerHTML = `<div class="msg-anim bg-zinc-900 border border-white/10 rounded-2xl px-3.5 py-2 self-start"><span class="text-zinc-400">@prospect:</span> <b class="text-white">${{kw}}</b></div>`;
      setTimeout(() => {{
        feed.innerHTML += `<div class="msg-anim bg-zinc-800/70 rounded-xl px-3 py-1.5 self-start text-[11px] text-zinc-300">↳ <b class="text-white">@your_brand:</b> Sent you a DM! Check message requests ✨</div>`;
      }}, 350);
      setTimeout(() => {{
        feed.innerHTML += `<div class="msg-anim bg-gradient-to-r from-indigo-600 to-purple-600 text-white rounded-2xl rounded-br-sm px-3.5 py-2.5 self-end max-w-[86%] shadow-xl"><div class="text-[10px] text-indigo-200 mb-0.5">Instagram Direct • Just now</div>${{simReplies[kw]}}</div>`;
      }}, 750);
    }}
  </script>
</body>
</html>"""

AUTH_HTML = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <title>DropDM — Vault Access</title>
  {PREMIUM_HEAD}
</head>
<body class="bg-grid min-h-screen flex items-center justify-center p-4">
  <div class="aurora"><div class="orb orb-1"></div><div class="orb orb-2"></div></div>

  <div class="relative z-10 w-full max-w-md stagger">
    <div class="lux-card rounded-[2rem] p-8 md:p-10">
      <div class="flex items-center justify-between mb-6">
        <a href="/" class="inline-flex items-center gap-2 text-xs text-zinc-400 hover:text-white transition">
          <span class="w-6 h-6 rounded-lg bg-gradient-to-tr from-indigo-500 to-pink-500 flex items-center justify-center text-white font-black text-[11px]">D</span>
          <span>Back to DropDM</span>
        </a>
        <span class="text-[10px] mono uppercase tracking-widest px-2.5 py-1 rounded-full bg-amber-500/10 text-amber-300 border border-amber-500/20">Private Access</span>
      </div>

      <h1 id="authTitle" class="text-3xl font-bold tracking-tight hero-title">Client Sign In</h1>
      <p id="authSub" class="text-xs text-zinc-400 mt-1.5 mb-7 leading-relaxed">Enter your credentials to access your private Instagram automation studio.</p>

      <div class="space-y-3.5">
        <div id="inviteWrap" class="hidden">
          <label class="block text-[11px] font-medium text-amber-300 mb-1.5">Private Invite Key</label>
          <input id="inviteInput" type="text" placeholder="e.g. RAHILVIP" class="lux-input mono w-full rounded-xl px-4 py-3 text-sm uppercase tracking-widest text-amber-200 border-amber-500/30" />
        </div>
        <div id="nameWrap" class="hidden">
          <label class="block text-[11px] font-medium text-zinc-400 mb-1.5">Creator / Brand Name</label>
          <input id="nameInput" type="text" placeholder="Your Name or Brand" class="lux-input w-full rounded-xl px-4 py-3 text-sm" />
        </div>
        <div>
          <label class="block text-[11px] font-medium text-zinc-400 mb-1.5">Email Address</label>
          <input id="emailInput" type="email" placeholder="you@brand.com" class="lux-input w-full rounded-xl px-4 py-3 text-sm" />
        </div>
        <div>
          <label class="block text-[11px] font-medium text-zinc-400 mb-1.5">Password</label>
          <input id="pwdInput" type="password" placeholder="••••••••" class="lux-input w-full rounded-xl px-4 py-3 text-sm" />
        </div>

        <button onclick="submitAuth()" id="submitBtn" class="btn-prime w-full py-3.5 rounded-full text-sm mt-3">Sign In to Studio →</button>
      </div>

      <p id="errMsg" class="text-red-400 text-xs mt-4 bg-red-500/10 border border-red-500/20 rounded-xl px-3.5 py-2.5 hidden"></p>

      <div class="mt-7 pt-6 border-t border-white/10 text-center text-xs text-zinc-400">
        <span id="switchText">Received a private invite key?</span>
        <button onclick="toggleMode()" id="switchBtn" class="text-white font-semibold ml-1.5 hover:text-indigo-300 transition underline underline-offset-4">Activate VIP Account</button>
      </div>
    </div>
  </div>

  {PREMIUM_SCRIPTS}
  <script>
    let isSignup = window.location.pathname === "/signup";
    function renderMode() {{
      document.getElementById("authTitle").innerText = isSignup ? "Activate VIP Studio" : "Client Sign In";
      document.getElementById("authSub").innerText = isSignup
        ? "Redeem your single-use invite key to unlock unlimited Reels & Posts automation."
        : "Enter your credentials to access your private Instagram automation studio.";
      document.getElementById("inviteWrap").classList.toggle("hidden", !isSignup);
      document.getElementById("nameWrap").classList.toggle("hidden", !isSignup);
      document.getElementById("submitBtn").innerText = isSignup ? "Activate & Enter Studio →" : "Sign In to Studio →";
      document.getElementById("switchText").innerText = isSignup ? "Already activated your account?" : "Received a private invite key?";
      document.getElementById("switchBtn").innerText = isSignup ? "Sign In" : "Activate VIP Account";
    }}
    function toggleMode() {{ isSignup = !isSignup; renderMode(); }}
    renderMode();

    async function submitAuth() {{
      const err = document.getElementById("errMsg");
      err.classList.add("hidden");
      const endpoint = isSignup ? "/api/auth/signup" : "/api/auth/login";
      const payload = {{
        invite_code: document.getElementById("inviteInput").value,
        name: document.getElementById("nameInput").value,
        email: document.getElementById("emailInput").value,
        password: document.getElementById("pwdInput").value
      }};
      const res = await fetch(endpoint, {{ method: "POST", headers: {{ "Content-Type": "application/json" }}, body: JSON.stringify(payload) }});
      const data = await res.json();
      if (!res.ok) {{ err.innerText = data.detail || "Authentication failed"; err.classList.remove("hidden"); return; }}
      localStorage.setItem("DropDM_token", data.token);
      window.location.href = "/dashboard";
    }}
  </script>
</body>
</html>"""

DASHBOARD_HTML = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <title>DropDM — VIP Automation Studio</title>
  {PREMIUM_HEAD}
</head>
<body class="bg-grid min-h-screen pb-16">
  <div class="aurora"><div class="orb orb-1"></div><div class="orb orb-2"></div></div>

  <!-- Top Bar -->
  <nav class="sticky top-0 z-40 px-4 pt-3">
    <div class="max-w-6xl mx-auto lux-card rounded-full px-6 h-14 flex items-center justify-between">
      <div class="flex items-center gap-3">
        <a href="/" class="font-bold text-sm flex items-center gap-2.5">
          <span class="w-7 h-7 rounded-xl bg-gradient-to-tr from-indigo-500 via-pink-500 to-amber-400 flex items-center justify-center text-white text-xs font-black">D</span>
          <span>DropDM</span>
        </a>
        <span id="igBadge" class="text-[11px] font-medium px-3 py-1 rounded-full bg-white/5 border border-white/10 text-zinc-300">Loading...</span>
        <span class="hidden sm:inline-flex items-center gap-1.5 text-[10px] mono px-2.5 py-1 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30 font-semibold">
          ★ VIP UNLIMITED
        </span>
      </div>
      <div class="flex items-center gap-3">
        <button onclick="connectIG()" id="connectBtn" class="bg-gradient-to-r from-indigo-500 via-purple-500 to-pink-500 hover:opacity-95 text-white text-xs font-semibold px-4 py-2 rounded-full shadow-lg shadow-indigo-500/25 transition">Connect Instagram</button>
        <button onclick="logout()" class="text-xs text-zinc-400 hover:text-white px-2.5 py-1.5 transition">Logout</button>
      </div>
    </div>
  </nav>

  <main class="relative z-10 max-w-6xl mx-auto px-4 md:px-6 pt-8 space-y-8">
    <!-- Live KPI Strip -->
    <div class="grid grid-cols-2 md:grid-cols-4 gap-4 stagger">
      <div class="lux-card rounded-2xl p-5">
        <div class="text-[11px] text-zinc-400 uppercase tracking-wider">Active Rules</div>
        <div id="kpiRules" class="text-2xl font-bold mt-1">0</div>
      </div>
      <div class="lux-card rounded-2xl p-5">
        <div class="text-[11px] text-zinc-400 uppercase tracking-wider">Total DMs Sent</div>
        <div id="kpiDms" class="text-2xl font-bold grad-text mt-1">0</div>
      </div>
      <div class="lux-card rounded-2xl p-5">
        <div class="text-[11px] text-zinc-400 uppercase tracking-wider">Posts & Reels</div>
        <div class="text-2xl font-bold text-white mt-1">Unlimited</div>
      </div>
      <div class="lux-card rounded-2xl p-5">
        <div class="text-[11px] text-zinc-400 uppercase tracking-wider">Engine Status</div>
        <div class="text-sm font-semibold text-emerald-400 mt-2 flex items-center gap-2">
          <span class="w-2 h-2 rounded-full bg-emerald-400 animate-ping"></span> Online 24/7
        </div>
      </div>
    </div>

    <!-- Automation Builder -->
    <section class="lux-card rounded-3xl p-6 md:p-8 space-y-5 stagger">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 id="formTitle" class="text-lg font-bold">Create Reel / Post Automation</h2>
          <p class="text-xs text-zinc-400 mt-0.5">Bind a specific Reel or Post to a trigger keyword and instant DM link</p>
        </div>
        <span class="text-[11px] mono text-indigo-300 bg-indigo-500/10 border border-indigo-500/20 px-3 py-1 rounded-full">Post-Locked Engine</span>
      </div>
      <input type="hidden" id="editRuleId" />
      <div class="grid md:grid-cols-2 gap-4">
        <div>
          <label class="block text-xs font-medium text-zinc-300 mb-1.5">1. Target Post or Reel</label>
          <select id="mediaSelect" class="lux-input w-full rounded-xl px-4 py-3 text-sm">
            <option value="ALL">All Posts & Reels (Global Fallback)</option>
          </select>
        </div>
        <div>
          <label class="block text-xs font-medium text-zinc-300 mb-1.5">2. Comment Trigger Keyword</label>
          <input id="kwInput" type="text" placeholder="e.g. link, price, drop, info" class="lux-input w-full rounded-xl px-4 py-3 text-sm" />
        </div>
      </div>
      <div>
        <label class="block text-xs font-medium text-zinc-300 mb-1.5">3. Automated Direct Message & Link</label>
        <textarea id="dmInput" rows="3" placeholder="Hey! Thanks for commenting — here is your direct link: https://..." class="lux-input w-full rounded-xl px-4 py-3 text-sm"></textarea>
      </div>
      <div class="flex items-center gap-3 pt-1">
        <button onclick="saveRule()" class="btn-prime px-6 py-3 rounded-full text-xs">Save Automation</button>
        <button id="cancelBtn" onclick="resetForm()" class="hidden lux-card px-5 py-3 rounded-full text-xs text-zinc-300">Cancel Edit</button>
      </div>
    </section>

    <!-- Active Automations Grid -->
    <section class="space-y-4 stagger">
      <div class="flex items-center justify-between">
        <h2 class="text-lg font-bold">Active Automations</h2>
        <span class="text-xs text-zinc-500">Click status to pause or resume</span>
      </div>
      <div id="rulesList" class="grid md:grid-cols-2 gap-4"></div>
    </section>

    <!-- Public Replies + Logs Split -->
    <div class="grid lg:grid-cols-5 gap-6 stagger">
      <section class="lux-card rounded-3xl p-6 space-y-4 lg:col-span-2">
        <div class="flex items-center justify-between">
          <div>
            <h2 class="text-base font-bold">Public Comment Replies</h2>
            <p class="text-xs text-zinc-400 mt-0.5">Rotating replies boost Reel reach</p>
          </div>
          <input id="publicReplyToggle" type="checkbox" class="w-5 h-5 accent-indigo-500 cursor-pointer" />
        </div>
        <textarea id="repliesTextarea" rows="4" class="lux-input w-full rounded-xl px-4 py-3 text-xs leading-relaxed"></textarea>
        <button onclick="saveSettings()" class="w-full lux-card lux-hover py-2.5 rounded-full text-xs font-semibold text-white">Save Reply Variations</button>
      </section>

      <section class="lux-card rounded-3xl p-6 lg:col-span-3">
        <div class="flex items-center justify-between mb-4">
          <h2 class="text-base font-bold">Live Auto-DM Delivery Feed</h2>
          <button onclick="loadState()" class="text-xs text-indigo-400 hover:text-indigo-300">Refresh</button>
        </div>
        <div class="overflow-x-auto">
          <table class="w-full text-left text-xs">
            <thead class="text-zinc-400 border-b border-white/10">
              <tr><th class="pb-3">Prospect</th><th class="pb-3">Comment</th><th class="pb-3">Trigger</th><th class="pb-3">Status</th><th class="pb-3">Time</th></tr>
            </thead>
            <tbody id="logsTable" class="divide-y divide-white/5"></tbody>
          </table>
        </div>
      </section>
    </div>
  </main>

  {PREMIUM_SCRIPTS}
  <script>
    const token = localStorage.getItem("DropDM_token");
    if (!token) window.location.href = "/login";
    let igMediaMap = {{}};

    async function api(path, method = "GET", body = null) {{
      const opts = {{ method, headers: {{ "Authorization": "Bearer " + token, "Content-Type": "application/json" }} }};
      if (body) opts.body = JSON.stringify(body);
      const res = await fetch(path, opts);
      if (res.status === 401) {{ logout(); throw new Error("Unauthorized"); }}
      return res.json();
    }}

    function logout() {{ localStorage.removeItem("DropDM_token"); window.location.href = "/login"; }}

    async function connectIG() {{
      const res = await api("/api/ig/connect-url");
      window.location.href = res.url;
    }}

    async function init() {{
      const mRes = await api("/api/media");
      const sel = document.getElementById("mediaSelect");
      (mRes.media || []).forEach(m => {{
        igMediaMap[m.id] = m;
        const opt = document.createElement("option");
        opt.value = m.id; opt.textContent = m.label;
        sel.appendChild(opt);
      }});
      await loadState();
    }}

    async function loadState() {{
      const data = await api("/api/state");
      const badge = document.getElementById("igBadge");
      badge.textContent = data.user.ig_connected ? `@${{data.user.ig_username}}` : "IG Not Connected";
      if (data.user.ig_connected) document.getElementById("connectBtn").textContent = "Reconnect IG";

      document.getElementById("kpiRules").textContent = data.rules.length;
      document.getElementById("kpiDms").textContent = data.rules.reduce((s, r) => s + (r.hits || 0), 0);

      document.getElementById("rulesList").innerHTML = data.rules.length ? data.rules.map(r => `
        <div class="lux-card lux-hover rounded-2xl p-5 flex flex-col justify-between gap-4">
          <div>
            <div class="flex justify-between items-center mb-2.5">
              <span class="mono bg-indigo-500/20 text-indigo-300 border border-indigo-500/30 px-3 py-0.5 rounded-full text-xs font-semibold">#${{r.keyword}}</span>
              <span class="text-xs font-medium text-zinc-400">${{r.hits}} DMs sent</span>
            </div>
            <div class="inline-block text-[11px] px-2.5 py-0.5 rounded-md mb-2.5 ${{r.media_id === 'ALL' ? 'bg-white/5 text-zinc-300' : 'bg-amber-500/15 text-amber-300 border border-amber-500/25'}}">
              ${{r.media_id === 'ALL' ? 'All Posts & Reels' : 'Locked: ' + r.media_label}}
            </div>
            <p class="text-sm text-zinc-200 whitespace-pre-wrap leading-relaxed">${{r.dm_message}}</p>
          </div>
          <div class="flex justify-between items-center pt-3 border-t border-white/10 text-xs">
            <button onclick="toggleRule('${{r.id}}')" class="${{r.active ? 'text-emerald-400' : 'text-zinc-500'}} font-semibold flex items-center gap-1.5">
              <span class="w-1.5 h-1.5 rounded-full ${{r.active ? 'bg-emerald-400' : 'bg-zinc-600'}}"></span>
              ${{r.active ? 'Active' : 'Paused'}}
            </button>
            <div class="space-x-3">
              <button onclick='editRule(${{JSON.stringify(r)}})' class="text-zinc-300 hover:text-white">Edit</button>
              <button onclick="deleteRule('${{r.id}}')" class="text-red-400 hover:text-red-300">Delete</button>
            </div>
          </div>
        </div>
      `).join("") : `<div class="lux-card rounded-2xl text-xs text-zinc-500 col-span-2 p-8 text-center">No automations configured yet — create your first Reel or Post trigger above.</div>`;

      document.getElementById("publicReplyToggle").checked = data.settings.enable_public_reply;
      document.getElementById("repliesTextarea").value = (data.settings.public_replies || []).join("\\n");
      document.getElementById("logsTable").innerHTML = data.logs.length ? data.logs.map(l => `
        <tr class="hover:bg-white/[0.02] transition">
          <td class="py-3 font-semibold text-white">@${{l.username}}</td>
          <td class="py-3 text-zinc-300 max-w-[160px] truncate">${{l.comment_text}}</td>
          <td class="py-3 mono text-indigo-300">#${{l.keyword}}</td>
          <td class="py-3">${{l.dm_status === 200 ? '<span class="px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400 font-medium">200 Sent</span>' : l.dm_status}}</td>
          <td class="py-3 text-zinc-500">${{l.created_at}}</td>
        </tr>
      `).join("") : `<tr><td colspan="5" class="py-8 text-center text-zinc-500">Waiting for first comment trigger...</td></tr>`;
    }}

    async function saveRule() {{
      const id = document.getElementById("editRuleId").value || null;
      const keyword = document.getElementById("kwInput").value;
      const dm_message = document.getElementById("dmInput").value;
      const sel = document.getElementById("mediaSelect");
      const media_id = sel.value || "ALL";
      const media_label = media_id === "ALL" ? "All Posts & Reels" : (igMediaMap[media_id]?.label || media_id);
      if (!keyword || !dm_message) return showToast("Enter keyword and DM message first");
      await api("/api/rules", "POST", {{ id, keyword, dm_message, media_id, media_label }});
      resetForm(); loadState(); showToast("Automation saved & live!");
    }}

    function editRule(r) {{
      document.getElementById("formTitle").innerText = "Edit Reel / Post Automation";
      document.getElementById("editRuleId").value = r.id;
      document.getElementById("kwInput").value = r.keyword;
      document.getElementById("dmInput").value = r.dm_message;
      document.getElementById("mediaSelect").value = r.media_id;
      document.getElementById("cancelBtn").classList.remove("hidden");
      window.scrollTo({{ top: 0, behavior: "smooth" }});
    }}

    function resetForm() {{
      document.getElementById("formTitle").innerText = "Create Reel / Post Automation";
      document.getElementById("editRuleId").value = "";
      document.getElementById("kwInput").value = "";
      document.getElementById("dmInput").value = "";
      document.getElementById("mediaSelect").value = "ALL";
      document.getElementById("cancelBtn").classList.add("hidden");
    }}

    async function toggleRule(id) {{ await api(`/api/rules/${{id}}/toggle`, "POST"); loadState(); showToast("Rule status updated"); }}
    async function deleteRule(id) {{ if (confirm("Delete this automation?")) {{ await api(`/api/rules/${{id}}`, "DELETE"); loadState(); showToast("Automation deleted"); }} }}
    async function saveSettings() {{
      await api("/api/settings", "POST", {{
        enable_public_reply: document.getElementById("publicReplyToggle").checked,
        public_replies: document.getElementById("repliesTextarea").value.split("\\n")
      }});
      showToast("Public reply settings saved!");
    }}
    init();
  </script>
</body>
</html>"""

SUPER_ADMIN_HTML = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <title>DropDM — Executive Control Center</title>
  {PREMIUM_HEAD}
</head>
<body class="bg-grid min-h-screen pb-16">
  <div class="aurora"><div class="orb orb-1"></div><div class="orb orb-2"></div><div class="orb orb-3"></div></div>

  <!-- Vault Gate -->
  <div id="gateBox" class="relative z-10 min-h-screen flex items-center justify-center p-4">
    <div class="lux-card rounded-[2rem] p-8 md:p-10 w-full max-w-sm stagger">
      <a href="/" class="inline-flex items-center gap-2 text-xs text-zinc-400 hover:text-white transition">
        <span class="w-6 h-6 rounded-lg bg-gradient-to-tr from-amber-400 to-pink-500 flex items-center justify-center text-black font-black text-[11px]">D</span>
        <span>DropDM Home</span>
      </a>
      <h1 class="text-2xl font-bold mt-5 hero-title">Owner Control Vault</h1>
      <p class="text-xs text-zinc-400 mt-1 mb-6">Authenticate to generate private invite keys & manage clients</p>
      <input id="adminPwd" type="password" placeholder="Master Admin Password" class="lux-input w-full rounded-xl px-4 py-3 text-sm mb-4" />
      <button onclick="unlockAdmin()" class="btn-prime w-full py-3.5 rounded-full text-sm">Unlock Control Center →</button>
      <p id="gateErr" class="text-red-400 text-xs mt-3 hidden">Invalid master password</p>
    </div>
  </div>

  <!-- Executive Panel -->
  <div id="panelBox" class="hidden relative z-10 max-w-6xl mx-auto px-4 md:px-6 pt-6 space-y-8">
    <header class="lux-card rounded-full px-6 h-14 flex items-center justify-between">
      <div class="flex items-center gap-3">
        <span class="w-2.5 h-2.5 rounded-full bg-amber-400 animate-pulse"></span>
        <span class="font-bold text-sm">DropDM Owner Control</span>
      </div>
      <div class="flex items-center gap-3">
        <button onclick="loadAdmin()" class="lux-card hover:bg-white/10 px-4 py-1.5 rounded-full text-xs">Refresh</button>
        <button onclick="lockAdmin()" class="text-xs text-zinc-400 hover:text-white px-2">Lock Vault</button>
      </div>
    </header>

    <!-- Top Admin Stats -->
    <div class="grid grid-cols-3 gap-4 stagger">
      <div class="lux-card rounded-2xl p-5">
        <div class="text-[11px] text-zinc-400 uppercase tracking-wider">Invite Keys</div>
        <div id="statKeys" class="text-2xl font-bold text-amber-300 mt-1">0</div>
      </div>
      <div class="lux-card rounded-2xl p-5">
        <div class="text-[11px] text-zinc-400 uppercase tracking-wider">Active Clients</div>
        <div id="statUsers" class="text-2xl font-bold text-white mt-1">0</div>
      </div>
      <div class="lux-card rounded-2xl p-5">
        <div class="text-[11px] text-zinc-400 uppercase tracking-wider">Platform DMs Fired</div>
        <div id="statDms" class="text-2xl font-bold grad-text mt-1">0</div>
      </div>
    </div>

    <!-- Generate Private Invite Key -->
    <section class="lux-card rounded-3xl p-6 md:p-8 space-y-5 stagger">
      <div>
        <h2 class="text-lg font-bold">Private Invite Keys</h2>
        <p class="text-xs text-zinc-400 mt-0.5">Generate single-use or multi-use VIP invite codes without touching code</p>
      </div>
      <div class="grid md:grid-cols-4 gap-3">
        <input id="newCode" type="text" placeholder="Custom Code (or auto)" class="lux-input mono rounded-xl px-4 py-3 text-sm uppercase" />
        <input id="newNote" type="text" placeholder="Client Note (e.g. Rahil Dubai)" class="lux-input rounded-xl px-4 py-3 text-sm" />
        <input id="newUses" type="number" value="1" min="1" placeholder="Max Uses" class="lux-input rounded-xl px-4 py-3 text-sm" />
        <button onclick="createInvite()" class="btn-prime rounded-xl text-sm py-3">+ Generate VIP Key</button>
      </div>

      <div class="overflow-x-auto pt-2">
        <table class="w-full text-left text-xs">
          <thead class="text-zinc-400 border-b border-white/10">
            <tr><th class="pb-3">Invite Key</th><th class="pb-3">Client / Note</th><th class="pb-3">Usage</th><th class="pb-3">Status</th><th class="pb-3">Controls</th></tr>
          </thead>
          <tbody id="invitesTable" class="divide-y divide-white/5"></tbody>
        </table>
      </div>
    </section>

    <!-- Registered Clients & Connected IG -->
    <section class="lux-card rounded-3xl p-6 md:p-8 space-y-4 stagger">
      <h2 class="text-lg font-bold">Registered Clients & Connected Instagram Accounts</h2>
      <div class="overflow-x-auto">
        <table class="w-full text-left text-xs">
          <thead class="text-zinc-400 border-b border-white/10">
            <tr><th class="pb-3">Client</th><th class="pb-3">Instagram Page</th><th class="pb-3">Rules</th><th class="pb-3">DMs Sent</th><th class="pb-3">Status</th><th class="pb-3">Controls</th></tr>
          </thead>
          <tbody id="usersTable" class="divide-y divide-white/5"></tbody>
        </table>
      </div>
    </section>

    <!-- Live Website Settings -->
    <section class="lux-card rounded-3xl p-6 md:p-8 space-y-5 stagger">
      <div class="flex items-center justify-between">
        <div>
          <h2 class="text-base font-bold">Live Website Controls</h2>
          <p class="text-xs text-zinc-400">Changes take effect instantly across the public landing page</p>
        </div>
        <label class="inline-flex items-center gap-2 text-xs text-zinc-300 cursor-pointer">
          <input id="allowSignupsChk" type="checkbox" class="w-4 h-4 accent-indigo-500" />
          <span>Allow Activations</span>
        </label>
      </div>
      <div>
        <label class="block text-xs text-zinc-400 mb-1.5">Hero Announcement Pill Text</label>
        <input id="heroBadgeInput" type="text" class="lux-input w-full rounded-xl px-4 py-3 text-sm" />
      </div>
      <button onclick="savePlatformConfig()" class="btn-prime px-6 py-3 rounded-full text-xs">Publish Live Changes</button>
    </section>
  </div>

  {PREMIUM_SCRIPTS}
  <script>
    let sPwd = localStorage.getItem("dropdm_super_admin") || "";

    async function adminApi(path, method = "GET", body = null) {{
      const opts = {{ method, headers: {{ "X-Super-Admin": sPwd, "Content-Type": "application/json" }} }};
      if (body) opts.body = JSON.stringify(body);
      const res = await fetch(path, opts);
      if (res.status === 401) {{ lockAdmin(); throw new Error("Unauthorized"); }}
      return res.json();
    }}

    async function unlockAdmin() {{
      sPwd = document.getElementById("adminPwd").value;
      try {{
        await loadAdmin();
        localStorage.setItem("dropdm_super_admin", sPwd);
        document.getElementById("gateBox").classList.add("hidden");
        document.getElementById("panelBox").classList.remove("hidden");
      }} catch {{
        document.getElementById("gateErr").classList.remove("hidden");
      }}
    }}

    function lockAdmin() {{
      localStorage.removeItem("dropdm_super_admin");
      sPwd = "";
      document.getElementById("panelBox").classList.add("hidden");
      document.getElementById("gateBox").classList.remove("hidden");
    }}

    async function loadAdmin() {{
      const data = await adminApi("/api/admin/overview");
      document.getElementById("statKeys").textContent = data.invites.length;
      document.getElementById("statUsers").textContent = data.users.length;
      document.getElementById("statDms").textContent = data.users.reduce((s, u) => s + (u.dms_sent || 0), 0);

      document.getElementById("invitesTable").innerHTML = data.invites.map(i => `
        <tr class="hover:bg-white/[0.02] transition">
          <td class="py-3.5 mono font-bold text-amber-300">${{i.code}}</td>
          <td class="py-3.5 text-zinc-300">${{i.note || '—'}}</td>
          <td class="py-3.5 text-zinc-300">${{i.used_count}} / ${{i.max_uses}}</td>
          <td class="py-3.5">${{i.active && i.used_count < i.max_uses ? '<span class="px-2.5 py-0.5 rounded-full bg-emerald-500/15 text-emerald-400">Available</span>' : '<span class="px-2.5 py-0.5 rounded-full bg-white/5 text-zinc-500">Used / Off</span>'}}</td>
          <td class="py-3.5 space-x-3">
            <button onclick="copyCode('${{i.code}}')" class="text-indigo-400 hover:underline font-medium">Copy</button>
            <button onclick="toggleInvite('${{i.id}}')" class="text-zinc-300 hover:underline">${{i.active ? 'Disable' : 'Enable'}}</button>
            <button onclick="deleteInvite('${{i.id}}')" class="text-red-400 hover:underline">Delete</button>
          </td>
        </tr>
      `).join("");

      document.getElementById("usersTable").innerHTML = data.users.length ? data.users.map(u => `
        <tr class="hover:bg-white/[0.02] transition">
          <td class="py-3.5"><div class="font-semibold text-white">${{u.name}}</div><div class="text-zinc-500">${{u.email}}</div></td>
          <td class="py-3.5 text-indigo-300">${{u.ig_username !== 'Not Connected' ? '@' + u.ig_username : '<span class="text-zinc-500">Not Connected</span>'}}</td>
          <td class="py-3.5">${{u.rules_count}}</td>
          <td class="py-3.5 font-semibold">${{u.dms_sent}}</td>
          <td class="py-3.5">${{u.blocked ? '<span class="text-red-400">Blocked</span>' : '<span class="text-emerald-400">Active</span>'}}</td>
          <td class="py-3.5 space-x-3">
            <button onclick="toggleUser('${{u.id}}')" class="text-amber-300 hover:underline">${{u.blocked ? 'Unblock' : 'Suspend'}}</button>
            <button onclick="deleteUser('${{u.id}}')" class="text-red-400 hover:underline">Delete</button>
          </td>
        </tr>
      `).join("") : `<tr><td colspan="6" class="py-8 text-center text-zinc-500">No clients activated yet</td></tr>`;

      document.getElementById("allowSignupsChk").checked = data.config.allow_signups;
      document.getElementById("heroBadgeInput").value = data.config.hero_badge;
    }}

    function copyCode(c) {{ navigator.clipboard.writeText(c); showToast("Copied key: " + c); }}

    async function createInvite() {{
      const code = document.getElementById("newCode").value;
      const note = document.getElementById("newNote").value;
      const max_uses = document.getElementById("newUses").value;
      const res = await adminApi("/api/admin/invites", "POST", {{ code, note, max_uses }});
      document.getElementById("newCode").value = "";
      document.getElementById("newNote").value = "";
      showToast("Generated key: " + res.code);
      loadAdmin();
    }}

    async function toggleInvite(id) {{ await adminApi(`/api/admin/invites/${{id}}/toggle`, "POST"); loadAdmin(); showToast("Invite updated"); }}
    async function deleteInvite(id) {{ if (confirm("Delete invite key?")) {{ await adminApi(`/api/admin/invites/${{id}}`, "DELETE"); loadAdmin(); showToast("Invite deleted"); }} }}
    async function toggleUser(id) {{ await adminApi(`/api/admin/users/${{id}}/toggle-block`, "POST"); loadAdmin(); showToast("User status updated"); }}
    async function deleteUser(id) {{ if (confirm("Delete user & all rules?")) {{ await adminApi(`/api/admin/users/${{id}}`, "DELETE"); loadAdmin(); showToast("User deleted"); }} }}

    async function savePlatformConfig() {{
      await adminApi("/api/admin/config", "POST", {{
        allow_signups: document.getElementById("allowSignupsChk").checked,
        hero_badge: document.getElementById("heroBadgeInput").value
      }});
      showToast("Live website settings published!");
    }}

    if (sPwd) {{
      document.getElementById("adminPwd").value = sPwd;
      unlockAdmin();
    }}
  </script>
</body>
</html>"""

LEGAL_HTML = f"""<!DOCTYPE html>
<html lang="en">
<head><title>DropDM — Legal</title>{PREMIUM_HEAD}</head>
<body class="bg-grid min-h-screen flex items-center justify-center p-6">
  <div class="aurora"><div class="orb orb-1"></div><div class="orb orb-2"></div></div>
  <div class="relative z-10 max-w-2xl lux-card rounded-3xl p-8 md:p-10 space-y-5">
    <a href="/" class="text-xs text-indigo-400 hover:text-indigo-300">← Back to DropDM</a>
    <h1 class="text-3xl font-bold hero-title">Privacy Policy & Terms of Service</h1>
    <p class="text-sm text-zinc-300 leading-relaxed">DropDM uses the official Meta Instagram Graph API solely to read comment events on connected Instagram Business/Creator accounts and send user-configured automated Direct Messages and public comment replies.</p>
    <p class="text-sm text-zinc-400 leading-relaxed">We never sell, rent, or share Instagram user data or access tokens with third parties. Users may disconnect their Instagram account or delete all stored rules and logs at any time from their studio dashboard.</p>
  </div>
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
