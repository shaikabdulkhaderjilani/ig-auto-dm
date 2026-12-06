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


# ---------------- ULTRA-FAST GPU-ACCELERATED LUXURY CSS ----------------

FAST_HEAD = """
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0" />
  <style>
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
    html { scroll-behavior: smooth; -webkit-text-size-adjust: 100%; }
    body {
      background-color: #050507;
      background-image:
        linear-gradient(to right, rgba(255,255,255,0.025) 1px, transparent 1px),
        linear-gradient(to bottom, rgba(255,255,255,0.025) 1px, transparent 1px),
        radial-gradient(circle at 18% 0%, rgba(99,102,241,0.24), transparent 44%),
        radial-gradient(circle at 85% 15%, rgba(236,72,153,0.18), transparent 44%);
      background-size: 54px 54px, 54px 54px, 100% 100%, 100% 100%;
      color: #f4f4f6;
      font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", Roboto, sans-serif;
      line-height: 1.5;
      overflow-x: hidden;
      -webkit-font-smoothing: antialiased;
    }
    a { color: inherit; text-decoration: none; }
    button, input, select, textarea { font: inherit; color: inherit; }
    button { cursor: pointer; border: none; background: none; }
    .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }

    /* Ambient Animated Glow Orbs (GPU translate3d only - zero Safari lag) */
    .glow-stage { position: fixed; inset: 0; pointer-events: none; z-index: 0; overflow: hidden; }
    .glow-orb {
      position: absolute; border-radius: 50%; will-change: transform;
      animation: orbFloat 12s ease-in-out infinite alternate;
    }
    .glow-1 {
      width: 380px; height: 380px; top: -110px; left: -90px;
      background: radial-gradient(circle, rgba(99,102,241,0.32) 0%, transparent 70%);
    }
    .glow-2 {
      width: 340px; height: 340px; top: 28%; right: -110px;
      background: radial-gradient(circle, rgba(236,72,153,0.26) 0%, transparent 70%);
      animation-delay: -6s;
    }
    @keyframes orbFloat {
      0% { transform: translate3d(0, 0, 0) scale(1); }
      100% { transform: translate3d(32px, 28px, 0) scale(1.14); }
    }

    /* Layout Helpers */
    .container { position: relative; z-index: 1; width: 100%; max-width: 1120px; margin: 0 auto; padding: 0 20px; }
    .container-sm { position: relative; z-index: 1; width: 100%; max-width: 960px; margin: 0 auto; padding: 0 20px; }

    /* Luxury Cards + Interactive Hover & Spotlight */
    .card {
      position: relative;
      background: linear-gradient(180deg, rgba(24,24,33,0.88) 0%, rgba(13,13,18,0.95) 100%);
      border: 1px solid rgba(255, 255, 255, 0.1);
      border-radius: 24px;
      box-shadow: 0 20px 45px -15px rgba(0, 0, 0, 0.8), inset 0 1px 0 rgba(255,255,255,0.08);
      transition: transform 0.35s cubic-bezier(0.16, 1, 0.3, 1), border-color 0.3s ease, box-shadow 0.35s ease;
    }
    .card-hover:hover {
      transform: translateY(-5px) scale(1.008);
      border-color: rgba(129, 140, 248, 0.35);
      box-shadow: 0 28px 55px -15px rgba(99,102,241,0.22), inset 0 1px 0 rgba(255,255,255,0.14);
    }

    /* Shimmer Primary Button */
    .btn-white {
      position: relative; overflow: hidden;
      display: inline-flex; align-items: center; justify-content: center; gap: 8px;
      background: linear-gradient(135deg, #ffffff 0%, #e4e4e7 100%);
      color: #09090b; font-weight: 600; font-size: 14px;
      padding: 13px 26px; border-radius: 999px;
      box-shadow: 0 8px 26px -6px rgba(255,255,255,0.3);
      transition: transform 0.25s cubic-bezier(0.16, 1, 0.3, 1), box-shadow 0.25s ease;
    }
    .btn-white:hover { transform: translateY(-2px) scale(1.02); box-shadow: 0 14px 32px -6px rgba(255,255,255,0.4); }
    .btn-white:active { transform: scale(0.97); }
    .btn-white::after {
      content: ""; position: absolute; top: 0; left: -130%; width: 55%; height: 100%;
      background: linear-gradient(90deg, transparent, rgba(255,255,255,0.85), transparent);
      transform: skewX(-20deg);
      animation: btnShimmer 4.5s infinite;
    }
    @keyframes btnShimmer {
      0%, 70% { left: -130%; }
      100% { left: 160%; }
    }

    .btn-glass {
      display: inline-flex; align-items: center; justify-content: center; gap: 8px;
      background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.13);
      color: #f4f4f6; font-weight: 500; font-size: 14px;
      padding: 13px 26px; border-radius: 999px;
      transition: background 0.25s ease, transform 0.25s ease, border-color 0.25s ease;
    }
    .btn-glass:hover { background: rgba(255,255,255,0.11); border-color: rgba(255,255,255,0.24); transform: translateY(-2px); }
    .btn-glass:active { transform: scale(0.97); }

    .btn-grad {
      display: inline-flex; align-items: center; justify-content: center;
      background: linear-gradient(135deg, #6366f1 0%, #ec4899 100%);
      color: #fff; font-weight: 600; font-size: 12px;
      padding: 9px 18px; border-radius: 999px;
      box-shadow: 0 6px 20px -4px rgba(99,102,241,0.45);
      transition: transform 0.2s ease, opacity 0.2s ease;
    }
    .btn-grad:hover { transform: translateY(-1px); opacity: 0.95; }

    /* Form Inputs */
    .inp {
      width: 100%; background: #09090e;
      border: 1px solid rgba(255,255,255,0.12);
      border-radius: 14px; padding: 12px 15px; font-size: 14px;
      transition: border-color 0.25s ease, box-shadow 0.25s ease;
    }
    .inp:focus { outline: none; border-color: #818cf8; box-shadow: 0 0 0 3px rgba(99,102,241,0.18); }

    /* Navbar + Mobile Hamburger */
    .nav-wrap { position: fixed; top: 12px; left: 0; right: 0; z-index: 100; padding: 0 14px; }
    .nav-bar {
      max-width: 1080px; margin: 0 auto; height: 56px; padding: 0 16px;
      background: rgba(14, 14, 20, 0.94); border: 1px solid rgba(255,255,255,0.12);
      border-radius: 999px; display: flex; align-items: center; justify-content: space-between;
      box-shadow: 0 14px 35px -10px rgba(0,0,0,0.8);
    }
    .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 15px; }
    .brand-icon {
      width: 28px; height: 28px; border-radius: 9px;
      background: linear-gradient(135deg, #6366f1, #ec4899, #f59e0b);
      display: flex; align-items: center; justify-content: center;
      color: #fff; font-weight: 800; font-size: 13px;
      box-shadow: 0 4px 14px rgba(99,102,241,0.45);
    }
    .nav-links { display: flex; align-items: center; gap: 28px; font-size: 13px; color: #a1a1aa; }
    .nav-links a { transition: color 0.2s ease; }
    .nav-links a:hover { color: #fff; }
    .nav-actions { display: flex; align-items: center; gap: 8px; }
    .nav-login-btn {
      font-size: 12.5px; font-weight: 600; color: #f4f4f6;
      background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.14);
      padding: 8px 15px; border-radius: 999px; transition: background 0.2s ease;
    }
    .nav-login-btn:hover { background: rgba(255,255,255,0.14); }
    .ham-btn {
      display: none; width: 38px; height: 38px; border-radius: 999px;
      background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.14);
      align-items: center; justify-content: center; flex-direction: column; gap: 4px;
    }
    .ham-btn span { width: 16px; height: 2px; background: #fff; border-radius: 2px; transition: transform 0.25s ease, opacity 0.25s ease; }
    .ham-btn.active span:nth-child(1) { transform: translateY(6px) rotate(45deg); }
    .ham-btn.active span:nth-child(2) { opacity: 0; }
    .ham-btn.active span:nth-child(3) { transform: translateY(-6px) rotate(-45deg); }

    @keyframes drawerDrop { from { opacity: 0; transform: translateY(-10px) scale(0.98); } to { opacity: 1; transform: translateY(0) scale(1); } }
    .mobile-drawer {
      display: none; max-width: 1080px; margin: 8px auto 0; padding: 14px;
      background: rgba(14, 14, 20, 0.98); border: 1px solid rgba(255,255,255,0.14);
      border-radius: 22px; flex-direction: column; gap: 6px;
      box-shadow: 0 24px 50px rgba(0,0,0,0.85);
    }
    .mobile-drawer.open { display: flex; animation: drawerDrop 0.28s cubic-bezier(0.16, 1, 0.3, 1) forwards; }
    .mobile-drawer a { padding: 11px 14px; border-radius: 12px; font-size: 14px; color: #e4e4e7; transition: background 0.2s; }
    .mobile-drawer a:hover { background: rgba(255,255,255,0.07); }

    @media (max-width: 768px) {
      .nav-links, .desktop-only { display: none !important; }
      .ham-btn { display: flex; }
    }

    /* Animated Gradient Text & Entrance Keyframes (Never Hidden / Never Stuck) */
    @keyframes gradFlow { 0% { background-position: 0% 50%; } 50% { background-position: 100% 50%; } 100% { background-position: 0% 50%; } }
    .grad-text {
      background: linear-gradient(135deg, #818cf8, #f472b6, #fbbf24, #818cf8);
      background-size: 240% 240%;
      animation: gradFlow 6s ease infinite;
      -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    }
    @keyframes riseIn {
      0% { opacity: 0.2; transform: translate3d(0, 18px, 0) scale(0.985); }
      100% { opacity: 1; transform: translate3d(0, 0, 0) scale(1); }
    }
    .anim-1 { animation: riseIn 0.55s cubic-bezier(0.16, 1, 0.3, 1) 0.02s both; }
    .anim-2 { animation: riseIn 0.6s cubic-bezier(0.16, 1, 0.3, 1) 0.1s both; }
    .anim-3 { animation: riseIn 0.65s cubic-bezier(0.16, 1, 0.3, 1) 0.18s both; }
    .anim-4 { animation: riseIn 0.7s cubic-bezier(0.16, 1, 0.3, 1) 0.26s both; }

    @keyframes phoneLevitate { 0%, 100% { transform: translate3d(0, 0, 0); } 50% { transform: translate3d(0, -9px, 0); } }
    .phone-float { animation: phoneLevitate 5.5s ease-in-out infinite; will-change: transform; }

    @keyframes msgPop { 0% { opacity: 0; transform: translateY(12px) scale(0.94); } 100% { opacity: 1; transform: translateY(0) scale(1); } }
    .msg-pop { animation: msgPop 0.38s cubic-bezier(0.16, 1, 0.3, 1) forwards; }

    @keyframes pulseDot { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.4; transform: scale(1.35); } }
    .dot-live { width: 8px; height: 8px; border-radius: 50%; background: #fbbf24; display: inline-block; animation: pulseDot 1.8s infinite; }

    /* Grids */
    .grid-2 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 20px; }
    .grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; }
    .grid-4 { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; }
    @media (max-width: 820px) {
      .grid-2, .grid-3 { grid-template-columns: 1fr; }
      .grid-4 { grid-template-columns: repeat(2, 1fr); }
    }

    /* Tables */
    .tbl-wrap { width: 100%; overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; text-align: left; font-size: 12.5px; }
    th { color: #a1a1aa; font-weight: 600; padding: 10px 8px; border-bottom: 1px solid rgba(255,255,255,0.1); }
    td { padding: 12px 8px; border-bottom: 1px solid rgba(255,255,255,0.06); }

    /* Toast */
    #toast {
      position: fixed; bottom: 20px; right: 20px; z-index: 9999;
      background: #181822; border: 1px solid rgba(129,140,248,0.45);
      padding: 12px 18px; border-radius: 16px; font-size: 13px; font-weight: 500;
      display: none; align-items: center; gap: 8px; box-shadow: 0 12px 30px rgba(0,0,0,0.85);
    }
    #toast.show { display: flex; animation: msgPop 0.3s ease forwards; }
  </style>
"""

