import os
import re
import random
import hashlib
import secrets
from datetime import datetime, timezone
from urllib.parse import urlencode, quote_plus, unquote_plus
import httpx
from bson import ObjectId
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from pymongo import MongoClient, DESCENDING
import certifi

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

app = FastAPI()

# ---------------- ENV & SHARED DRAGON CJ MONGODB ----------------
VERIFY_TOKEN = os.getenv("VERIFY_TOKEN", "abdi_ig_verify_2026")
DEFAULT_PAGE_TOKEN = os.getenv("PAGE_ACCESS_TOKEN", "")
DEFAULT_IG_USER_ID = os.getenv("IG_USER_ID", "")
MONGO_URI = os.getenv("MONGO_URI", "")

# Primary Meta App (Dragon CJ)
META_APP_ID = os.getenv("META_APP_ID", "4382656598691411")
META_APP_SECRET = os.getenv("META_APP_SECRET", "")
META_CONFIG_ID = os.getenv("META_CONFIG_ID", "1502036728504522")

# Optional Dedicated Rahil Meta App (auto-used if RAHIL_META_APP_SECRET is set on Render)
RAHIL_META_APP_ID = os.getenv("RAHIL_META_APP_ID", "1176175505106261")
RAHIL_META_APP_SECRET = os.getenv("RAHIL_META_APP_SECRET", "")
RAHIL_META_CONFIG_ID = os.getenv("RAHIL_META_CONFIG_ID", "1527993929256739")

APP_BASE_URL = os.getenv("APP_BASE_URL", "https://ig-auto-dm-alwy.onrender.com").rstrip("/")
SUPER_ADMIN_PASSWORD = os.getenv("DASHBOARD_PASSWORD", "dragon2026")


def build_safe_mongo_uri(uri: str) -> str:
    uri = (uri or "").strip().strip('"').strip("'")
    if not uri or "://" not in uri or "@" not in uri:
        return uri
    scheme, rest = uri.split("://", 1)
    userinfo, host_part = rest.rsplit("@", 1)
    if ":" in userinfo:
        user, pwd = userinfo.split(":", 1)
        user_clean = quote_plus(unquote_plus(user))
        pwd_clean = quote_plus(unquote_plus(pwd))
        return f"{scheme}://{user_clean}:{pwd_clean}@{host_part}"
    return uri


SAFE_MONGO_URI = build_safe_mongo_uri(MONGO_URI)
client = (
    MongoClient(
        SAFE_MONGO_URI,
        tlsCAFile=certifi.where(),
        serverSelectionTimeoutMS=10000,
        connectTimeoutMS=10000,
    )
    if SAFE_MONGO_URI
    else None
)
db = client["ig_auto_dm"] if client is not None else None
users_col = db["users"] if db is not None else None
rules_col = db["rules"] if db is not None else None
settings_col = db["settings"] if db is not None else None
logs_col = db["logs"] if db is not None else None
sent_col = db["sent_history"] if db is not None else None
invites_col = db["invites"] if db is not None else None
platform_col = db["platform_config"] if db is not None else None


# ---------------- CORE HELPERS ----------------

def hash_pwd(pwd: str) -> str:
    return hashlib.sha256(f"dropdm_salt_{pwd}".encode()).hexdigest()


def parse_keywords(raw_kw: str) -> list[str]:
    return [k.strip().lower() for k in (raw_kw or "").split(",") if k.strip()]


def match_rule_keyword(rule: dict, comment_lower: str) -> str | None:
    kw_list = parse_keywords(rule.get("keyword", ""))
    for kw in kw_list:
        if kw == "*":
            return "*"
        if not re.search(r"\w", kw):
            if kw in comment_lower:
                return kw
        else:
            pattern = r"(?:^|\W)" + re.escape(kw) + r"(?:$|\W)"
            if re.search(pattern, comment_lower):
                return kw
    return None


def get_graph_base(auth_provider: str) -> str:
    return "https://graph.instagram.com/v21.0" if auth_provider == "instagram" else "https://graph.facebook.com/v21.0"


def extract_meta_error(resp_text: str) -> str:
    """Pulls clean human-readable Meta error text without breaking HTML."""
    if not resp_text:
        return ""
    try:
        import json
        j = json.loads(resp_text)
        err = j.get("error")
        if isinstance(err, dict):
            code = err.get("code", "")
            sub = err.get("error_subcode", "")
            msg = err.get("message", "")
            tag = f"(#{code}" + (f"/{sub})" if sub else ")") if code else ""
            return f"{tag} {msg}".strip()[:220]
    except Exception:
        pass
    return resp_text.replace("\n", " ").strip()[:220]


def get_app_creds_for_user(user: dict | None = None):
    if user and (user.get("ig_username") == "rahilxx_invests" or user.get("use_rahil_app")) and RAHIL_META_APP_SECRET:
        return RAHIL_META_APP_ID, RAHIL_META_APP_SECRET, RAHIL_META_CONFIG_ID, "rahil"
    return META_APP_ID, META_APP_SECRET, META_CONFIG_ID, "main"


def get_user_ig_creds(user: dict):
    ig_id = str(user.get("ig_user_id") or "").strip()
    fb_page_id = str(user.get("fb_page_id") or "").strip()
    token = (user.get("ig_access_token") or "").strip()
    ig_username = user.get("ig_username") or "Not Connected"
    provider = user.get("auth_provider") or ("instagram" if token.startswith("IG") else "facebook")
    return ig_id, fb_page_id, token, ig_username, provider


def init_defaults():
    if db is None:
        return
    try:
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
                    "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
                })
        if not platform_col.find_one({"_id": "main"}):
            platform_col.insert_one({
                "_id": "main",
                "allow_signups": True,
                "hero_badge": "Private Invite-Only Engine • Official Meta Graph API",
            })
        # Clean up any bad "0" ig_scoped_id from Meta test webhooks
        users_col.update_many({"ig_scoped_id": "0"}, {"$unset": {"ig_scoped_id": ""}})
    except Exception as e:
        print("DB init warning:", e)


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


# ---------------- HEALTH & DIAGNOSTICS ----------------

@app.get("/health")
async def health():
    return {"status": "running", "db_connected": db is not None}


@app.get("/api/debug/subscribe-rahil")
async def debug_subscribe_rahil():
    u = users_col.find_one({"ig_username": "rahilxx_invests"}) if users_col is not None else None
    if not u:
        return {"error": "rahilxx_invests not found"}
    ig_id, fb_page_id, tok, _, _ = get_user_ig_creds(u)
    out = {}
    async with httpx.AsyncClient(timeout=15.0) as http:
        for base in ["https://graph.facebook.com/v21.0", "https://graph.instagram.com/v21.0"]:
            r = await http.post(
                f"{base}/{ig_id}/subscribed_apps",
                params={"subscribed_fields": "comments,messages", "access_token": tok},
            )
            out[f"{base}/{ig_id}"] = {"status": r.status_code, "body": r.text}
        if fb_page_id:
            r_pg = await http.post(
                f"https://graph.facebook.com/v21.0/{fb_page_id}/subscribed_apps",
                params={"subscribed_fields": "feed,messages", "access_token": tok},
            )
            out[f"page/{fb_page_id}"] = {"status": r_pg.status_code, "body": r_pg.text}
    return out


@app.get("/api/debug/rahil-status")
async def debug_rahil_status():
    """Shows exact token identity (Page vs User), permissions, linked pages, and last 5 Meta errors."""
    if users_col is None:
        return {"error": "DB not connected"}
    u = users_col.find_one({"ig_username": "rahilxx_invests"})
    if not u:
        return {"error": "rahilxx_invests user not found"}
    ig_id, fb_page_id, tok, _, provider = get_user_ig_creds(u)
    out = {
        "ig_user_id": ig_id,
        "fb_page_id": fb_page_id,
        "auth_provider": provider,
        "token_prefix": (tok[:14] + "...") if tok else "",
    }
    async with httpx.AsyncClient(timeout=15.0) as http:
        r_me = await http.get(
            "https://graph.facebook.com/v21.0/me",
            params={"fields": "id,name,instagram_business_account{id,username}", "access_token": tok},
        )
        try:
            me_json = r_me.json()
        except Exception:
            me_json = r_me.text
        out["token_owner_me"] = {"status": r_me.status_code, "body": me_json}

        # Auto-save fb_page_id if token is a Page Token and has linked IG business account
        if isinstance(me_json, dict) and me_json.get("instagram_business_account") and me_json.get("id"):
            detected_page_id = str(me_json["id"])
            if detected_page_id != fb_page_id:
                users_col.update_one({"_id": u["_id"]}, {"$set": {"fb_page_id": detected_page_id}})
                out["auto_saved_fb_page_id"] = detected_page_id

        r_perm = await http.get(
            "https://graph.facebook.com/v21.0/me/permissions",
            params={"access_token": tok},
        )
        try:
            perm_json = r_perm.json()
        except Exception:
            perm_json = r_perm.text
        out["permissions"] = {"status": r_perm.status_code, "body": perm_json}

        r_ig = await http.get(
            f"https://graph.facebook.com/v21.0/{ig_id}",
            params={"fields": "id,username", "access_token": tok},
        )
        try:
            ig_json = r_ig.json()
        except Exception:
            ig_json = r_ig.text
        out["ig_account_check"] = {"status": r_ig.status_code, "body": ig_json}

    if logs_col is not None:
        last_logs = list(logs_col.find({"user_id": str(u["_id"])}).sort("_id", DESCENDING).limit(5))
        out["last_5_logs"] = [
            {
                "username": l.get("username"),
                "comment": l.get("comment_text"),
                "dm_status": l.get("dm_status"),
                "dm_error": l.get("dm_error"),
                "public_reply_status": l.get("public_reply_status"),
                "public_reply_error": l.get("public_reply_error"),
                "created_at": l.get("created_at"),
            }
            for l in last_logs
        ]
    return out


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
        "created_at": i.get("created_at", ""),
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
        "dms_sent": logs_col.count_documents({"user_id": str(u["_id"]), "dm_status": 200}),
    } for u in users_col.find().sort("_id", DESCENDING)]

    cfg = platform_col.find_one({"_id": "main"}) or {"allow_signups": True, "hero_badge": ""}
    return {
        "invites": invites,
        "users": users,
        "config": {
            "allow_signups": cfg.get("allow_signups", True),
            "hero_badge": cfg.get("hero_badge", ""),
        },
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
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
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
            "hero_badge": (body.get("hero_badge") or "").strip(),
        }},
        upsert=True,
    )
    return {"ok": True}


