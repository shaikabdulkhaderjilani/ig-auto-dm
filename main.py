import os
import random
import httpx
from fastapi import FastAPI, Request, HTTPException

app = FastAPI()

VERIFY_TOKEN = os.getenv("VERIFY_TOKEN", "abdi_ig_verify_2026")
PAGE_ACCESS_TOKEN = os.getenv("PAGE_ACCESS_TOKEN", "")
IG_USER_ID = os.getenv("IG_USER_ID", "")
TRIGGER_KEYWORD = os.getenv("TRIGGER_KEYWORD", "link").lower()
DM_MESSAGE = os.getenv("DM_MESSAGE", "Hey! Nuvvu adigina link idhigo bro: https://example.com")
ENABLE_PUBLIC_REPLY = os.getenv("ENABLE_PUBLIC_REPLY", "true").lower() == "true"

sent_cache = set()

PUBLIC_REPLIES = [
    "Sent you a DM! Check your message requests.",
    "Check your DM bro, details pampincha!",
    "Just messaged you the link!",
    "DM check cheyandi, akkada link undhi."
]


@app.get("/")
async def health_check():
    return {"status": "running", "service": "ig-comment-to-dm"}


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
                    comment_text = value.get("text", "").lower()
                    comment_id = value.get("id")
                    commenter_id = value.get("from", {}).get("id")
                    media_id = value.get("media", {}).get("id", "unknown")

                    if not comment_id or commenter_id == IG_USER_ID:
                        continue

                    user_media_key = (commenter_id, media_id)
                    if TRIGGER_KEYWORD in comment_text and user_media_key not in sent_cache:
                        sent_cache.add(user_media_key)
                        await send_private_dm(comment_id)
                        if ENABLE_PUBLIC_REPLY:
                            await reply_to_comment(comment_id)

    return {"status": "ok"}


async def send_private_dm(comment_id: str):
    url = f"https://graph.facebook.com/v21.0/{IG_USER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {PAGE_ACCESS_TOKEN}",
        "Content-Type": "application/json"
    }
    payload = {
        "recipient": {"comment_id": comment_id},
        "message": {"text": DM_MESSAGE}
    }
    async with httpx.AsyncClient() as client:
        res = await client.post(url, json=payload, headers=headers)
        print("Private DM Status:", res.status_code, res.text)


async def reply_to_comment(comment_id: str):
    url = f"https://graph.facebook.com/v21.0/{comment_id}/replies"
    headers = {
        "Authorization": f"Bearer {PAGE_ACCESS_TOKEN}",
        "Content-Type": "application/json"
    }
    payload = {
        "message": random.choice(PUBLIC_REPLIES)
    }
    async with httpx.AsyncClient() as client:
        res = await client.post(url, json=payload, headers=headers)
        print("Comment Reply Status:", res.status_code, res.text)