FAST_SCRIPTS = """
  <div id="toast"><span style="width:8px;height:8px;border-radius:50%;background:#34d399;"></span><span id="toastMsg">Done</span></div>
  <script>
    function showToast(msg) {
      const t = document.getElementById("toast");
      document.getElementById("toastMsg").textContent = msg;
      t.classList.add("show");
      setTimeout(() => t.classList.remove("show"), 2500);
    }
    function toggleMobileMenu() {
      const d = document.getElementById("mobileDrawer");
      const b = document.getElementById("hamBtn");
      if (d) d.classList.toggle("open");
      if (b) b.classList.toggle("active");
    }
  </script>
"""


# ---------------- FRONTEND PAGES ----------------

LANDING_HTML = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <title>DropDM — Private Instagram Automation Studio</title>
  {FAST_HEAD}
</head>
<body>
  <div class="glow-stage"><div class="glow-orb glow-1"></div><div class="glow-orb glow-2"></div></div>

  <!-- Navbar: Mobile has Client Login BEFORE Hamburger (no Activate Key clutter) -->
  <div class="nav-wrap">
    <nav class="nav-bar">
      <a href="/" class="brand">
        <span class="brand-icon">D</span>
        <span>DropDM</span>
      </a>
      <div class="nav-links">
        <a href="#simulator">Live Engine</a>
        <a href="#capabilities">Capabilities</a>
        <a href="#workflow">Onboarding</a>
      </div>
      <div class="nav-actions">
        <a href="/login" class="nav-login-btn">Client Login</a>
        <a href="/signup" class="btn-white desktop-only" style="padding:8px 16px;font-size:12.5px;">Activate Key</a>
        <button id="hamBtn" class="ham-btn" onclick="toggleMobileMenu()" aria-label="Menu">
          <span></span><span></span><span></span>
        </button>
      </div>
    </nav>
    <div id="mobileDrawer" class="mobile-drawer">
      <a href="#simulator" onclick="toggleMobileMenu()">Live Engine Demo</a>
      <a href="#capabilities" onclick="toggleMobileMenu()">Capabilities</a>
      <a href="#workflow" onclick="toggleMobileMenu()">How It Works</a>
      <div style="height:1px;background:rgba(255,255,255,0.1);margin:4px 0;"></div>
      <a href="/signup" style="color:#fbbf24;font-weight:700;">Activate Invite Key →</a>
    </div>
  </div>

  <!-- Hero Section -->
  <section class="container-sm" style="padding-top:128px;padding-bottom:64px;text-align:center;">
    <div class="anim-1" style="display:inline-flex;align-items:center;gap:8px;padding:7px 15px;border-radius:999px;background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.11);font-size:11.5px;color:#d4d4d8;margin-bottom:24px;">
      <span class="dot-live"></span>
      <span>__HERO_BADGE__</span>
    </div>

    <h1 class="anim-2" style="font-size:clamp(2.4rem, 7vw, 4.7rem);font-weight:800;letter-spacing:-0.035em;line-height:1.05;color:#fff;">
      Every comment.<br />An instant <span class="grad-text">private DM.</span>
    </h1>

    <p class="anim-3" style="color:#a1a1aa;font-size:clamp(15px, 2.2vw, 19px);max-width:640px;margin:22px auto 0;line-height:1.6;">
      Precision automation built for high-growth creators & brands. Lock dedicated links to individual Reels, boost engagement with rotating public replies, and capture leads 24/7.
    </p>

    <div class="anim-4" style="margin-top:32px;display:flex;flex-wrap:wrap;justify-content:center;gap:12px;">
      <a href="/signup" class="btn-white">Enter Private Invite Key →</a>
      <a href="#simulator" class="btn-glass">Experience Live Demo</a>
    </div>

    <div class="anim-4 grid-3" style="max-width:640px;margin:48px auto 0;padding-top:28px;border-top:1px solid rgba(255,255,255,0.1);">
      <div>
        <div style="font-size:24px;font-weight:800;">&lt; 0.8s</div>
        <div style="font-size:11px;color:#71717a;text-transform:uppercase;letter-spacing:0.08em;">Webhook Speed</div>
      </div>
      <div>
        <div class="grad-text" style="font-size:24px;font-weight:800;">Unlimited</div>
        <div style="font-size:11px;color:#71717a;text-transform:uppercase;letter-spacing:0.08em;">Posts & Reels</div>
      </div>
      <div>
        <div style="font-size:24px;font-weight:800;">100%</div>
        <div style="font-size:11px;color:#71717a;text-transform:uppercase;letter-spacing:0.08em;">Official Meta API</div>
      </div>
    </div>
  </section>

  <!-- Live Simulator Section -->
  <section id="simulator" class="container-sm" style="padding-top:24px;padding-bottom:48px;">
    <div class="card grid-2" style="padding:28px;align-items:center;">
      <div>
        <div style="font-size:11px;font-weight:700;letter-spacing:0.16em;color:#818cf8;text-transform:uppercase;">Real-Time Simulation</div>
        <h2 style="font-size:clamp(1.6rem, 4vw, 2.2rem);font-weight:700;margin-top:8px;line-height:1.15;">Watch automation fire in milliseconds.</h2>
        <p style="font-size:13.5px;color:#a1a1aa;margin-top:12px;line-height:1.6;">
          Tap any keyword below to simulate a follower commenting on your Reel. Watch DropDM send the private DM and post a public comment reply instantly.
        </p>
        <div style="display:flex;flex-wrap:wrap;gap:10px;margin-top:20px;">
          <button onclick="runSim('LINK')" class="btn-white" style="padding:10px 18px;font-size:12.5px;">Comment "LINK"</button>
          <button onclick="runSim('PRICE')" class="btn-glass" style="padding:10px 18px;font-size:12.5px;">Comment "PRICE"</button>
          <button onclick="runSim('VIP')" class="btn-glass" style="padding:10px 18px;font-size:12.5px;">Comment "VIP"</button>
        </div>
      </div>

      <!-- Animated Floating Phone Preview -->
      <div class="phone-float" style="background:#09090d;border:2px solid rgba(255,255,255,0.16);border-radius:32px;padding:16px;max-width:330px;width:100%;margin:0 auto;box-shadow:0 24px 60px rgba(0,0,0,0.85);">
        <div style="width:72px;height:14px;background:#000;border-radius:99px;margin:0 auto 14px;"></div>
        <div style="background:#14141c;border:1px solid rgba(255,255,255,0.08);border-radius:18px;padding:12px;margin-bottom:12px;">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;">
            <strong style="font-size:12.5px;">@your_brand</strong>
            <span style="font-size:10px;padding:2px 8px;border-radius:99px;background:rgba(16,185,129,0.15);color:#34d399;">Live Reel</span>
          </div>
          <p style="font-size:12px;color:#d4d4d8;">Comment <strong style="color:#818cf8;">"LINK"</strong> below and I’ll DM you the private brochure instantly!</p>
        </div>
        <div id="simFeed" style="min-height:185px;display:flex;flex-direction:column;justify-content:flex-end;gap:8px;font-size:12px;">
          <div style="text-align:center;color:#71717a;font-size:11.5px;padding:36px 0;">Tap a keyword button to preview →</div>
        </div>
      </div>
    </div>
  </section>

  <!-- Capabilities Grid -->
  <section id="capabilities" class="container" style="padding-top:36px;padding-bottom:48px;">
    <div style="text-align:center;margin-bottom:32px;">
      <h2 style="font-size:clamp(1.8rem, 4.5vw, 2.8rem);font-weight:800;">Built like a flagship instrument.</h2>
      <p style="color:#a1a1aa;font-size:14px;margin-top:6px;">Zero clutter. Pure conversion speed across every single Reel and Post.</p>
    </div>
    <div class="grid-2">
      <div class="card card-hover" style="padding:26px;">
        <span class="mono" style="font-size:12px;color:#818cf8;font-weight:700;">01 / REEL-LOCKED TRIGGERS</span>
        <h3 style="font-size:18px;font-weight:700;margin-top:8px;">Per-Reel & Per-Post Precision</h3>
        <p style="font-size:13px;color:#a1a1aa;margin-top:8px;">Pick any specific Reel or Post directly from your live Instagram feed and attach isolated keywords & DM links without cross-triggering.</p>
      </div>
      <div class="card card-hover" style="padding:26px;">
        <span class="mono" style="font-size:12px;color:#f472b6;font-weight:700;">02 / SUB-SECOND WEBHOOKS</span>
        <h3 style="font-size:18px;font-weight:700;margin-top:8px;">Instant Inbox Delivery</h3>
        <p style="font-size:13px;color:#a1a1aa;margin-top:8px;">Async FastAPI engine dispatches your DM while the prospect is still watching your Reel.</p>
      </div>
      <div class="card card-hover" style="padding:26px;">
        <span class="mono" style="font-size:12px;color:#fbbf24;font-weight:700;">03 / DEDUPLICATION</span>
        <h3 style="font-size:18px;font-weight:700;margin-top:8px;">Zero Spam Loops</h3>
        <p style="font-size:13px;color:#a1a1aa;margin-top:8px;">Smart deduplication ensures each follower gets one clean DM per Reel even if they comment multiple times.</p>
      </div>
      <div class="card card-hover" style="padding:26px;">
        <span class="mono" style="font-size:12px;color:#34d399;font-weight:700;">04 / EXPLORE BOOST</span>
        <h3 style="font-size:18px;font-weight:700;margin-top:8px;">Rotating Public Comment Replies</h3>
        <p style="font-size:13px;color:#a1a1aa;margin-top:8px;">Automatically posts natural rotating replies under triggered comments—doubling engagement signals.</p>
      </div>
    </div>
  </section>

  <!-- Onboarding Workflow -->
  <section id="workflow" class="container-sm" style="padding-top:20px;padding-bottom:64px;">
    <div class="card" style="padding:32px;text-align:center;">
      <h2 style="font-size:clamp(1.7rem, 4vw, 2.4rem);font-weight:800;">Activated in 60 seconds.</h2>
      <p style="font-size:13px;color:#a1a1aa;margin-top:6px;">Official Meta OAuth — your Instagram password never touches our servers.</p>
      <div class="grid-3" style="text-align:left;margin-top:28px;">
        <div class="card-hover" style="background:#0a0a0f;border:1px solid rgba(255,255,255,0.08);border-radius:18px;padding:20px;transition:0.3s;">
          <div class="mono" style="font-size:11px;color:#818cf8;font-weight:700;">STEP 01</div>
          <h3 style="font-size:15px;font-weight:700;margin-top:6px;">Redeem Invite Key</h3>
          <p style="font-size:12.5px;color:#a1a1aa;margin-top:6px;">Unlock your private VIP workspace with your single-use activation code.</p>
        </div>
        <div class="card-hover" style="background:#0a0a0f;border:1px solid rgba(255,255,255,0.08);border-radius:18px;padding:20px;transition:0.3s;">
          <div class="mono" style="font-size:11px;color:#f472b6;font-weight:700;">STEP 02</div>
          <h3 style="font-size:15px;font-weight:700;margin-top:6px;">One-Click Meta Login</h3>
          <p style="font-size:12.5px;color:#a1a1aa;margin-top:6px;">Connect your Instagram Business or Creator account via official Meta OAuth.</p>
        </div>
        <div class="card-hover" style="background:#0a0a0f;border:1px solid rgba(255,255,255,0.08);border-radius:18px;padding:20px;transition:0.3s;">
          <div class="mono" style="font-size:11px;color:#34d399;font-weight:700;">STEP 03</div>
          <h3 style="font-size:15px;font-weight:700;margin-top:6px;">Automate Unlimited Reels</h3>
          <p style="font-size:12.5px;color:#a1a1aa;margin-top:6px;">Select Reels, set keywords, and let DropDM reply & DM 24/7.</p>
        </div>
      </div>
      <div style="margin-top:28px;">
        <a href="/login" class="btn-white">Enter Client Studio →</a>
      </div>
    </div>
  </section>

  <!-- Footer -->
  <footer style="position:relative;z-index:1;border-top:1px solid rgba(255,255,255,0.1);padding:28px 0;font-size:12px;color:#71717a;">
    <div class="container" style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:14px;">
      <span>© 2026 DropDM • Private Automation Infrastructure</span>
      <div style="display:flex;gap:20px;">
        <a href="/privacy">Privacy Policy</a>
        <a href="/terms">Terms of Service</a>
        <a href="/admin">Owner Panel</a>
      </div>
    </div>
  </footer>

  {FAST_SCRIPTS}
  <script>
    const simReplies = {{
      LINK: "Hey! Here is your private link & full brochure: https://yourbrand.com/drop 🔥",
      PRICE: "Just sent complete pricing & availability details straight to your inbox!",
      VIP: "VIP priority access unlocked! View the exclusive catalog here: https://yourbrand.com/vip"
    }};
    function runSim(kw) {{
      const feed = document.getElementById("simFeed");
      feed.innerHTML = `<div class="msg-pop" style="background:#181822;border:1px solid rgba(255,255,255,0.1);border-radius:14px;padding:8px 12px;align-self:flex-start;"><span style="color:#a1a1aa;">@prospect:</span> <b>${{kw}}</b></div>`;
      setTimeout(() => {{
        feed.innerHTML += `<div class="msg-pop" style="background:rgba(255,255,255,0.06);border-radius:12px;padding:6px 10px;align-self:flex-start;font-size:11px;color:#d4d4d8;">↳ <b>@your_brand:</b> Sent you a DM! Check message requests ✨</div>`;
      }}, 300);
      setTimeout(() => {{
        feed.innerHTML += `<div class="msg-pop" style="background:linear-gradient(135deg,#6366f1,#9333ea);color:#fff;border-radius:16px 16px 4px 16px;padding:10px 13px;align-self:flex-end;max-width:86%;box-shadow:0 10px 25px rgba(99,102,241,0.35);"><div style="font-size:10px;opacity:0.8;margin-bottom:2px;">Instagram Direct • Just now</div>${{simReplies[kw]}}</div>`;
      }}, 650);
    }}
  </script>