# ---------------- UNIFIED LOGIN (META OAUTH) ----------------

def build_unified_login_url(state_val: str, app_id: str = "", config_id: str = "") -> str:
    redirect_uri = f"{APP_BASE_URL}/auth/callback"
    params = {
        "client_id": app_id or META_APP_ID,
        "config_id": config_id or META_CONFIG_ID,
        "display": "popup",
        "override_default_response_type": "true",
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "state": state_val,
        "prompt": "login",
    }
    return f"https://www.facebook.com/dialog/oauth?{urlencode(params)}"


@app.post("/api/auth/start-ig-invite")
async def start_ig_invite(request: Request):
    cfg = platform_col.find_one({"_id": "main"}) if platform_col is not None else None
    if cfg and not cfg.get("allow_signups", True):
        raise HTTPException(status_code=403, detail="New activations are currently paused by admin.")

    body = await request.json()
    invite_code = (body.get("invite_code") or "").strip().upper()
    if not invite_code:
        raise HTTPException(status_code=400, detail="Please enter your private Invite Key.")

    inv = invites_col.find_one({"code": invite_code}) if invites_col is not None else None
    if not inv or not inv.get("active", True) or inv.get("used_count", 0) >= inv.get("max_uses", 1):
        raise HTTPException(status_code=403, detail="Invalid, expired, or already-used Invite Key.")

    return {"url": build_unified_login_url(f"INVITE:{invite_code}")}


@app.get("/api/auth/ig-login-url")
async def ig_direct_login_url():
    return {"url": build_unified_login_url("LOGIN")}


@app.get("/api/ig/connect-url")
async def ig_connect_url(request: Request):
    user = get_current_user(request)
    app_id, _, config_id, app_tag = get_app_creds_for_user(user)
    return {"url": build_unified_login_url(f"RECONNECT:{app_tag}:{str(user['_id'])}", app_id, config_id)}


