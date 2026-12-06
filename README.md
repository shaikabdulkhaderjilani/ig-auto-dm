# DropDM — Private Instagram Comment-to-DM Automation Engine

DropDM is a multi-tenant, high-speed Instagram automation platform built with **FastAPI**, **MongoDB**, and the **Official Meta Instagram Graph API**. It turns post and Reel comments into instant, personalized Direct Messages while posting rotating public comment replies to boost organic engagement.

🔗 **Live App:** https://ig-auto-dm-alwy.onrender.com

---

## Core Features

- **Per-Reel & Per-Post Precision Locking:** Bind unique trigger keywords and custom DM links (brochures, checkout links, WhatsApp redirects) to individual Instagram Reels or Posts, or set global fallback triggers.
- **Sub-Second Webhook Engine:** Asynchronous FastAPI webhook handler (`/webhook`) processes comment events and delivers private DMs in under a second.
- **Rotating Public Comment Replies:** Automatically posts natural, randomized public replies underneath triggered comments to increase comment velocity and Explore reach.
- **Smart Deduplication:** Prevents duplicate DMs if a follower comments multiple times on the same Reel or Post.
- **Multi-Tenant Client Studio (`/dashboard`):** Invite-only VIP workspaces with one-click Meta OAuth login, live Instagram media picker, rule toggle/edit controls, and real-time delivery logs.
- **Owner Control Panel (`/admin`):** Built-in admin dashboard to generate single-use or multi-use VIP invite keys, manage connected client accounts, and update live site settings without redeploying.

---

## Tech Stack

- **Backend:** Python, FastAPI, Uvicorn, HTTPX (Async)
- **Database:** MongoDB Atlas (`pymongo`)
- **API Integration:** Meta Instagram Graph API v21.0 (Unified OAuth + Webhooks)
- **Frontend:** Zero-dependency responsive HTML/CSS/JS studio UI

---

## Local Setup & Development

1. **Clone the repository:**
   ```bash
   git clone [https://github.com/shaikabdulkhaderjilani/ig-auto-dm.git](https://github.com/shaikabdulkhaderjilani/ig-auto-dm.git)
   cd ig-auto-dm