</body>
</html>"""

AUTH_HTML = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <title>DropDM — Vault Access</title>
  {FAST_HEAD}
</head>
<body style="min-height:100vh;display:flex;align-items:center;justify-content:center;padding:16px;">
  <div class="glow-stage"><div class="glow-orb glow-1"></div><div class="glow-orb glow-2"></div></div>
  <div class="card anim-1" style="position:relative;z-index:1;width:100%;max-width:420px;padding:30px;">
    <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:20px;">
      <a href="/" class="brand" style="font-size:13px;color:#a1a1aa;">
        <span class="brand-icon" style="width:24px;height:24px;font-size:11px;">D</span>
        <span>Back to DropDM</span>
      </a>
      <span class="mono" style="font-size:10px;padding:4px 10px;border-radius:99px;background:rgba(245,158,11,0.12);color:#fbbf24;border:1px solid rgba(245,158,11,0.25);">PRIVATE ACCESS</span>
    </div>

    <h1 id="authTitle" style="font-size:26px;font-weight:800;">Client Sign In</h1>
    <p id="authSub" style="font-size:12.5px;color:#a1a1aa;margin-top:4px;margin-bottom:22px;">Access your private Instagram automation studio.</p>

    <div style="display:flex;flex-direction:column;gap:14px;">
      <div id="inviteWrap" style="display:none;">
        <label style="display:block;font-size:11.5px;color:#fbbf24;margin-bottom:6px;font-weight:600;">Private Invite Key</label>
        <input id="inviteInput" type="text" placeholder="e.g. RAHILVIP" class="inp mono" style="text-transform:uppercase;letter-spacing:0.1em;border-color:rgba(245,158,11,0.35);" />
      </div>
      <div id="nameWrap" style="display:none;">
        <label style="display:block;font-size:11.5px;color:#a1a1aa;margin-bottom:6px;">Creator / Brand Name</label>
        <input id="nameInput" type="text" placeholder="Your Name or Brand" class="inp" />
      </div>
      <div>
        <label style="display:block;font-size:11.5px;color:#a1a1aa;margin-bottom:6px;">Email Address</label>
        <input id="emailInput" type="email" placeholder="you@brand.com" class="inp" />
      </div>
      <div>
        <label style="display:block;font-size:11.5px;color:#a1a1aa;margin-bottom:6px;">Password</label>
        <input id="pwdInput" type="password" placeholder="••••••••" class="inp" />
      </div>
      <button onclick="submitAuth()" id="submitBtn" class="btn-white" style="width:100%;margin-top:6px;">Sign In to Studio →</button>
    </div>

    <p id="errMsg" style="display:none;color:#f87171;font-size:12px;margin-top:14px;background:rgba(239,68,68,0.1);border:1px solid rgba(239,68,68,0.25);padding:10px 12px;border-radius:12px;"></p>

    <div style="margin-top:22px;padding-top:18px;border-top:1px solid rgba(255,255,255,0.1);text-align:center;font-size:12.5px;color:#a1a1aa;">
      <span id="switchText">Received a private invite key?</span>
      <button onclick="toggleMode()" id="switchBtn" style="color:#fff;font-weight:600;margin-left:6px;text-decoration:underline;">Activate VIP Account</button>
    </div>
  </div>

  {FAST_SCRIPTS}
  <script>
    let isSignup = window.location.pathname === "/signup";
    function renderMode() {{
      document.getElementById("authTitle").innerText = isSignup ? "Activate VIP Studio" : "Client Sign In";
      document.getElementById("authSub").innerText = isSignup
        ? "Redeem your single-use invite key to unlock unlimited Reels & Posts automation."
        : "Access your private Instagram automation studio.";
      document.getElementById("inviteWrap").style.display = isSignup ? "block" : "none";
      document.getElementById("nameWrap").style.display = isSignup ? "block" : "none";
      document.getElementById("submitBtn").innerText = isSignup ? "Activate & Enter Studio →" : "Sign In to Studio →";
      document.getElementById("switchText").innerText = isSignup ? "Already activated?" : "Received a private invite key?";
      document.getElementById("switchBtn").innerText = isSignup ? "Sign In" : "Activate VIP Account";
    }}
    function toggleMode() {{ isSignup = !isSignup; renderMode(); }}
    renderMode();

    async function submitAuth() {{
      const err = document.getElementById("errMsg");
      err.style.display = "none";
      const endpoint = isSignup ? "/api/auth/signup" : "/api/auth/login";
      const payload = {{
        invite_code: document.getElementById("inviteInput").value,
        name: document.getElementById("nameInput").value,
        email: document.getElementById("emailInput").value,
        password: document.getElementById("pwdInput").value
      }};
      const res = await fetch(endpoint, {{ method: "POST", headers: {{ "Content-Type": "application/json" }}, body: JSON.stringify(payload) }});
      const data = await res.json();
      if (!res.ok) {{ err.innerText = data.detail || "Authentication failed"; err.style.display = "block"; return; }}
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
  {FAST_HEAD}
</head>
<body style="padding-bottom:60px;">
  <div class="glow-stage"><div class="glow-orb glow-1"></div><div class="glow-orb glow-2"></div></div>
  <div class="nav-wrap" style="position:sticky;top:10px;">
    <nav class="nav-bar">
      <div style="display:flex;align-items:center;gap:10px;">
        <a href="/" class="brand"><span class="brand-icon">D</span><span>DropDM</span></a>
        <span id="igBadge" style="font-size:11px;padding:4px 10px;border-radius:99px;background:rgba(255,255,255,0.07);color:#d4d4d8;">Loading...</span>
        <span class="mono desktop-only" style="font-size:10px;padding:3px 9px;border-radius:99px;background:rgba(245,158,11,0.14);color:#fbbf24;border:1px solid rgba(245,158,11,0.3);">VIP UNLIMITED</span>
      </div>
      <div style="display:flex;align-items:center;gap:10px;">
        <button onclick="connectIG()" id="connectBtn" class="btn-grad">Connect IG</button>
        <button onclick="logout()" style="font-size:12px;color:#a1a1aa;padding:6px;">Logout</button>
      </div>
    </nav>
  </div>

  <main class="container" style="padding-top:28px;display:flex;flex-direction:column;gap:24px;">
    <div class="grid-4 anim-1">
      <div class="card card-hover" style="padding:18px;">
        <div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Active Rules</div>
        <div id="kpiRules" style="font-size:24px;font-weight:800;margin-top:4px;">0</div>
      </div>
      <div class="card card-hover" style="padding:18px;">
        <div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Total DMs Sent</div>
        <div id="kpiDms" class="grad-text" style="font-size:24px;font-weight:800;margin-top:4px;">0</div>
      </div>
      <div class="card card-hover" style="padding:18px;">
        <div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Posts & Reels</div>
        <div style="font-size:22px;font-weight:800;margin-top:4px;">Unlimited</div>
      </div>
      <div class="card card-hover" style="padding:18px;">
        <div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Status</div>
        <div style="font-size:13px;font-weight:700;color:#34d399;margin-top:8px;">● Online 24/7</div>
      </div>
    </div>

    <section class="card anim-2" style="padding:24px;display:flex;flex-direction:column;gap:16px;">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
        <div>
          <h2 id="formTitle" style="font-size:17px;font-weight:700;">Create Reel / Post Automation</h2>
          <p style="font-size:12px;color:#a1a1aa;">Bind a specific Reel or Post to a keyword and instant DM link</p>
        </div>
        <span class="mono" style="font-size:11px;color:#a5b4fc;background:rgba(99,102,241,0.12);padding:4px 10px;border-radius:99px;">Post-Locked</span>
      </div>
      <input type="hidden" id="editRuleId" />
      <div class="grid-2">
        <div>
          <label style="display:block;font-size:12px;color:#d4d4d8;margin-bottom:6px;">1. Target Post or Reel</label>
          <select id="mediaSelect" class="inp"><option value="ALL">All Posts & Reels (Global)</option></select>
        </div>
        <div>
          <label style="display:block;font-size:12px;color:#d4d4d8;margin-bottom:6px;">2. Trigger Keyword</label>
          <input id="kwInput" type="text" placeholder="e.g. link, price, drop" class="inp" />
        </div>
      </div>
      <div>
        <label style="display:block;font-size:12px;color:#d4d4d8;margin-bottom:6px;">3. Auto-DM Message & Link</label>
        <textarea id="dmInput" rows="3" placeholder="Hey! Here is your link: https://..." class="inp"></textarea>
      </div>
      <div style="display:flex;gap:10px;">
        <button onclick="saveRule()" class="btn-white" style="padding:11px 22px;font-size:13px;">Save Automation</button>
        <button id="cancelBtn" onclick="resetForm()" class="btn-glass" style="display:none;padding:11px 18px;font-size:13px;">Cancel</button>
      </div>
    </section>

    <section class="anim-3" style="display:flex;flex-direction:column;gap:14px;">
      <h2 style="font-size:17px;font-weight:700;">Your Automations</h2>
      <div id="rulesList" class="grid-2"></div>
    </section>

    <section class="card anim-4" style="padding:24px;display:flex;flex-direction:column;gap:14px;">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <div>
          <h2 style="font-size:16px;font-weight:700;">Public Comment Auto-Replies</h2>
          <p style="font-size:12px;color:#a1a1aa;">Rotating replies boost Reel reach</p>
        </div>
        <input id="publicReplyToggle" type="checkbox" style="width:20px;height:20px;accent-color:#6366f1;" />
      </div>
      <textarea id="repliesTextarea" rows="3" class="inp" style="font-size:13px;"></textarea>
      <div><button onclick="saveSettings()" class="btn-glass" style="padding:10px 20px;font-size:12.5px;">Save Reply Settings</button></div>
    </section>

    <section class="card anim-4" style="padding:24px;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;">
        <h2 style="font-size:16px;font-weight:700;">Recent Auto-DM Activity</h2>
        <button onclick="loadState()" style="font-size:12px;color:#818cf8;">Refresh</button>
      </div>
      <div class="tbl-wrap">
        <table>
          <thead><tr><th>Prospect</th><th>Comment</th><th>Rule</th><th>Status</th><th>Time</th></tr></thead>
          <tbody id="logsTable"></tbody>
        </table>
      </div>
    </section>
  </main>

  {FAST_SCRIPTS}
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
    async function connectIG() {{ const res = await api("/api/ig/connect-url"); window.location.href = res.url; }}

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
        <div class="card card-hover" style="padding:20px;display:flex;flex-direction:column;justify-content:space-between;gap:14px;">
          <div>
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
              <span class="mono" style="background:rgba(99,102,241,0.18);color:#a5b4fc;padding:3px 10px;border-radius:99px;font-size:12px;font-weight:700;">#${{r.keyword}}</span>
              <span style="font-size:12px;color:#a1a1aa;">${{r.hits}} DMs sent</span>
            </div>
            <div style="font-size:11px;color:#fbbf24;margin-bottom:8px;">${{r.media_id === 'ALL' ? 'All Posts & Reels' : 'Locked: ' + r.media_label}}</div>
            <p style="font-size:13.5px;color:#e4e4e7;white-space:pre-wrap;">${{r.dm_message}}</p>
          </div>
          <div style="display:flex;justify-content:space-between;padding-top:12px;border-top:1px solid rgba(255,255,255,0.08);font-size:12px;">
            <button onclick="toggleRule('${{r.id}}')" style="color:${{r.active ? '#34d399' : '#71717a'}};font-weight:700;">${{r.active ? '● Active' : '○ Paused'}}</button>
            <div style="display:flex;gap:12px;">
              <button onclick='editRule(${{JSON.stringify(r)}})' style="color:#d4d4d8;">Edit</button>
              <button onclick="deleteRule('${{r.id}}')" style="color:#f87171;">Delete</button>
            </div>
          </div>
        </div>
      `).join("") : `<div class="card" style="padding:24px;text-align:center;color:#71717a;font-size:13px;grid-column:1/-1;">No automations yet — create your first Reel or Post trigger above.</div>`;

      document.getElementById("publicReplyToggle").checked = data.settings.enable_public_reply;
      document.getElementById("repliesTextarea").value = (data.settings.public_replies || []).join("\\n");
      document.getElementById("logsTable").innerHTML = data.logs.length ? data.logs.map(l => `
        <tr>
          <td style="font-weight:600;">@${{l.username}}</td>
          <td style="color:#d4d4d8;">${{l.comment_text}}</td>
          <td class="mono" style="color:#a5b4fc;">#${{l.keyword}}</td>
          <td>${{l.dm_status === 200 ? '<span style="color:#34d399;">200 Sent</span>' : l.dm_status}}</td>
          <td style="color:#71717a;">${{l.created_at}}</td>
        </tr>
      `).join("") : `<tr><td colspan="5" style="text-align:center;padding:24px;color:#71717a;">No DMs logged yet</td></tr>`;
    }}

    async function saveRule() {{
      const id = document.getElementById("editRuleId").value || null;
      const keyword = document.getElementById("kwInput").value;
      const dm_message = document.getElementById("dmInput").value;
      const sel = document.getElementById("mediaSelect");
      const media_id = sel.value || "ALL";
      const media_label = media_id === "ALL" ? "All Posts & Reels" : (igMediaMap[media_id]?.label || media_id);
      if (!keyword || !dm_message) return showToast("Enter keyword and DM message");
      await api("/api/rules", "POST", {{ id, keyword, dm_message, media_id, media_label }});
      resetForm(); loadState(); showToast("Automation saved!");
    }}

    function editRule(r) {{
      document.getElementById("formTitle").innerText = "Edit Automation";
      document.getElementById("editRuleId").value = r.id;
      document.getElementById("kwInput").value = r.keyword;
      document.getElementById("dmInput").value = r.dm_message;
      document.getElementById("mediaSelect").value = r.media_id;
      document.getElementById("cancelBtn").style.display = "inline-flex";
      window.scrollTo({{ top: 0, behavior: "smooth" }});
    }}

    function resetForm() {{
      document.getElementById("formTitle").innerText = "Create Reel / Post Automation";
      document.getElementById("editRuleId").value = "";
      document.getElementById("kwInput").value = "";
      document.getElementById("dmInput").value = "";
      document.getElementById("mediaSelect").value = "ALL";
      document.getElementById("cancelBtn").style.display = "none";
    }}

    async function toggleRule(id) {{ await api(`/api/rules/${{id}}/toggle`, "POST"); loadState(); showToast("Updated"); }}
    async function deleteRule(id) {{ if (confirm("Delete rule?")) {{ await api(`/api/rules/${{id}}`, "DELETE"); loadState(); showToast("Deleted"); }} }}
    async function saveSettings() {{
      await api("/api/settings", "POST", {{
        enable_public_reply: document.getElementById("publicReplyToggle").checked,
        public_replies: document.getElementById("repliesTextarea").value.split("\\n")
      }});
      showToast("Settings saved!");
    }}
    init();
  </script>
</body>
</html>"""