@app.get("/auth/callback")
async def ig_oauth_callback(
    code: str = "",
    state: str = "",
    error: str = "",
    error_reason: str = "",
    error_description: str = "",
):
    is_reconnect = state.startswith("RECONNECT:")
    fail_dest = "/dashboard" if is_reconnect else "/login"

    app_id, app_secret = META_APP_ID, META_APP_SECRET
    if state.startswith("RECONNECT:rahil:") and RAHIL_META_APP_SECRET:
        app_id, app_secret = RAHIL_META_APP_ID, RAHIL_META_APP_SECRET

    if error or not code or not state or not app_secret:
        reason = error_description or error_reason or error or ("missing_app_secret" if not app_secret else "oauth_failed")
        return RedirectResponse(f"{fail_dest}?ig_error={quote_plus(str(reason)[:150])}")

    redirect_uri = f"{APP_BASE_URL}/auth/callback"
    short_token = ""
    err_detail = ""

    async with httpx.AsyncClient(timeout=20.0) as http:
        t_res = await http.get(
            "https://graph.facebook.com/v21.0/oauth/access_token",
            params={
                "client_id": app_id,
                "client_secret": app_secret,
                "redirect_uri": redirect_uri,
                "code": code,
            },
        )
        try:
            t_data = t_res.json()
        except Exception:
            t_data = {}
        short_token = t_data.get("access_token") or ""
        if not short_token and isinstance(t_data.get("error"), dict):
            err_detail = t_data["error"].get("message") or t_data["error"].get("type") or ""

        if not short_token:
            ig_t_res = await http.post(
                "https://api.instagram.com/oauth/access_token",
                data={
                    "client_id": app_id,
                    "client_secret": app_secret,
                    "grant_type": "authorization_code",
                    "redirect_uri": redirect_uri,
                    "code": code,
                },
            )
            try:
                ig_t_data = ig_t_res.json()
            except Exception:
                ig_t_data = {}
            short_token = ig_t_data.get("access_token") or ""
            if not short_token:
                if isinstance(ig_t_data.get("error_message"), str) and ig_t_data.get("error_message"):
                    err_detail = ig_t_data["error_message"]
                elif isinstance(ig_t_data.get("error"), dict):
                    err_detail = ig_t_data["error"].get("message") or err_detail

        if not short_token:
            msg = err_detail or "token_exchange_failed"
            return RedirectResponse(f"{fail_dest}?ig_error={quote_plus(str(msg)[:160])}")

        ll_res = await http.get(
            "https://graph.facebook.com/v21.0/oauth/access_token",
            params={
                "grant_type": "fb_exchange_token",
                "client_id": app_id,
                "client_secret": app_secret,
                "fb_exchange_token": short_token,
            },
        )
        long_token = ll_res.json().get("access_token", short_token)

        pages_res = await http.get(
            "https://graph.facebook.com/v21.0/me/accounts",
            params={
                "fields": "id,name,access_token,instagram_business_account{id,username}",
                "access_token": long_token,
            },
        )
        pages = pages_res.json().get("data", [])
        ig_id, ig_user, page_tok, fb_page_id = "", "", long_token, ""
        for p in pages:
            ig_obj = p.get("instagram_business_account")
            if ig_obj and ig_obj.get("id"):
                fb_page_id = str(p.get("id") or "")
                ig_id = str(ig_obj["id"])
                ig_user = ig_obj.get("username", "instagram_creator")
                page_tok = p.get("access_token", long_token)
                await http.post(
                    f"https://graph.facebook.com/v21.0/{ig_id}/subscribed_apps",
                    params={"subscribed_fields": "comments,messages", "access_token": page_tok},
                )
                break

        if not ig_id:
            biz_res = await http.get(
                "https://graph.facebook.com/v21.0/me/businesses",
                params={
                    "fields": "id,name,owned_instagram_accounts{id,username},client_instagram_accounts{id,username}",
                    "access_token": long_token,
                },
            )
            for b in biz_res.json().get("data", []):
                ig_list = (b.get("owned_instagram_accounts") or {}).get("data", []) or (
                    b.get("client_instagram_accounts") or {}
                ).get("data", [])
                if ig_list and ig_list[0].get("id"):
                    ig_id = str(ig_list[0]["id"])
                    ig_user = ig_list[0].get("username", "instagram_creator")
                    page_tok = long_token
                    await http.post(
                        f"https://graph.facebook.com/v21.0/{ig_id}/subscribed_apps",
                        params={"subscribed_fields": "comments,messages", "access_token": page_tok},
                    )
                    break

        if not ig_id:
            ig_me = await http.get(
                "https://graph.instagram.com/v21.0/me",
                params={"fields": "user_id,username,name", "access_token": long_token},
            )
            ig_me_data = ig_me.json()
            if ig_me_data.get("user_id") or ig_me_data.get("id"):
                ig_id = str(ig_me_data.get("user_id") or ig_me_data.get("id"))
                ig_user = ig_me_data.get("username", "instagram_creator")
                await http.post(
                    f"https://graph.instagram.com/v21.0/{ig_id}/subscribed_apps",
                    params={"subscribed_fields": "comments,messages", "access_token": long_token},
                )
                provider_detected = "instagram"
            else:
                provider_detected = "facebook"
        else:
            provider_detected = "facebook"

    if not ig_id:
        dest = "/dashboard" if is_reconnect else "/signup"
        return RedirectResponse(f"{dest}?ig_error=no_professional_ig_account_found")

    session_token = secrets.token_hex(24)

    if is_reconnect and users_col is not None:
        uid = state.split(":")[-1].strip()
        users_col.update_one(
            {"_id": ObjectId(uid)},
            {"$set": {
                "auth_provider": provider_detected,
                "fb_page_id": fb_page_id,
                "ig_user_id": ig_id,
                "ig_username": ig_user,
                "ig_access_token": page_tok,
            }},
        )
        return RedirectResponse("/dashboard?ig_connected=1")

    existing_user = users_col.find_one({"ig_user_id": ig_id}) if users_col is not None else None
    if existing_user:
        if existing_user.get("blocked"):
            return RedirectResponse("/login?ig_error=account_suspended")
        users_col.update_one(
            {"_id": existing_user["_id"]},
            {"$set": {
                "auth_provider": provider_detected,
                "fb_page_id": fb_page_id,
                "ig_username": ig_user,
                "ig_access_token": page_tok,
                "session_token": session_token,
            }},
        )
        return RedirectResponse(f"/dashboard?session_token={session_token}&ig_connected=1")

    if not state.startswith("INVITE:"):
        return RedirectResponse("/signup?ig_error=invite_key_required_first")

    invite_code = state.split(":", 1)[1].strip().upper()
    inv = invites_col.find_one({"code": invite_code}) if invites_col is not None else None
    if not inv or not inv.get("active", True) or inv.get("used_count", 0) >= inv.get("max_uses", 1):
        return RedirectResponse("/signup?ig_error=invalid_or_used_invite_key")

    invites_col.update_one({"_id": inv["_id"]}, {"$inc": {"used_count": 1}})
    users_col.insert_one({
        "name": ig_user,
        "email": f"{ig_user}@instagram.dropdm",
        "password_hash": "",
        "session_token": session_token,
        "tier": inv.get("tier", "VIP Unlimited"),
        "blocked": False,
        "auth_provider": provider_detected,
        "fb_page_id": fb_page_id,
        "ig_user_id": ig_id,
        "ig_username": ig_user,
        "ig_access_token": page_tok,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return RedirectResponse(f"/dashboard?session_token={session_token}&ig_connected=1")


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
    is_master = (invite_code == "DRAGONMASTER2026") and (
        users_col.count_documents({"ig_user_id": DEFAULT_IG_USER_ID}) == 0
    )
    doc = {
        "name": name,
        "email": email,
        "password_hash": hash_pwd(password),
        "session_token": token,
        "tier": tier,
        "blocked": False,
        "auth_provider": "facebook",
        "fb_page_id": "",
        "ig_user_id": DEFAULT_IG_USER_ID if is_master else "",
        "ig_username": "dragoncj_official" if is_master else "",
        "ig_access_token": DEFAULT_PAGE_TOKEN if is_master else "",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    res = users_col.insert_one(doc)
    uid = str(res.inserted_id)
    if is_master:
        rules_col.update_many({"user_id": {"$exists": False}}, {"$set": {"user_id": uid}})
        logs_col.update_many(
            {"$or": [{"user_id": {"$exists": False}}, {"user_id": "default"}]},
            {"$set": {"user_id": uid}},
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


# ---------------- SMART MULTI-ENDPOINT META MESSAGING ENGINE ----------------

async def post_ig_message(
    ig_id: str,
    fb_page_id: str,
    token: str,
    payload: dict,
    provider: str = "facebook",
):
    """Tries IG ID, FB Page ID, and /me/messages automatically so Page & IG tokens both work."""
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    candidates = []
    if provider == "instagram":
        candidates.append("https://graph.instagram.com/v21.0/me/messages")
        if ig_id:
            candidates.append(f"https://graph.instagram.com/v21.0/{ig_id}/messages")
    else:
        if ig_id:
            candidates.append(f"https://graph.facebook.com/v21.0/{ig_id}/messages")
        if fb_page_id:
            candidates.append(f"https://graph.facebook.com/v21.0/{fb_page_id}/messages")
        candidates.append("https://graph.facebook.com/v21.0/me/messages")

    last_status, last_text = 400, "No messaging endpoint attempted"
    async with httpx.AsyncClient(timeout=15.0) as http:
        for url in dict.fromkeys(candidates):
            res = await http.post(url, json=payload, headers=headers)
            if res.status_code == 200:
                print(f"[DM OK] {url} -> 200")
                return 200, res.text
            last_status, last_text = res.status_code, res.text
            print(f"[DM FAIL] {url} -> {res.status_code}: {res.text[:300]}")
    return last_status, last_text


async def check_user_follows_business(sender_id: str, token: str, provider: str = "facebook") -> bool:
    base = get_graph_base(provider)
    url = f"{base}/{sender_id}"
    params = {"fields": "is_user_follow_business", "access_token": token}
    try:
        async with httpx.AsyncClient(timeout=12.0) as http:
            res = await http.get(url, params=params)
            if res.status_code == 200:
                return bool(res.json().get("is_user_follow_business", False))
            print(f"[FOLLOW CHECK] {res.status_code}: {res.text[:200]}")
    except Exception as e:
        print("Follow check error:", e)
    return False


async def send_button_template(
    ig_id: str,
    fb_page_id: str,
    token: str,
    recipient: dict,
    text: str,
    buttons: list,
    provider: str = "facebook",
):
    payload = {
        "recipient": recipient,
        "message": {
            "attachment": {
                "type": "template",
                "payload": {
                    "template_type": "button",
                    "text": text[:640],
                    "buttons": buttons,
                },
            }
        },
    }
    return await post_ig_message(ig_id, fb_page_id, token, payload, provider)


async def send_initial_gate_card(
    ig_id: str,
    fb_page_id: str,
    token: str,
    comment_id: str,
    commenter_user: str,
    rule_id: str,
    provider: str = "facebook",
):
    text = f"Hi {commenter_user}! Thanks for the interest! 🙌\n\nClick below and I'll send the link right away 🔥"
    buttons = [{"type": "postback", "title": "Send me the link", "payload": f"CHECK_FOLLOW:{rule_id}"}]
    return await send_button_template(ig_id, fb_page_id, token, {"comment_id": comment_id}, text, buttons, provider)


async def send_not_following_card(
    ig_id: str,
    fb_page_id: str,
    token: str,
    recipient_id: str,
    ig_handle: str,
    rule_id: str,
    provider: str = "facebook",
):
    profile_url = (
        f"https://www.instagram.com/{ig_handle}/"
        if ig_handle and ig_handle != "Not Connected"
        else "https://www.instagram.com/"
    )
    text = (
        "Oh no! It seems you're not following me 😭 It would really mean a lot if you visit my profile "
        "and hit the follow button 🥺.\nOnce you have done that, click on the 'I'm following' button below "
        "and you will get the link ✨."
    )
    buttons = [
        {"type": "web_url", "url": profile_url, "title": "Visit Profile"},
        {"type": "postback", "title": "I'm following ✅", "payload": f"CHECK_FOLLOW:{rule_id}"},
    ]
    return await send_button_template(ig_id, fb_page_id, token, {"id": recipient_id}, text, buttons, provider)


async def send_final_link_dm(
    ig_id: str,
    fb_page_id: str,
    token: str,
    recipient: dict,
    dm_message: str,
    provider: str = "facebook",
):
    url_match = re.search(r"https?://[^\s]+", dm_message or "")
    if url_match:
        link_url = url_match.group(0)
        clean_text = dm_message.replace(link_url, "").strip() or "Here is the link"
        buttons = [{"type": "web_url", "url": link_url, "title": "Link"}]
        status, resp = await send_button_template(ig_id, fb_page_id, token, recipient, clean_text, buttons, provider)
        if status == 200:
            return status, resp
        # Fallback to plain text if button template is rejected by Meta
        print("[DM FALLBACK] Button template failed, retrying plain text DM...")
    text_payload = {"recipient": recipient, "message": {"text": (dm_message or "")[:1000]}}
    return await post_ig_message(ig_id, fb_page_id, token, text_payload, provider)


async def reply_to_comment(token: str, comment_id: str, reply_text: str, provider: str = "facebook"):
    base = get_graph_base(provider)
    url = f"{base}/{comment_id}/replies"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=15.0) as http:
        res = await http.post(url, json={"message": reply_text}, headers=headers)
        if res.status_code != 200:
            print(f"[PUBLIC REPLY FAIL] {url} -> {res.status_code}: {res.text[:250]}")
        else:
            print(f"[PUBLIC REPLY OK] {comment_id} -> 200")
        return res.status_code, res.text


# ---------------- MULTI-TENANT WEBHOOK ----------------

@app.get("/webhook")
async def verify_webhook(request: Request):
    params = request.query_params
    if params.get("hub.mode") == "subscribe" and params.get("hub.verify_token") == VERIFY_TOKEN:
        return int(params.get("hub.challenge"))
    raise HTTPException(status_code=403, detail="Verification failed")


@app.post("/webhook")
async def handle_webhook(request: Request):
    try:
        data = await request.json()
    except Exception:
        return {"status": "invalid_json"}

    try:
        if data.get("object") == "instagram":
            for entry in data.get("entry", []):
                target_ig_id = str(entry.get("id") or "").strip()
                print(f"[WEBHOOK IN] entry.id={target_ig_id} changes={len(entry.get('changes', []))} messaging={len(entry.get('messaging', []))}")

                owner = None
                if users_col is not None and target_ig_id and target_ig_id != "0":
                    owner = users_col.find_one({
                        "$or": [
                            {"ig_user_id": target_ig_id},
                            {"fb_page_id": target_ig_id},
                            {"ig_scoped_id": target_ig_id},
                        ]
                    })
                    if not owner:
                        rahil_owner = users_col.find_one({"ig_username": "rahilxx_invests"})
                        if rahil_owner:
                            owner = rahil_owner
                            users_col.update_one(
                                {"_id": rahil_owner["_id"]},
                                {"$set": {"ig_scoped_id": target_ig_id}},
                            )

                if owner and owner.get("blocked"):
                    continue

                if owner:
                    owner_id = str(owner["_id"])
                    real_ig_id, fb_page_id, access_token, ig_handle, provider = get_user_ig_creds(owner)
                    real_ig_id = real_ig_id or target_ig_id
                else:
                    owner_id = "default"
                    real_ig_id = target_ig_id or DEFAULT_IG_USER_ID
                    fb_page_id = ""
                    access_token = DEFAULT_PAGE_TOKEN
                    ig_handle = "our profile"
                    provider = "instagram" if access_token.startswith("IG") else "facebook"

                # A. Handle Button Template Postbacks ("CHECK_FOLLOW:<rule_id>")
                for msg_event in entry.get("messaging", []):
                    sender_id = str(msg_event.get("sender", {}).get("id") or "")
                    if not sender_id or sender_id == real_ig_id or sender_id == target_ig_id:
                        continue
                    message_obj = msg_event.get("message", {})
                    if message_obj.get("is_echo"):
                        continue

                    postback_payload = (msg_event.get("postback") or {}).get("payload", "")
                    qr_payload = (message_obj.get("quick_reply") or {}).get("payload", "")
                    payload = postback_payload or qr_payload

                    if payload.startswith("CHECK_FOLLOW:") and rules_col is not None:
                        rule_id_str = payload.split(":", 1)[1].strip()
                        try:
                            rule = rules_col.find_one({"_id": ObjectId(rule_id_str)})
                        except Exception:
                            rule = None

                        if rule:
                            is_following = await check_user_follows_business(sender_id, access_token, provider)
                            if is_following:
                                dm_status, dm_resp_text = await send_final_link_dm(
                                    real_ig_id, fb_page_id, access_token, {"id": sender_id}, rule["dm_message"], provider
                                )
                                if dm_status == 200:
                                    rules_col.update_one({"_id": rule["_id"]}, {"$inc": {"hits": 1}})
                                log_txt = "[Follow Verified - Link Sent]"
                            else:
                                dm_status, dm_resp_text = await send_not_following_card(
                                    real_ig_id, fb_page_id, access_token, sender_id, ig_handle, str(rule["_id"]), provider
                                )
                                log_txt = "[Not Following - Visit Profile Sent]"

                            if logs_col is not None:
                                logs_col.insert_one({
                                    "user_id": owner_id,
                                    "username": sender_id,
                                    "comment_text": log_txt,
                                    "keyword": rule.get("keyword", ""),
                                    "media_label": rule.get("media_label", "All Posts & Reels"),
                                    "dm_status": dm_status,
                                    "dm_error": "" if dm_status == 200 else extract_meta_error(dm_resp_text),
                                    "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                                })

                # B. Handle Incoming Reel/Post Comments
                for change in entry.get("changes", []):
                    if change.get("field") == "comments":
                        value = change.get("value", {})
                        raw_text = (value.get("text") or "").strip()
                        comment_lower = raw_text.lower()
                        comment_id = str(value.get("id") or "")
                        commenter = value.get("from", {})
                        commenter_id = str(commenter.get("id") or "")
                        commenter_user = commenter.get("username", commenter_id or "unknown")
                        media_id = str(value.get("media", {}).get("id", "unknown"))

                        if not comment_id or commenter_id == real_ig_id or commenter_id == target_ig_id:
                            continue

                        query = {"active": True}
                        if owner:
                            query["user_id"] = owner_id
                        active_rules = list(rules_col.find(query)) if rules_col is not None else []

                        matched_rule = None
                        matched_kw = None

                        for rule in active_rules:
                            if str(rule.get("media_id") or "ALL") == media_id:
                                hit = match_rule_keyword(rule, comment_lower)
                                if hit:
                                    matched_rule = rule
                                    matched_kw = hit
                                    break

                        if not matched_rule:
                            for rule in active_rules:
                                if str(rule.get("media_id") or "ALL") == "ALL":
                                    hit = match_rule_keyword(rule, comment_lower)
                                    if hit:
                                        matched_rule = rule
                                        matched_kw = hit
                                        break

                        if not matched_rule:
                            continue

                        dedup_key = f"comment_{comment_id}_{matched_rule['_id']}"
                        if sent_col is not None and sent_col.find_one({"key": dedup_key}):
                            continue

                        if matched_rule.get("require_follow"):
                            dm_status, dm_resp_text = await send_initial_gate_card(
                                real_ig_id, fb_page_id, access_token, comment_id, commenter_user, str(matched_rule["_id"]), provider
                            )
                        else:
                            dm_status, dm_resp_text = await send_final_link_dm(
                                real_ig_id, fb_page_id, access_token, {"comment_id": comment_id}, matched_rule["dm_message"], provider
                            )

                        pub_status, pub_err = 0, ""
                        raw_pub_reply = (matched_rule.get("public_reply") or "").strip()
                        if raw_pub_reply:
                            reply_lines = [line.strip() for line in raw_pub_reply.splitlines() if line.strip()]
                            if reply_lines:
                                pub_status, pub_raw = await reply_to_comment(
                                    access_token, comment_id, random.choice(reply_lines), provider
                                )
                                pub_err = "" if pub_status == 200 else extract_meta_error(pub_raw)

                        if sent_col is not None and dm_status == 200:
                            sent_col.insert_one({"key": dedup_key, "ts": datetime.now(timezone.utc).isoformat()})
                            if not matched_rule.get("require_follow"):
                                rules_col.update_one({"_id": matched_rule["_id"]}, {"$inc": {"hits": 1}})

                        if logs_col is not None:
                            logs_col.insert_one({
                                "user_id": owner_id,
                                "username": commenter_user,
                                "comment_text": raw_text,
                                "keyword": matched_kw or matched_rule["keyword"],
                                "media_label": matched_rule.get("media_label", "All Posts & Reels"),
                                "dm_status": dm_status,
                                "dm_error": "" if dm_status == 200 else extract_meta_error(dm_resp_text),
                                "public_reply_status": pub_status,
                                "public_reply_error": pub_err,
                                "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                            })
    except Exception as e:
        print("Webhook error:", e)
    return {"status": "ok"}


# ---------------- CLIENT DASHBOARD APIs ----------------

@app.get("/api/media")
async def get_ig_media(request: Request):
    user = get_current_user(request)
    ig_id, _, token, _, provider = get_user_ig_creds(user)
    if not ig_id or not token:
        return {"media": []}
    params = {
        "fields": "id,caption,media_type,media_product_type,thumbnail_url,media_url",
        "limit": 50,
        "access_token": token,
    }
    urls = (
        ["https://graph.instagram.com/v21.0/me/media", f"https://graph.facebook.com/v21.0/{ig_id}/media"]
        if provider == "instagram"
        else [f"https://graph.facebook.com/v21.0/{ig_id}/media", "https://graph.instagram.com/v21.0/me/media"]
    )
    items = []
    async with httpx.AsyncClient(timeout=15.0) as http:
        for url in urls:
            res = await http.get(url, params=params)
            if res.status_code == 200:
                items = res.json().get("data", [])
                break
    formatted = []
    for m in items:
        caption = (m.get("caption") or "No caption").strip().replace("\n", " ")
        short_cap = caption[:50] + ("..." if len(caption) > 50 else "")
        m_type = m.get("media_product_type") or m.get("media_type") or "POST"
        formatted.append({
            "id": str(m["id"]),
            "label": f"[{m_type}] {short_cap}",
            "caption": caption,
            "media_type": m_type,
            "thumb": m.get("thumbnail_url") or m.get("media_url") or "",
        })
    return {"media": formatted}


@app.get("/api/state")
async def get_state(request: Request):
    user = get_current_user(request)
    uid = str(user["_id"])
    ig_id, _, _, ig_username, provider = get_user_ig_creds(user)

    rules = [{
        "id": str(r["_id"]),
        "keyword": r["keyword"],
        "dm_message": r["dm_message"],
        "public_reply": r.get("public_reply", ""),
        "media_id": str(r.get("media_id") or "ALL"),
        "media_label": r.get("media_label") or "All Posts & Reels",
        "require_follow": bool(r.get("require_follow", False)),
        "active": r.get("active", True),
        "hits": r.get("hits", 0),
    } for r in rules_col.find({"user_id": uid}).sort("created_at", DESCENDING)]

    if ig_username == "dragoncj_official":
        log_filter = {"$or": [{"user_id": uid}, {"user_id": {"$exists": False}}, {"user_id": "default"}]}
    else:
        log_filter = {"user_id": uid}

    logs = [{
        "username": l.get("username", ""),
        "comment_text": l.get("comment_text", ""),
        "keyword": l.get("keyword", ""),
        "media_label": l.get("media_label", "All Posts & Reels"),
        "dm_status": l.get("dm_status", 0),
        "dm_error": extract_meta_error(l.get("dm_error", "")),
        "created_at": l.get("created_at", ""),
    } for l in logs_col.find(log_filter).sort("_id", DESCENDING).limit(25)]

    return {
        "user": {
            "name": user.get("name"),
            "email": user.get("email"),
            "ig_username": ig_username,
            "ig_connected": bool(ig_id),
            "auth_provider": provider,
            "tier": user.get("tier", "VIP Unlimited"),
        },
        "rules": rules,
        "logs": logs,
    }


@app.post("/api/rules")
async def save_rule(request: Request):
    user = get_current_user(request)
    uid = str(user["_id"])
    body = await request.json()
    rule_id = body.get("id")
    clean_kws = [k.strip() for k in (body.get("keyword") or "").split(",") if k.strip()]
    keyword = ", ".join(clean_kws)
    dm_message = (body.get("dm_message") or "").strip()[:1000]
    public_reply = (body.get("public_reply") or "").strip()[:500]
    media_id = str(body.get("media_id") or "ALL").strip()
    media_label = (body.get("media_label") or "All Posts & Reels").strip()
    require_follow = bool(body.get("require_follow", False))
    if not keyword or not dm_message:
        raise HTTPException(status_code=400, detail="Keyword(s) and message required")
    if rule_id:
        rules_col.update_one(
            {"_id": ObjectId(rule_id), "user_id": uid},
            {"$set": {
                "keyword": keyword,
                "dm_message": dm_message,
                "public_reply": public_reply,
                "media_id": media_id,
                "media_label": media_label,
                "require_follow": require_follow,
            }},
        )
    else:
        rules_col.insert_one({
            "user_id": uid,
            "keyword": keyword,
            "dm_message": dm_message,
            "public_reply": public_reply,
            "media_id": media_id,
            "media_label": media_label,
            "require_follow": require_follow,
            "active": True,
            "hits": 0,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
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


# ---------------- UI ASSETS ----------------

FAST_HEAD = """
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0, viewport-fit=cover" />
  <meta name="theme-color" content="#07070c" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
  <style>
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
    html { scroll-behavior: smooth; -webkit-text-size-adjust: 100%; background-color: #07070c; min-height: 100%; }
    body {
      min-height: 100vh; min-height: 100dvh; background-color: #07070c;
      background-image:
        linear-gradient(to right, rgba(255,255,255,0.028) 1px, transparent 1px),
        linear-gradient(to bottom, rgba(255,255,255,0.028) 1px, transparent 1px),
        radial-gradient(circle at 20% 0%, rgba(99,102,241,0.32), transparent 48%),
        radial-gradient(circle at 85% 20%, rgba(236,72,153,0.24), transparent 48%),
        radial-gradient(circle at 50% 100%, rgba(99,102,241,0.22), transparent 50%);
      background-size: 52px 52px, 52px 52px, 100% 100%, 100% 100%, 100% 100%;
      color: #f4f4f6; font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", Roboto, sans-serif;
      line-height: 1.5; overflow-x: hidden; padding-top: env(safe-area-inset-top); padding-bottom: env(safe-area-inset-bottom);
      -webkit-font-smoothing: antialiased;
    }
    a { color: inherit; text-decoration: none; }
    button, input, select, textarea { font: inherit; color: inherit; }
    button { cursor: pointer; border: none; background: none; }
    .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }

    .glow-stage { position: fixed; inset: -60px; pointer-events: none; z-index: 0; overflow: hidden; }
    .glow-orb { position: absolute; border-radius: 50%; will-change: transform; animation: orbFloat 10s ease-in-out infinite alternate; }
    .glow-1 { width: 440px; height: 440px; top: -80px; left: -90px; background: radial-gradient(circle, rgba(99,102,241,0.36) 0%, transparent 70%); }
    .glow-2 { width: 400px; height: 400px; top: 32%; right: -110px; background: radial-gradient(circle, rgba(236,72,153,0.3) 0%, transparent 70%); animation-delay: -4s; }
    .glow-3 { width: 380px; height: 380px; bottom: -60px; left: 22%; background: radial-gradient(circle, rgba(245,158,11,0.22) 0%, transparent 70%); animation-delay: -7s; }
    @keyframes orbFloat { 0% { transform: translate3d(0,0,0) scale(1); } 100% { transform: translate3d(38px,32px,0) scale(1.18); } }

    .container { position: relative; z-index: 1; width: 100%; max-width: 1120px; margin: 0 auto; padding: 0 20px; }
    .container-sm { position: relative; z-index: 1; width: 100%; max-width: 960px; margin: 0 auto; padding: 0 20px; }

    .card {
      position: relative; overflow: hidden;
      background: linear-gradient(180deg, rgba(26,26,38,0.92) 0%, rgba(13,13,19,0.98) 100%);
      border: 1px solid rgba(255, 255, 255, 0.11); border-radius: 26px;
      box-shadow: 0 22px 50px -15px rgba(0, 0, 0, 0.85), inset 0 1px 0 rgba(255,255,255,0.1);
      transition: transform 0.35s cubic-bezier(0.16, 1, 0.3, 1), border-color 0.35s ease, box-shadow 0.4s ease;
    }
    .card-hover:hover {
      border-color: rgba(129, 140, 248, 0.58);
      box-shadow: 0 34px 70px -15px rgba(99,102,241,0.34), 0 0 28px -8px rgba(236,72,153,0.24), inset 0 1px 0 rgba(255,255,255,0.22);
    }

    .btn-white {
      display: inline-flex; align-items: center; justify-content: center; gap: 8px;
      background: linear-gradient(135deg, #ffffff 0%, #e4e4e7 100%); color: #09090b; font-weight: 700; font-size: 14px;
      padding: 13px 26px; border-radius: 999px; box-shadow: 0 10px 28px -6px rgba(255,255,255,0.34);
      transition: transform 0.25s ease;
    }
    .btn-white:hover { transform: translateY(-2px); }

    .btn-ig {
      display: inline-flex; align-items: center; justify-content: center; gap: 10px;
      background: linear-gradient(135deg, #f59e0b 0%, #ec4899 50%, #8b5cf6 100%);
      color: #fff; font-weight: 700; font-size: 14px; padding: 13px 24px; border-radius: 999px;
      box-shadow: 0 12px 30px -6px rgba(236,72,153,0.48);
    }

    .btn-glass {
      display: inline-flex; align-items: center; justify-content: center; gap: 8px;
      background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.14);
      color: #f4f4f6; font-weight: 500; font-size: 14px; padding: 13px 26px; border-radius: 999px;
    }

    .btn-grad {
      display: inline-flex; align-items: center; justify-content: center;
      background: linear-gradient(135deg, #6366f1 0%, #ec4899 100%);
      color: #fff; font-weight: 600; font-size: 12px; padding: 9px 18px; border-radius: 999px;
    }

    .inp {
      width: 100%; background: #0a0a10; border: 1px solid rgba(255,255,255,0.13);
      border-radius: 14px; padding: 12px 15px; font-size: 14px;
    }
    .inp:focus { outline: none; border-color: #818cf8; box-shadow: 0 0 0 3px rgba(99,102,241,0.22); }

    .nav-wrap { position: fixed; top: calc(12px + env(safe-area-inset-top)); left: 0; right: 0; z-index: 100; padding: 0 14px; }
    .nav-bar {
      max-width: 1080px; margin: 0 auto; height: 56px; padding: 0 16px;
      background: rgba(15, 15, 22, 0.94); border: 1px solid rgba(255,255,255,0.14);
      border-radius: 999px; display: flex; align-items: center; justify-content: space-between;
      box-shadow: 0 14px 35px -10px rgba(0,0,0,0.85);
    }
    .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 15px; }
    .brand-icon {
      width: 28px; height: 28px; border-radius: 9px;
      background: linear-gradient(135deg, #6366f1, #ec4899, #f59e0b);
      display: flex; align-items: center; justify-content: center; color: #fff; font-weight: 800; font-size: 13px;
    }
    .nav-links { display: flex; align-items: center; gap: 22px; font-size: 13px; color: #a1a1aa; }
    .nav-actions { display: flex; align-items: center; gap: 8px; }
    .nav-login-btn {
      font-size: 12.5px; font-weight: 600; color: #f4f4f6;
      background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.15); padding: 8px 15px; border-radius: 999px;
    }
    .ham-btn {
      display: none; width: 38px; height: 38px; border-radius: 999px;
      background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.15);
      align-items: center; justify-content: center; flex-direction: column; gap: 4px;
    }
    .ham-btn span { width: 16px; height: 2px; background: #fff; border-radius: 2px; }
    .mobile-drawer {
      display: none; max-width: 1080px; margin: 8px auto 0; padding: 14px;
      background: rgba(15, 15, 22, 0.98); border: 1px solid rgba(255,255,255,0.15);
      border-radius: 22px; flex-direction: column; gap: 6px;
    }
    .mobile-drawer.open { display: flex; }
    .mobile-drawer a { padding: 11px 14px; border-radius: 12px; font-size: 14px; color: #e4e4e7; }

    @media (max-width: 860px) {
      .nav-links, .desktop-only { display: none !important; }
      .ham-btn { display: flex; }
    }

    .grad-text {
      background: linear-gradient(135deg, #818cf8, #f472b6, #fbbf24);
      -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    }
    .dot-live { width: 8px; height: 8px; border-radius: 50%; background: #fbbf24; display: inline-block; }

    .grid-2 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 20px; }
    .grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; }
    .grid-4 { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; }
    @media (max-width: 820px) {
      .grid-2, .grid-3 { grid-template-columns: 1fr; }
      .grid-4 { grid-template-columns: repeat(2, 1fr); }
    }

    .tbl-wrap { width: 100%; overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; text-align: left; font-size: 12.5px; }
    th { color: #a1a1aa; font-weight: 600; padding: 10px 8px; border-bottom: 1px solid rgba(255,255,255,0.1); }
    td { padding: 12px 8px; border-bottom: 1px solid rgba(255,255,255,0.06); vertical-align: top; }

    .err-detail {
      display: block; font-size: 11px; color: #fca5a5; margin-top: 4px;
      max-width: 280px; white-space: normal; word-break: break-word; line-height: 1.35;
    }

    #toast {
      position: fixed; bottom: 20px; right: 20px; z-index: 9999; background: #181822;
      border: 1px solid rgba(129,140,248,0.45); padding: 12px 18px; border-radius: 16px;
      font-size: 13px; font-weight: 500; display: none; align-items: center; gap: 8px;
    }
    #toast.show { display: flex; }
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
    function escHtml(str) {
      return String(str || "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    }
    function formatIST(raw) {
      if (!raw) return "";
      try {
        let iso = raw;
        if (raw.endsWith(" UTC")) iso = raw.replace(" UTC", "Z").replace(" ", "T");
        const d = new Date(iso);
        if (isNaN(d.getTime())) return raw;
        return d.toLocaleString("en-IN", {
          timeZone: "Asia/Kolkata",
          day: "2-digit",
          month: "short",
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
          hour12: true
        }) + " IST";
      } catch {
        return raw;
      }
    }
  </script>
"""


# ---------------- FRONTEND PAGES ----------------

LANDING_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <title>DropDM — Private Instagram Automation Studio</title>
  __FAST_HEAD__
</head>
<body>
  <div class="glow-stage"><div class="glow-orb glow-1"></div><div class="glow-orb glow-2"></div><div class="glow-orb glow-3"></div></div>

  <div class="nav-wrap">
    <nav class="nav-bar">
      <a href="/" class="brand"><span class="brand-icon">D</span><span>DropDM</span></a>
      <div class="nav-links">
        <a href="#capabilities">Capabilities</a>
        <a href="#workflow">How It Works</a>
      </div>
      <div class="nav-actions">
        <a href="/login" class="nav-login-btn">Client Login</a>
        <a href="/signup" class="btn-white desktop-only" style="padding:8px 16px;font-size:12.5px;">Activate Key</a>
        <button id="hamBtn" class="ham-btn" onclick="toggleMobileMenu()" aria-label="Menu"><span></span><span></span><span></span></button>
      </div>
    </nav>
    <div id="mobileDrawer" class="mobile-drawer">
      <a href="/login">Client Login</a>
      <a href="/signup" style="color:#fbbf24;font-weight:700;">Activate Invite Key →</a>
    </div>
  </div>

  <section class="container-sm" style="padding-top:132px;padding-bottom:64px;text-align:center;">
    <div style="display:inline-flex;align-items:center;gap:8px;padding:7px 15px;border-radius:999px;background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.12);font-size:11.5px;color:#d4d4d8;margin-bottom:24px;">
      <span class="dot-live"></span><span>__HERO_BADGE__</span>
    </div>
    <h1 style="font-size:clamp(2.4rem, 7vw, 4.6rem);font-weight:800;letter-spacing:-0.035em;line-height:1.05;color:#fff;">
      Every comment.<br />An instant <span class="grad-text">private DM.</span>
    </h1>
    <p style="color:#a1a1aa;font-size:clamp(15px, 2.2vw, 19px);max-width:640px;margin:22px auto 0;line-height:1.6;">
      Private Instagram comment-to-DM automation engineered for creators & brands. Lock unique links to unlimited Reels, verify followers with Follow Gates, and auto-reply 24/7.
    </p>
    <div style="margin-top:32px;display:flex;flex-wrap:wrap;justify-content:center;gap:12px;">
      <a href="/signup" class="btn-white">Enter Private Invite Key →</a>
      <a href="/login" class="btn-glass">Client Sign In</a>
    </div>
  </section>

  <section id="capabilities" class="container" style="padding-top:16px;padding-bottom:56px;">
    <div class="grid-2">
      <div class="card card-hover" style="padding:26px;">
        <span class="mono" style="font-size:12px;color:#818cf8;font-weight:700;">01 / MULTI-KEYWORD TRIGGERS</span>
        <h3 style="font-size:18px;font-weight:700;margin-top:8px;">Per-Reel & Multi-Keyword Precision</h3>
        <p style="font-size:13px;color:#a1a1aa;margin-top:8px;">Lock comma-separated keywords & emojis to any specific Reel or Post without cross-triggering.</p>
      </div>
      <div class="card card-hover" style="padding:26px;">
        <span class="mono" style="font-size:12px;color:#f472b6;font-weight:700;">02 / REAL FOLLOW GATE</span>
        <h3 style="font-size:18px;font-weight:700;margin-top:8px;">Follower-First Unlock Card</h3>
        <p style="font-size:13px;color:#a1a1aa;margin-top:8px;">Checks real-time follow status before sending the final link card—prompting non-followers to follow first.</p>
      </div>
    </div>
  </section>

  <footer id="workflow" style="position:relative;z-index:1;border-top:1px solid rgba(255,255,255,0.1);padding:28px 0;font-size:12px;color:#71717a;">
    <div class="container" style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:14px;">
      <span>© 2026 DropDM • Private Automation Infrastructure</span>
      <div style="display:flex;gap:20px;">
        <a href="/privacy">Privacy Policy</a><a href="/terms">Terms of Service</a><a href="/data-deletion">Data Deletion</a><a href="/admin">Owner Panel</a>
      </div>
    </div>
  </footer>
  __FAST_SCRIPTS__
</body>
</html>""".replace("__FAST_HEAD__", FAST_HEAD).replace("__FAST_SCRIPTS__", FAST_SCRIPTS)

AUTH_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <title>DropDM — Vault Access</title>
  __FAST_HEAD__
</head>
<body style="min-height:100vh;min-height:100dvh;display:flex;align-items:center;justify-content:center;padding:16px;">
  <div class="glow-stage"><div class="glow-orb glow-1"></div><div class="glow-orb glow-2"></div></div>
  <div class="card" style="position:relative;z-index:1;width:100%;max-width:420px;padding:30px;">
    <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:20px;">
      <a href="/" class="brand" style="font-size:13px;color:#a1a1aa;"><span class="brand-icon" style="width:24px;height:24px;font-size:11px;">D</span><span>Back to DropDM</span></a>
      <span class="mono" style="font-size:10px;padding:4px 10px;border-radius:99px;background:rgba(245,158,11,0.12);color:#fbbf24;border:1px solid rgba(245,158,11,0.25);">PRIVATE ACCESS</span>
    </div>
    <h1 id="authTitle" style="font-size:26px;font-weight:800;">Client Sign In</h1>
    <p id="authSub" style="font-size:12.5px;color:#a1a1aa;margin-top:4px;margin-bottom:22px;">Log in with Instagram or email & password.</p>
    <div id="igDirectBox" style="display:flex;flex-direction:column;gap:14px;">
      <div id="inviteWrap" style="display:none;">
        <label style="display:block;font-size:11.5px;color:#fbbf24;margin-bottom:6px;font-weight:600;">Step 1: Enter Private Invite Key</label>
        <input id="inviteInput" type="text" placeholder="e.g. RAHILVIP" class="inp mono" style="text-transform:uppercase;letter-spacing:0.12em;border-color:rgba(245,158,11,0.4);" />
      </div>
      <button onclick="handleDirectIG()" id="igPrimaryBtn" class="btn-ig" style="width:100%;"><span>Continue with Instagram →</span></button>
    </div>
    <div style="margin-top:18px;text-align:center;">
      <button onclick="toggleLegacy()" style="font-size:11.5px;color:#71717a;text-decoration:underline;">Use email & password instead</button>
    </div>
    <div id="legacyBox" style="display:flex;flex-direction:column;gap:12px;margin-top:14px;padding-top:14px;border-top:1px solid rgba(255,255,255,0.08);">
      <div id="nameWrap" style="display:none;"><input id="nameInput" type="text" placeholder="Creator / Brand Name" class="inp" /></div>
      <input id="emailInput" type="email" placeholder="Email Address" class="inp" />
      <input id="pwdInput" type="password" placeholder="Password" class="inp" />
      <button onclick="submitAuth()" id="submitBtn" class="btn-white" style="width:100%;">Sign In to Studio →</button>
    </div>
    <p id="errMsg" style="display:none;color:#f87171;font-size:12px;margin-top:14px;background:rgba(239,68,68,0.1);border:1px solid rgba(239,68,68,0.25);padding:10px 12px;border-radius:12px;"></p>
    <div style="margin-top:22px;padding-top:18px;border-top:1px solid rgba(255,255,255,0.1);text-align:center;font-size:12.5px;color:#a1a1aa;">
      <span id="switchText">Received a private invite key?</span>
      <button onclick="toggleMode()" id="switchBtn" style="color:#fff;font-weight:600;margin-left:6px;text-decoration:underline;">Activate VIP Account</button>
    </div>
  </div>
  __FAST_SCRIPTS__
  <script>
    let isSignup = window.location.pathname === "/signup";
    const params = new URLSearchParams(window.location.search);
    if (params.get("ig_error")) {
      const err = document.getElementById("errMsg");
      err.innerText = "Instagram Login Notice: " + params.get("ig_error").replaceAll("_", " ");
      err.style.display = "block";
    }
    function renderMode() {
      document.getElementById("authTitle").innerText = isSignup ? "Activate VIP Studio" : "Client Sign In";
      document.getElementById("authSub").innerText = isSignup
        ? "Enter your Invite Key and log in directly with Instagram to unlock your studio."
        : "Sign in directly with Instagram or your email & password.";
      document.getElementById("inviteWrap").style.display = isSignup ? "block" : "none";
      document.getElementById("nameWrap").style.display = isSignup ? "block" : "none";
      document.getElementById("igPrimaryBtn").innerHTML = isSignup ? "<span>Verify Key & Login with Instagram →</span>" : "<span>Sign in with Instagram →</span>";
      document.getElementById("submitBtn").innerText = isSignup ? "Activate with Email →" : "Sign In with Email →";
      document.getElementById("switchText").innerText = isSignup ? "Already activated?" : "Received a private invite key?";
      document.getElementById("switchBtn").innerText = isSignup ? "Sign In" : "Activate VIP Account";
    }
    function toggleMode() { isSignup = !isSignup; renderMode(); }
    function toggleLegacy() { const b = document.getElementById("legacyBox"); b.style.display = b.style.display === "none" ? "flex" : "none"; }
    renderMode();
    async function handleDirectIG() {
      const err = document.getElementById("errMsg");
      err.style.display = "none";
      if (isSignup) {
        const invite_code = document.getElementById("inviteInput").value;
        const res = await fetch("/api/auth/start-ig-invite", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ invite_code }) });
        const data = await res.json();
        if (!res.ok) { err.innerText = data.detail || "Invalid Invite Key"; err.style.display = "block"; return; }
        window.location.href = data.url;
      } else {
        const res = await fetch("/api/auth/ig-login-url");
        const data = await res.json();
        if (!res.ok) { err.innerText = data.detail || "Instagram Login unavailable"; err.style.display = "block"; return; }
        window.location.href = data.url;
      }
    }
    async function submitAuth() {
      const err = document.getElementById("errMsg");
      err.style.display = "none";
      const endpoint = isSignup ? "/api/auth/signup" : "/api/auth/login";
      const payload = {
        invite_code: document.getElementById("inviteInput").value,
        name: document.getElementById("nameInput").value,
        email: document.getElementById("emailInput").value,
        password: document.getElementById("pwdInput").value
      };
      const res = await fetch(endpoint, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      const data = await res.json();
      if (!res.ok) { err.innerText = data.detail || "Authentication failed"; err.style.display = "block"; return; }
      localStorage.setItem("DropDM_token", data.token);
      window.location.href = "/dashboard";
    }
  </script>
</body>
</html>""".replace("__FAST_HEAD__", FAST_HEAD).replace("__FAST_SCRIPTS__", FAST_SCRIPTS)

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <title>DropDM — VIP Automation Studio</title>
  __FAST_HEAD__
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
    <div id="oauthBanner" style="display:none;padding:12px 18px;border-radius:16px;font-size:13px;font-weight:600;"></div>

    <div class="grid-4">
      <div class="card card-hover" style="padding:18px;"><div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Active Rules</div><div id="kpiRules" style="font-size:24px;font-weight:800;margin-top:4px;">0</div></div>
      <div class="card card-hover" style="padding:18px;"><div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Total DMs Sent</div><div id="kpiDms" class="grad-text" style="font-size:24px;font-weight:800;margin-top:4px;">0</div></div>
      <div class="card card-hover" style="padding:18px;"><div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Posts & Reels</div><div style="font-size:22px;font-weight:800;margin-top:4px;">Unlimited</div></div>
      <div class="card card-hover" style="padding:18px;"><div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Status</div><div style="font-size:13px;font-weight:700;color:#34d399;margin-top:8px;">● Online 24/7</div></div>
    </div>

    <section class="card" style="padding:24px;display:flex;flex-direction:column;gap:16px;">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
        <div>
          <h2 id="formTitle" style="font-size:17px;font-weight:700;">Create Reel / Post Automation</h2>
          <p style="font-size:12px;color:#a1a1aa;">Set trigger keywords, DM link, per-post public comment reply & real-time Follow Gate</p>
        </div>
        <span class="mono" style="font-size:11px;color:#a5b4fc;background:rgba(99,102,241,0.12);padding:4px 10px;border-radius:99px;">Multi-Keyword</span>
      </div>
      <input type="hidden" id="editRuleId" />
      <div class="grid-2">
        <div>
          <label style="display:block;font-size:12px;color:#d4d4d8;margin-bottom:6px;">1. Target Post or Reel</label>
          <select id="mediaSelect" class="inp"><option value="ALL">All Posts & Reels (Global)</option></select>
        </div>
        <div>
          <label style="display:block;font-size:12px;color:#d4d4d8;margin-bottom:6px;">2. Trigger Keywords (comma-separated, or * for any)</label>
          <input id="kwInput" type="text" placeholder="e.g. link, price, 🙌" class="inp" />
        </div>
      </div>
      <div>
        <div style="display:flex;justify-content:space-between;margin-bottom:6px;">
          <label style="font-size:12px;color:#d4d4d8;">3. Auto-DM Message & Link</label>
          <span id="charCount" class="mono" style="font-size:11px;color:#71717a;">0 / 1000</span>
        </div>
        <textarea id="dmInput" rows="3" maxlength="1000" oninput="updateCharCount()" placeholder="Here is the link https://..." class="inp"></textarea>
      </div>
      <div>
        <label style="display:block;font-size:12px;color:#d4d4d8;margin-bottom:6px;">4. Public Comment Auto-Reply for this Post (Optional — 1 per line for random rotation)</label>
        <textarea id="pubReplyInput" rows="2" maxlength="500" placeholder="Sent you a DM! Check your message requests ✨&#10;Check your DM, link sent! 🔥" class="inp" style="font-size:13px;"></textarea>
      </div>
      <label style="display:flex;align-items:center;gap:10px;font-size:13px;color:#e4e4e7;background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.08);padding:11px 14px;border-radius:14px;cursor:pointer;">
        <input id="followGateChk" type="checkbox" style="width:18px;height:18px;accent-color:#ec4899;" />
        <div>
          <span style="font-weight:600;">Require Follow Gate (Real-Time Follow Check)</span>
          <span style="display:block;font-size:11.5px;color:#a1a1aa;">Sends "Send me the link" button → checks if they follow → if not, prompts Visit Profile & "I'm following ✅".</span>
        </div>
      </label>
      <div style="display:flex;gap:10px;">
        <button onclick="saveRule()" class="btn-white" style="padding:11px 22px;font-size:13px;">Save Automation</button>
        <button id="cancelBtn" onclick="resetForm()" class="btn-glass" style="display:none;padding:11px 18px;font-size:13px;">Cancel</button>
      </div>
    </section>

    <section style="display:flex;flex-direction:column;gap:14px;">
      <h2 style="font-size:17px;font-weight:700;">Your Automations</h2>
      <div id="rulesList" class="grid-2"></div>
    </section>

    <section class="card" style="padding:24px;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;">
        <h2 style="font-size:16px;font-weight:700;">Recent Auto-DM Activity</h2>
        <button onclick="loadState()" style="font-size:12px;color:#818cf8;">Refresh</button>
      </div>
      <div class="tbl-wrap">
        <table>
          <thead><tr><th>Prospect</th><th>Comment</th><th>Matched</th><th>Status & Details</th><th>Time (IST)</th></tr></thead>
          <tbody id="logsTable"></tbody>
        </table>
      </div>
    </section>
  </main>

  __FAST_SCRIPTS__
  <script>
    const urlParams = new URLSearchParams(window.location.search);
    if (urlParams.get("session_token")) { localStorage.setItem("DropDM_token", urlParams.get("session_token")); }
    const banner = document.getElementById("oauthBanner");
    if (urlParams.get("ig_connected") === "1") {
      banner.style.display = "block"; banner.style.background = "rgba(52,211,153,0.14)";
      banner.style.border = "1px solid rgba(52,211,153,0.35)"; banner.style.color = "#34d399";
      banner.textContent = "✓ Instagram account connected & webhook subscribed!";
    } else if (urlParams.get("ig_error")) {
      banner.style.display = "block"; banner.style.background = "rgba(239,68,68,0.14)";
      banner.style.border = "1px solid rgba(239,68,68,0.35)"; banner.style.color = "#f87171";
      banner.textContent = "Instagram Connection Error: " + urlParams.get("ig_error");
    }
    if (urlParams.toString()) { window.history.replaceState({}, "", "/dashboard"); }

    const token = localStorage.getItem("DropDM_token");
    if (!token) window.location.href = "/login";
    let igMediaMap = {};
    let rulesMap = {};

    function updateCharCount() {
      const len = document.getElementById("dmInput").value.length;
      document.getElementById("charCount").textContent = `${len} / 1000`;
    }

    async function api(path, method = "GET", body = null) {
      const opts = { method, headers: { "Authorization": "Bearer " + token, "Content-Type": "application/json" } };
      if (body) opts.body = JSON.stringify(body);
      const res = await fetch(path, opts);
      if (res.status === 401) { logout(); throw new Error("Unauthorized"); }
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        showToast(data.detail || "Server error: " + res.status);
        throw new Error(data.detail || "Request failed");
      }
      return data;
    }

    function logout() { localStorage.removeItem("DropDM_token"); window.location.href = "/login"; }
    async function connectIG() { const res = await api("/api/ig/connect-url"); window.location.href = res.url; }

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

      document.getElementById("kpiRules").textContent = data.rules.length;
      document.getElementById("kpiDms").textContent = data.rules.reduce((s, r) => s + (r.hits || 0), 0);

      rulesMap = {};
      data.rules.forEach(r => { rulesMap[r.id] = r; });

      document.getElementById("rulesList").innerHTML = data.rules.length ? data.rules.map(r => {
        const chips = (r.keyword || "").split(",").map(k => k.trim()).filter(Boolean).map(k =>
          `<span class="mono" style="background:rgba(99,102,241,0.18);color:#a5b4fc;padding:3px 9px;border-radius:99px;font-size:11.5px;font-weight:700;">#${escHtml(k)}</span>`
        ).join(" ");
        const gateBadge = r.require_follow
          ? `<span class="mono" style="background:rgba(236,72,153,0.16);color:#f472b6;padding:2px 8px;border-radius:99px;font-size:10.5px;font-weight:700;">Follow Gate</span>`
          : "";
        const pubReplyBlock = r.public_reply
          ? `<div style="margin-top:8px;font-size:11.5px;color:#a1a1aa;background:rgba(255,255,255,0.03);padding:6px 10px;border-radius:10px;border:1px solid rgba(255,255,255,0.06);">💬 Public Reply: ${escHtml(r.public_reply.split("\n")[0])}</div>`
          : "";
        return `
        <div class="card card-hover" style="padding:20px;display:flex;flex-direction:column;justify-content:space-between;gap:14px;">
          <div>
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;margin-bottom:8px;">
              <div style="display:flex;flex-wrap:wrap;gap:5px;">${chips} ${gateBadge}</div>
              <span style="font-size:12px;color:#a1a1aa;white-space:nowrap;">${r.hits} DMs sent</span>
            </div>
            <div style="font-size:11px;color:#fbbf24;margin-bottom:8px;">${r.media_id === 'ALL' ? 'All Posts & Reels' : 'Locked: ' + escHtml(r.media_label)}</div>
            <p style="font-size:13.5px;color:#e4e4e7;white-space:pre-wrap;">${escHtml(r.dm_message)}</p>
            ${pubReplyBlock}
          </div>
          <div style="display:flex;justify-content:space-between;padding-top:12px;border-top:1px solid rgba(255,255,255,0.08);font-size:12px;">
            <button onclick="toggleRule('${r.id}')" style="color:${r.active ? '#34d399' : '#71717a'};font-weight:700;">${r.active ? '● Active' : '○ Paused'}</button>
            <div style="display:flex;gap:12px;">
              <button onclick="editRuleById('${r.id}')" style="color:#d4d4d8;">Edit</button>
              <button onclick="deleteRule('${r.id}')" style="color:#f87171;">Delete</button>
            </div>
          </div>
        </div>`;
      }).join("") : `<div class="card" style="padding:24px;text-align:center;color:#71717a;font-size:13px;grid-column:1/-1;">No automations yet — create your first Reel or Post trigger above.</div>`;

      document.getElementById("logsTable").innerHTML = data.logs.length ? data.logs.map(l => {
        const statusCell = l.dm_status === 200
          ? `<span style="color:#34d399;font-weight:600;">200 Sent</span>`
          : `<span style="color:#f87171;font-weight:600;">${escHtml(l.dm_status)} Error</span>${l.dm_error ? `<span class="err-detail">${escHtml(l.dm_error)}</span>` : ''}`;
        return `
        <tr>
          <td style="font-weight:600;">@${escHtml(l.username)}</td>
          <td style="color:#d4d4d8;">${escHtml(l.comment_text)}</td>
          <td class="mono" style="color:#a5b4fc;">#${escHtml(l.keyword)}</td>
          <td>${statusCell}</td>
          <td style="color:#71717a;white-space:nowrap;">${escHtml(formatIST(l.created_at))}</td>
        </tr>`;
      }).join("") : `<tr><td colspan="5" style="text-align:center;padding:24px;color:#71717a;">No DMs logged yet</td></tr>`;
    }

    async function saveRule() {
      const id = document.getElementById("editRuleId").value || null;
      const keyword = document.getElementById("kwInput").value;
      const dm_message = document.getElementById("dmInput").value;
      const public_reply = document.getElementById("pubReplyInput").value;
      const require_follow = document.getElementById("followGateChk").checked;
      const sel = document.getElementById("mediaSelect");
      const media_id = sel.value || "ALL";
      const media_label = media_id === "ALL" ? "All Posts & Reels" : (igMediaMap[media_id]?.label || media_id);
      if (!keyword || !dm_message) return showToast("Enter keyword(s) and DM message");
      await api("/api/rules", "POST", { id, keyword, dm_message, public_reply, media_id, media_label, require_follow });
      resetForm(); loadState(); showToast("Automation saved!");
    }

    function editRuleById(id) {
      const r = rulesMap[id];
      if (!r) return;
      document.getElementById("formTitle").innerText = "Edit Automation";
      document.getElementById("editRuleId").value = r.id;
      document.getElementById("kwInput").value = r.keyword;
      document.getElementById("dmInput").value = r.dm_message;
      document.getElementById("pubReplyInput").value = r.public_reply || "";
      document.getElementById("followGateChk").checked = !!r.require_follow;
      updateCharCount();
      document.getElementById("mediaSelect").value = r.media_id;
      document.getElementById("cancelBtn").style.display = "inline-flex";
      window.scrollTo({ top: 0, behavior: "smooth" });
    }

    function resetForm() {
      document.getElementById("formTitle").innerText = "Create Reel / Post Automation";
      document.getElementById("editRuleId").value = "";
      document.getElementById("kwInput").value = "";
      document.getElementById("dmInput").value = "";
      document.getElementById("pubReplyInput").value = "";
      document.getElementById("followGateChk").checked = false;
      updateCharCount();
      document.getElementById("mediaSelect").value = "ALL";
      document.getElementById("cancelBtn").style.display = "none";
    }

    async function toggleRule(id) { await api(`/api/rules/${id}/toggle`, "POST"); loadState(); showToast("Updated"); }
    async function deleteRule(id) { if (confirm("Delete rule?")) { await api(`/api/rules/${id}`, "DELETE"); loadState(); showToast("Deleted"); } }
    init();
  </script>
</body>
</html>""".replace("__FAST_HEAD__", FAST_HEAD).replace("__FAST_SCRIPTS__", FAST_SCRIPTS)

SUPER_ADMIN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <title>DropDM — Owner Control Panel</title>
  __FAST_HEAD__
</head>
<body style="padding-bottom:60px;">
  <div class="glow-stage"><div class="glow-orb glow-1"></div><div class="glow-orb glow-2"></div></div>
  <div id="gateBox" style="position:relative;z-index:1;min-height:100vh;min-height:100dvh;display:flex;align-items:center;justify-content:center;padding:16px;">
    <div class="card" style="width:100%;max-width:380px;padding:28px;">
      <a href="/" class="brand" style="font-size:13px;color:#a1a1aa;"><span class="brand-icon" style="width:24px;height:24px;font-size:11px;">D</span><span>DropDM Home</span></a>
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
      <div class="grid-3">
        <div class="card card-hover" style="padding:18px;"><div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Invite Keys</div><div id="statKeys" style="font-size:24px;font-weight:800;color:#fbbf24;margin-top:4px;">0</div></div>
        <div class="card card-hover" style="padding:18px;"><div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Active Clients</div><div id="statUsers" style="font-size:24px;font-weight:800;margin-top:4px;">0</div></div>
        <div class="card card-hover" style="padding:18px;"><div style="font-size:11px;color:#a1a1aa;text-transform:uppercase;">Total DMs Fired</div><div id="statDms" class="grad-text" style="font-size:24px;font-weight:800;margin-top:4px;">0</div></div>
      </div>
      <section class="card" style="padding:24px;display:flex;flex-direction:column;gap:16px;">
        <div><h2 style="font-size:17px;font-weight:700;">Generate Private Invite Key</h2><p style="font-size:12px;color:#a1a1aa;">Create single-use or multi-use VIP invite codes instantly</p></div>
        <div class="grid-4">
          <input id="newCode" type="text" placeholder="Custom Code (or auto)" class="inp mono" style="text-transform:uppercase;" />
          <input id="newNote" type="text" placeholder="Client Name (e.g. Rahil)" class="inp" />
          <input id="newUses" type="number" value="1" min="1" placeholder="Max Uses" class="inp" />
          <button onclick="createInvite()" class="btn-white" style="border-radius:14px;">+ Generate Key</button>
        </div>
        <div class="tbl-wrap"><table><thead><tr><th>Invite Key</th><th>Note</th><th>Usage</th><th>Status</th><th>Controls</th></tr></thead><tbody id="invitesTable"></tbody></table></div>
      </section>
      <section class="card" style="padding:24px;display:flex;flex-direction:column;gap:14px;">
        <h2 style="font-size:17px;font-weight:700;">Registered Clients & Connected Instagram</h2>
        <div class="tbl-wrap"><table><thead><tr><th>Client</th><th>Instagram</th><th>Rules</th><th>DMs</th><th>Status</th><th>Controls</th></tr></thead><tbody id="usersTable"></tbody></table></div>
      </section>
      <section class="card" style="padding:24px;display:flex;flex-direction:column;gap:14px;">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <div><h2 style="font-size:16px;font-weight:700;">Live Website Controls</h2><p style="font-size:12px;color:#a1a1aa;">Changes apply immediately without redeploying</p></div>
          <label style="display:flex;align-items:center;gap:8px;font-size:12.5px;"><input id="allowSignupsChk" type="checkbox" style="width:18px;height:18px;accent-color:#6366f1;" /><span>Allow Activations</span></label>
        </div>
        <div><label style="display:block;font-size:12px;color:#a1a1aa;margin-bottom:6px;">Hero Top Pill Text</label><input id="heroBadgeInput" type="text" class="inp" /></div>
        <div><button onclick="savePlatformConfig()" class="btn-white" style="padding:11px 22px;font-size:13px;">Publish Changes</button></div>
      </section>
    </div>
  </div>
  __FAST_SCRIPTS__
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
      try { await loadAdmin(); localStorage.setItem("dropdm_super_admin", sPwd); document.getElementById("gateBox").style.display = "none"; document.getElementById("panelBox").style.display = "block"; }
      catch { document.getElementById("gateErr").style.display = "block"; }
    }
    function lockAdmin() { localStorage.removeItem("dropdm_super_admin"); sPwd = ""; document.getElementById("panelBox").style.display = "none"; document.getElementById("gateBox").style.display = "flex"; }
    async function loadAdmin() {
      const data = await adminApi("/api/admin/overview");
      document.getElementById("statKeys").textContent = data.invites.length;
      document.getElementById("statUsers").textContent = data.users.length;
      document.getElementById("statDms").textContent = data.users.reduce((s, u) => s + (u.dms_sent || 0), 0);
      document.getElementById("invitesTable").innerHTML = data.invites.map(i => `<tr><td class="mono" style="font-weight:700;color:#fbbf24;">${escHtml(i.code)}</td><td style="color:#d4d4d8;">${escHtml(i.note || '—')}</td><td>${i.used_count} / ${i.max_uses}</td><td>${i.active && i.used_count < i.max_uses ? '<span style="color:#34d399;">Available</span>' : '<span style="color:#71717a;">Used / Off</span>'}</td><td style="display:flex;gap:12px;"><button onclick="copyCode('${escHtml(i.code)}')" style="color:#818cf8;font-weight:600;">Copy</button><button onclick="toggleInvite('${i.id}')" style="color:#d4d4d8;">${i.active ? 'Disable' : 'Enable'}</button><button onclick="deleteInvite('${i.id}')" style="color:#f87171;">Delete</button></td></tr>`).join("");
      document.getElementById("usersTable").innerHTML = data.users.length ? data.users.map(u => `<tr><td><div style="font-weight:600;">${escHtml(u.name)}</div><div style="color:#71717a;font-size:11px;">${escHtml(u.email)}</div></td><td style="color:#a5b4fc;">${u.ig_username !== 'Not Connected' ? '@' + escHtml(u.ig_username) : 'Not Connected'}</td><td>${u.rules_count}</td><td>${u.dms_sent}</td><td>${u.blocked ? '<span style="color:#f87171;">Blocked</span>' : '<span style="color:#34d399;">Active</span>'}</td><td style="display:flex;gap:12px;"><button onclick="toggleUser('${u.id}')" style="color:#fbbf24;">${u.blocked ? 'Unblock' : 'Suspend'}</button><button onclick="deleteUser('${u.id}')" style="color:#f87171;">Delete</button></td></tr>`).join("") : `<tr><td colspan="6" style="text-align:center;padding:24px;color:#71717a;">No clients activated yet</td></tr>`;
      document.getElementById("allowSignupsChk").checked = data.config.allow_signups;
      document.getElementById("heroBadgeInput").value = data.config.hero_badge;
    }
    function copyCode(c) { navigator.clipboard.writeText(c); showToast("Copied: " + c); }
    async function createInvite() {
      const code = document.getElementById("newCode").value; const note = document.getElementById("newNote").value; const max_uses = document.getElementById("newUses").value;
      const res = await adminApi("/api/admin/invites", "POST", { code, note, max_uses });
      document.getElementById("newCode").value = ""; document.getElementById("newNote").value = ""; showToast("Generated: " + res.code); loadAdmin();
    }
    async function toggleInvite(id) { await adminApi(`/api/admin/invites/${id}/toggle`, "POST"); loadAdmin(); showToast("Updated"); }
    async function deleteInvite(id) { if (confirm("Delete key?")) { await adminApi(`/api/admin/invites/${id}`, "DELETE"); loadAdmin(); showToast("Deleted"); } }
    async function toggleUser(id) { await adminApi(`/api/admin/users/${id}/toggle-block`, "POST"); loadAdmin(); showToast("Updated"); }
    async function deleteUser(id) { if (confirm("Delete user?")) { await adminApi(`/api/admin/users/${id}`, "DELETE"); loadAdmin(); showToast("Deleted"); } }
    async function savePlatformConfig() { await adminApi("/api/admin/config", "POST", { allow_signups: document.getElementById("allowSignupsChk").checked, hero_badge: document.getElementById("heroBadgeInput").value }); showToast("Published!"); }
    if (sPwd) { document.getElementById("adminPwd").value = sPwd; unlockAdmin(); }
  </script>
</body>
</html>""".replace("__FAST_HEAD__", FAST_HEAD).replace("__FAST_SCRIPTS__", FAST_SCRIPTS)


def render_legal_page(title: str, updated: str, sections: list[tuple[str, str]]) -> str:
    body_blocks = "".join(
        f"""<div style="margin-top:16px;"><h2 style="font-size:16px;font-weight:700;color:#fff;margin-bottom:6px;">{heading}</h2><p style="font-size:13.5px;color:#a1a1aa;line-height:1.65;">{text}</p></div>"""
        for heading, text in sections
    )
    return (
        """<!DOCTYPE html>
<html lang="en">
<head><title>DropDM — __TITLE__</title>__FAST_HEAD__</head>
<body style="min-height:100vh;min-height:100dvh;display:flex;align-items:center;justify-content:center;padding:24px;">
  <div class="glow-stage"><div class="glow-orb glow-1"></div><div class="glow-orb glow-2"></div></div>
  <div class="card" style="position:relative;z-index:1;max-width:740px;width:100%;padding:34px;">
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
      <a href="/" style="font-size:13px;color:#818cf8;font-weight:600;">← Back to DropDM</a>
      <span class="mono" style="font-size:11px;color:#71717a;">Last Updated: __UPDATED__</span>
    </div>
    <h1 style="font-size:28px;font-weight:800;margin-top:14px;">__TITLE__</h1>
    __BODY__
    <div style="margin-top:26px;padding-top:16px;border-top:1px solid rgba(255,255,255,0.08);display:flex;gap:18px;font-size:12px;color:#818cf8;">
      <a href="/privacy">Privacy Policy</a><a href="/terms">Terms of Service</a><a href="/data-deletion">Data Deletion</a>
    </div>
  </div>
</body>
</html>"""
        .replace("__FAST_HEAD__", FAST_HEAD)
        .replace("__TITLE__", title)
        .replace("__UPDATED__", updated)
        .replace("__BODY__", body_blocks)
    )


PRIVACY_SECTIONS = [
    ("1. Overview & Official Meta API Usage", "DropDM provides Instagram comment-to-DM automation tools using official Meta Graph APIs and never stores your Instagram password."),
    ("2. Information We Collect", "We store your Instagram User ID, username, connected Page identifiers, OAuth access tokens, automation rules, and comment delivery logs."),
    ("3. How We Use Your Data", "Used solely to listen for incoming comment webhooks and send configured DMs and public replies."),
    ("4. Data Sharing & Security", "We never sell or share your data with third parties. All records are encrypted in transit via TLS."),
    ("5. Data Retention & Contact", "Contact shaikabdulkhaderjilani0@gmail.com anytime for full account or data removal."),
]

TERMS_SECTIONS = [
    ("1. Acceptance of Terms", "By using DropDM (https://ig-auto-dm-alwy.onrender.com), you agree to follow Meta Platform Terms and Instagram Community Guidelines."),
    ("2. Authorized Account Usage", "Connect only Instagram Professional accounts you own or manage."),
    ("3. Rate Limits", "Automated DMs follow official Meta Graph API rate limits."),
]

DELETION_SECTIONS = [
    ("1. Instant Revoke", "Remove DropDM anytime in Instagram Settings → Apps and Websites → Active."),
    ("2. Database Purge", "Email shaikabdulkhaderjilani0@gmail.com with your @username to purge all MongoDB records within 24 hours."),
]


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
    return render_legal_page("Privacy Policy", "December 2026", PRIVACY_SECTIONS)


@app.get("/terms", response_class=HTMLResponse)
async def terms_page():
    return render_legal_page("Terms of Service", "December 2026", TERMS_SECTIONS)


@app.get("/data-deletion", response_class=HTMLResponse)
async def data_deletion_page():
    return render_legal_page("User Data Deletion Instructions", "December 2026", DELETION_SECTIONS)