SUPER_ADMIN_HTML = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <title>DropDM — Owner Control Panel</title>
  {FAST_HEAD}
</head>
<body style="padding-bottom:60px;">
  <div class="glow-stage"><div class="glow-orb glow-1"></div><div class="glow-orb glow-2"></div></div>
  <div id="gateBox" style="position:relative;z-index:1;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:16px;">
    <div class="card anim-1" style="width:100%;max-width:380px;padding:28px;">
      <a href="/" class="brand" style="font-size:13px;color:#a1a1aa;">
        <span class="brand-icon" style="width:24px;height:24px;font-size:11px;">D</span>
        <span>DropDM Home</span>
      </a>
      <h1 style="font-size:24px;font-weight:800;margin-top:16px;">Owner Control Vault</h1>
      <p style="font-size:12.5px;color:#a1a1aa;margin-top:4px;margin-bottom:20px;">Generate private invite keys & manage clients</p>
      <input id="adminPwd" type="password" placeholder="Master Admin Password" class="inp" style="margin-bottom:14px;" />
      <button onclick="unlockAdmin()" class="btn-white" style="width:100%;">Unlock Control Panel →</button>
      <p id="gateErr" style="display:none;color:#f87171;font-size:12px;margin-top:12px;">Invalid master password</p>
    </div>
  </div>

  <div id="panelBox" style="display:none;">
    <div class="nav-wrap" style="position:sticky;top:10px;">
      <nav class="nav-bar">
        <div class="brand"><span class="dot-live"></span><span>DropDM Owner Control</span></div>
        <div style="display:flex;gap:10px;">
          <button onclick="loadAdmin()" class="btn-glass" style="padding:7px 14px;font-size:12px;">Refresh</button>
          <button onclick="lockAdmin()" style="font-size:12px;color:#a1a1aa;padding:6px;">Lock</button>
        </div>
      </nav>
    </div>

    <div class="container" style="padding-top:28px;display:flex;flex-direction:column;gap:24px;">
      <div class="grid-3 anim-1">
        <div class="card card-hover" style="padding:18px;">
          <div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Invite Keys</div>
          <div id="statKeys" style="font-size:24px;font-weight:800;color:#fbbf24;margin-top:4px;">0</div>
        </div>
        <div class="card card-hover" style="padding:18px;">
          <div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Active Clients</div>
          <div id="statUsers" style="font-size:24px;font-weight:800;margin-top:4px;">0</div>
        </div>
        <div class="card card-hover" style="padding:18px;">
          <div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Total DMs Fired</div>
          <div id="statDms" class="grad-text" style="font-size:24px;font-weight:800;margin-top:4px;">0</div>
        </div>
      </div>

      <section class="card anim-2" style="padding:24px;display:flex;flex-direction:column;gap:16px;">
        <div>
          <h2 style="font-size:17px;font-weight:700;">Generate Private Invite Key</h2>
          <p style="font-size:12px;color:#a1a1aa;">Create single-use or multi-use VIP invite codes instantly</p>
        </div>
        <div class="grid-4">
          <input id="newCode" type="text" placeholder="Custom Code (or auto)" class="inp mono" style="text-transform:uppercase;" />
          <input id="newNote" type="text" placeholder="Client Name (e.g. Rahil)" class="inp" />
          <input id="newUses" type="number" value="1" min="1" placeholder="Max Uses" class="inp" />
          <button onclick="createInvite()" class="btn-white" style="border-radius:14px;">+ Generate Key</button>
        </div>
        <div class="tbl-wrap">
          <table>
            <thead><tr><th>Invite Key</th><th>Note</th><th>Usage</th><th>Status</th><th>Controls</th></tr></thead>
            <tbody id="invitesTable"></tbody>
          </table>
        </div>
      </section>

      <section class="card anim-3" style="padding:24px;display:flex;flex-direction:column;gap:14px;">
        <h2 style="font-size:17px;font-weight:700;">Registered Clients & Connected Instagram</h2>
        <div class="tbl-wrap">
          <table>
            <thead><tr><th>Client</th><th>Instagram</th><th>Rules</th><th>DMs</th><th>Status</th><th>Controls</th></tr></thead>
            <tbody id="usersTable"></tbody>
          </table>
        </div>
      </section>

      <section class="card anim-4" style="padding:24px;display:flex;flex-direction:column;gap:14px;">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <div>
            <h2 style="font-size:16px;font-weight:700;">Live Website Controls</h2>
            <p style="font-size:12px;color:#a1a1aa;">Changes apply immediately without redeploying</p>
          </div>
          <label style="display:flex;align-items:center;gap:8px;font-size:12.5px;">
            <input id="allowSignupsChk" type="checkbox" style="width:18px;height:18px;accent-color:#6366f1;" />
            <span>Allow Activations</span>
          </label>
        </div>
        <div>
          <label style="display:block;font-size:12px;color:#a1a1aa;margin-bottom:6px;">Hero Top Pill Text</label>
          <input id="heroBadgeInput" type="text" class="inp" />
        </div>
        <div><button onclick="savePlatformConfig()" class="btn-white" style="padding:11px 22px;font-size:13px;">Publish Changes</button></div>
      </section>
    </div>
  </div>

  {FAST_SCRIPTS}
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
        document.getElementById("gateBox").style.display = "none";
        document.getElementById("panelBox").style.display = "block";
      }} catch {{
        document.getElementById("gateErr").style.display = "block";
      }}
    }}

    function lockAdmin() {{
      localStorage.removeItem("dropdm_super_admin");
      sPwd = "";
      document.getElementById("panelBox").style.display = "none";
      document.getElementById("gateBox").style.display = "flex";
    }}

    async function loadAdmin() {{
      const data = await adminApi("/api/admin/overview");
      document.getElementById("statKeys").textContent = data.invites.length;
      document.getElementById("statUsers").textContent = data.users.length;
      document.getElementById("statDms").textContent = data.users.reduce((s, u) => s + (u.dms_sent || 0), 0);

      document.getElementById("invitesTable").innerHTML = data.invites.map(i => `
        <tr>
          <td class="mono" style="font-weight:700;color:#fbbf24;">${{i.code}}</td>
          <td style="color:#d4d4d8;">${{i.note || '—'}}</td>
          <td>${{i.used_count}} / ${{i.max_uses}}</td>
          <td>${{i.active && i.used_count < i.max_uses ? '<span style="color:#34d399;">Available</span>' : '<span style="color:#71717a;">Used / Off</span>'}}</td>
          <td style="display:flex;gap:12px;">
            <button onclick="copyCode('${{i.code}}')" style="color:#818cf8;font-weight:600;">Copy</button>
            <button onclick="toggleInvite('${{i.id}}')" style="color:#d4d4d8;">${{i.active ? 'Disable' : 'Enable'}}</button>
            <button onclick="deleteInvite('${{i.id}}')" style="color:#f87171;">Delete</button>
          </td>
        </tr>
      `).join("");

      document.getElementById("usersTable").innerHTML = data.users.length ? data.users.map(u => `
        <tr>
          <td><div style="font-weight:600;">${{u.name}}</div><div style="color:#71717a;font-size:11px;">${{u.email}}</div></td>
          <td style="color:#a5b4fc;">${{u.ig_username !== 'Not Connected' ? '@' + u.ig_username : 'Not Connected'}}</td>
          <td>${{u.rules_count}}</td>
          <td>${{u.dms_sent}}</td>
          <td>${{u.blocked ? '<span style="color:#f87171;">Blocked</span>' : '<span style="color:#34d399;">Active</span>'}}</td>
          <td style="display:flex;gap:12px;">
            <button onclick="toggleUser('${{u.id}}')" style="color:#fbbf24;">${{u.blocked ? 'Unblock' : 'Suspend'}}</button>
            <button onclick="deleteUser('${{u.id}}')" style="color:#f87171;">Delete</button>
          </td>
        </tr>
      `).join("") : `<tr><td colspan="6" style="text-align:center;padding:24px;color:#71717a;">No clients activated yet</td></tr>`;

      document.getElementById("allowSignupsChk").checked = data.config.allow_signups;
      document.getElementById("heroBadgeInput").value = data.config.hero_badge;
    }}

    function copyCode(c) {{ navigator.clipboard.writeText(c); showToast("Copied: " + c); }}

    async function createInvite() {{
      const code = document.getElementById("newCode").value;
      const note = document.getElementById("newNote").value;
      const max_uses = document.getElementById("newUses").value;
      const res = await adminApi("/api/admin/invites", "POST", {{ code, note, max_uses }});
      document.getElementById("newCode").value = "";
      document.getElementById("newNote").value = "";
      showToast("Generated: " + res.code);
      loadAdmin();
    }}

    async function toggleInvite(id) {{ await adminApi(`/api/admin/invites/${{id}}/toggle`, "POST"); loadAdmin(); showToast("Updated"); }}
    async function deleteInvite(id) {{ if (confirm("Delete key?")) {{ await adminApi(`/api/admin/invites/${{id}}`, "DELETE"); loadAdmin(); showToast("Deleted"); }} }}
    async function toggleUser(id) {{ await adminApi(`/api/admin/users/${{id}}/toggle-block`, "POST"); loadAdmin(); showToast("Updated"); }}
    async function deleteUser(id) {{ if (confirm("Delete user?")) {{ await adminApi(`/api/admin/users/${{id}}`, "DELETE"); loadAdmin(); showToast("Deleted"); }} }}

    async function savePlatformConfig() {{
      await adminApi("/api/admin/config", "POST", {{
        allow_signups: document.getElementById("allowSignupsChk").checked,
        hero_badge: document.getElementById("heroBadgeInput").value
      }});
      showToast("Published!");
    }}

    if (sPwd) {{ document.getElementById("adminPwd").value = sPwd; unlockAdmin(); }}
  </script>
</body>
</html>"""

LEGAL_HTML = f"""<!DOCTYPE html>
<html lang="en">
<head><title>DropDM — Legal</title>{FAST_HEAD}</head>
<body style="min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px;">
  <div class="glow-stage"><div class="glow-orb glow-1"></div><div class="glow-orb glow-2"></div></div>
  <div class="card anim-1" style="position:relative;z-index:1;max-width:640px;padding:32px;display:flex;flex-direction:column;gap:16px;">
    <a href="/" style="font-size:13px;color:#818cf8;">← Back to DropDM</a>
    <h1 style="font-size:26px;font-weight:800;">Privacy Policy & Terms of Service</h1>
    <p style="font-size:14px;color:#d4d4d8;">DropDM uses the official Meta Instagram Graph API solely to read comment events on connected Instagram Business/Creator accounts and send user-configured automated Direct Messages and public comment replies.</p>
    <p style="font-size:14px;color:#a1a1aa;">We never sell, rent, or share Instagram user data or access tokens with third parties. Users may disconnect their Instagram account or delete all stored rules and logs at any time from their studio dashboard.</p>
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
