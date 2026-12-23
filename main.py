"""
FREE REDEEM CODE BOT (Single-File Complete)
- Force Join (up to 12 slots) + Join Request tracking (no auto-approve)
- Works for PRIVATE + PUBLIC channels (join request OR direct join)
- Leave/Kick detection (live check + stored state) so leaving blocks CLAIM ✅
- CLAIM button name (emoji ok) + colour editable from Admin Panel -> CLAIM Button
- Each force-join slot has its own colour (Auto = Force Slots colour), editable from Slots page
- Back button on sub-pages + clean replace (no duplicate messages)
- Per-button color customization from /admin -> Button Colors
- Referral system + Withdrawal approval + Redeem Code delivery to user DM

Install:
    pip install -U python-telegram-bot>=22.7

IMPORTANT: Bot must be ADMIN in every force-join channel (needed for
get_chat_member + chat_member leave detection). For private channels also
set the numeric chat_id in the slot.
"""

import asyncio
import io
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatJoinRequestHandler,
    ChatMemberHandler,
    CommandHandler,
    ContextTypes,
    Defaults,
    MessageHandler,
    filters,
)
from telegram.request import HTTPXRequest

BOT_TOKEN = os.getenv("BOT_TOKEN", "8851211796:AAHHtLMlThYNgnreTK5LAliwrsAJHMK9FnY").strip()
ADMIN_CHAT_ID = int(os.getenv("ADMIN_CHAT_ID", "8791864935"))

BASE_DIR = Path((os.getenv("DATA_DIR") or "").strip() or Path(__file__).parent)
BASE_DIR.mkdir(parents=True, exist_ok=True)
SLOTS_FILE = BASE_DIR / "channel_slots.json"
COLOR_FILE = BASE_DIR / "button_color.json"
USERS_FILE = BASE_DIR / "users.json"
ADMINS_FILE = BASE_DIR / "bot_admins.json"
WELCOME_PHOTO_FILE = BASE_DIR / "welcome_photo.json"
CONFIG_FILE = BASE_DIR / "bot_config.json"
JOIN_REQ_FILE = BASE_DIR / "join_requests.json"
WITHDRAW_FILE = BASE_DIR / "withdrawals.json"

MAX_SLOTS = 12
MAX_CLAIM_TEXT = 40

COLOR_META = {
    "green": ("🟢", "Green", "success"),
    "sky": ("🔵", "Sky", "primary"),
    "red": ("🔴", "Red", "danger"),
    "default": ("⚪", "Default", None),
}
COLOR_ORDER = ["green", "sky", "red", "default"]
# Slot colour: None = Auto (inherit Force Slots colour from Button Colors)
SLOT_COLOR_ORDER = [None] + COLOR_ORDER

DEFAULT_BUTTON_STYLES = {
    "force_slots": "sky",
    "claim": "green",
    "profile": "sky",
    "refer": "green",
    "withdraw": "red",
    "updates": "sky",
    "broadcast": "sky",
    "total_users": "green",
    "slots": "sky",
    "set_updates": "sky",
    "set_refer": "green",
    "set_min_wd": "green",
    "set_welcome": "sky",
    "pending_wd": "red",
    "set_photo": "sky",
    "remove_photo": "red",
    "admin_panel": "green",
    "colors_menu": "sky",
    "back": "default",
}

BUTTON_LABELS = {
    "force_slots": "Force Slots (default)",
    "claim": "CLAIM Button",
    "profile": "Profile",
    "refer": "Refer & Earn",
    "withdraw": "Withdrawal",
    "updates": "Updates Channel",
    "broadcast": "Broadcast",
    "total_users": "Total User",
    "slots": "Force Slots",
    "set_updates": "Updates Link",
    "set_refer": "Refer Rate",
    "set_min_wd": "Min Withdraw",
    "set_welcome": "Welcome Text",
    "pending_wd": "Pending WD",
    "set_photo": "Set Photo",
    "remove_photo": "Remove Photo",
    "admin_panel": "Admin Panel",
    "colors_menu": "Button Colors",
    "back": "Back",
}

DEFAULT_CONFIG = {
    "backup_hours": 6,
    "revoke_msg": "⚠️ A user you referred left a required channel, so {amount} has been deducted from your balance.",
    "reward_msg": "🎉 Referral reward! {amount} added to your balance.",
    "refer_reward": 5.0,
    "min_withdraw": 20.0,
    "currency": "₹",
    "updates_url": "https://t.me/your_updates_channel",
    "claim_text": "CLAIM ✅",
    "welcome_text": (
        "🎉 𝐖𝐞𝐥𝐜𝐨𝐦𝐞 𝐓𝐨 𝐑𝐞𝐝𝐞𝐞𝐦 𝐂𝐨𝐝𝐞 𝐁𝐨𝐭 🎁\n\n"
        "👋 𝐇𝐞𝐥𝐥𝐨 {name}!\n"
        "🆔 𝐔𝐬𝐞𝐫 𝐈𝐃: {user_id}\n\n"
        "✨ Refer karo, rewards kamao aur turant redeem codes paao!"
    ),
    "force_text": (
        "🚫 𝐅𝐨𝐫𝐜𝐞 𝐉𝐨𝐢𝐧 𝐑𝐞𝐪𝐮𝐢𝐫𝐞𝐝\n\n"
        "👋 Hello {name} (ID: {user_id})\n"
        "Sab channels join karo ya join request bhejiye, "
        "phir 𝐂𝐋𝐀𝐈𝐌 ✅ button par click kijiye."
    ),
}


def _read_json(path: Path, default):
    try:
        if not path.exists():
            return default
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _next_in(order: list, current):
    try:
        idx = order.index(current)
    except ValueError:
        idx = -1
    return order[(idx + 1) % len(order)]


# ---------------- Config & Colors ----------------

def load_config() -> dict:
    data = _read_json(CONFIG_FILE, {})
    merged = dict(DEFAULT_CONFIG)
    if isinstance(data, dict):
        merged.update(data)
    ft = str(merged.get("force_text", ""))
    if "auto-approve" in ft.lower():
        ft = re.sub(r"\s*\([^)]*auto-approve[^)]*\),?", "", ft, flags=re.IGNORECASE)
        merged["force_text"] = ft
    if not str(merged.get("claim_text", "")).strip():
        merged["claim_text"] = DEFAULT_CONFIG["claim_text"]
    return merged


def save_config(cfg: dict) -> None:
    _write_json(CONFIG_FILE, cfg)


def load_button_styles() -> dict[str, str]:
    data = _read_json(COLOR_FILE, {})
    styles = dict(DEFAULT_BUTTON_STYLES)
    if isinstance(data, dict):
        raw = data.get("button_styles", data)
        if isinstance(raw, dict):
            for k, v in raw.items():
                if k in styles and v in COLOR_META:
                    styles[k] = v
    return styles


def save_button_styles(styles: dict[str, str]) -> None:
    _write_json(COLOR_FILE, {"button_styles": styles})


def get_style_kw(key: str) -> str | None:
    color_key = load_button_styles().get(key, "default")
    return COLOR_META.get(color_key, COLOR_META["default"])[2]


_UNSET = object()


def mk_btn(
    text: str,
    *,
    style_key: str = "back",
    url: str | None = None,
    callback_data: str | None = None,
    force_style: object = _UNSET,
) -> InlineKeyboardButton:
    kwargs = {}
    if url is not None:
        kwargs["url"] = url
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    # force_style=_UNSET -> use style_key from Button Colors.
    # force_style=None   -> no colour (plain button).
    # force_style="x"    -> that exact style.
    style = get_style_kw(style_key) if force_style is _UNSET else force_style
    if style is not None:
        try:
            return InlineKeyboardButton(text, style=style, **kwargs)
        except TypeError:
            pass
    return InlineKeyboardButton(text, **kwargs)


def slot_style_value(slot: dict) -> str | None:
    """Style for a force-join slot: its own colour, or Force Slots colour if Auto."""
    color = slot.get("color")
    if color is None:
        return get_style_kw("force_slots")
    return COLOR_META[color][2]


def slot_color_label(slot: dict) -> str:
    color = slot.get("color")
    if color is None:
        return "Auto"
    return COLOR_META[color][1]


# ---------------- Users, Admins, Slots, Photo ----------------

def load_users_db() -> dict:
    data = _read_json(USERS_FILE, {})
    if isinstance(data, list):
        return {
            str(uid): {
                "name": "User",
                "username": "",
                "balance": 0.0,
                "refer_count": 0,
                "referred_by": None,
                "claimed": False,
                "total_withdrawn": 0.0,
            }
            for uid in data
        }
    return data if isinstance(data, dict) else {}


def save_users_db(db: dict) -> None:
    _write_json(USERS_FILE, db)


def ensure_user(user, referred_by: int | None = None) -> tuple[dict, bool]:
    db = load_users_db()
    uid = str(user.id)
    full_name = " ".join(p for p in [user.first_name, user.last_name] if p) or "User"
    is_new = uid not in db

    if is_new:
        db[uid] = {
            "name": full_name,
            "username": user.username or "",
            "balance": 0.0,
            "refer_count": 0,
            "referred_by": referred_by if referred_by and referred_by != user.id else None,
            "claimed": False,
            "total_withdrawn": 0.0,
        }
        save_users_db(db)
    else:
        db[uid]["name"] = full_name
        db[uid]["username"] = user.username or ""
        save_users_db(db)
    return db[uid], is_new


def credit_referrer_if_eligible(user_id: int):
    """Returns (referrer_id, amount) when a reward was credited now, otherwise None."""
    db = load_users_db()
    rec = db.get(str(user_id))
    if not rec or rec.get("claimed"):
        return None
    rec["claimed"] = True
    ref_id = rec.get("referred_by")
    reward = float(load_config().get("refer_reward", 5.0))
    credited = None
    if ref_id is not None and str(ref_id) in db and reward > 0:
        ref_rec = db[str(ref_id)]
        ref_rec["balance"] = round(float(ref_rec.get("balance", 0.0)) + reward, 2)
        ref_rec["refer_count"] = int(ref_rec.get("refer_count", 0)) + 1
        rec["refer_paid"] = reward
        credited = (int(ref_id), reward)
    save_users_db(db)
    return credited


async def notify_referral_reward(context: ContextTypes.DEFAULT_TYPE, credited) -> None:
    if not credited:
        return
    ref_id, amount = credited
    tpl = str(load_config().get("reward_msg", "") or "").strip()
    if not tpl:
        return
    cur = load_config().get("currency", "₹")
    try:
        text = tpl.format(amount=f"{cur}{amount:.2f}")
    except (KeyError, IndexError, ValueError):
        text = f"🎉 Referral reward! {cur}{amount:.2f} added to your balance."
    try:
        await context.bot.send_message(chat_id=ref_id, text=text)
    except TelegramError:
        pass


def is_required_chat(chat) -> bool:
    uname = ("@" + chat.username).lower() if getattr(chat, "username", None) else ""
    for s in load_slots():
        if not s.get("url"):
            continue
        if s.get("chat_id") is not None and str(s["chat_id"]) == str(chat.id):
            return True
        m = re.match(r"^t\.me/([a-z0-9_]{5,})$", norm_invite(s["url"]))
        if uname and m and ("@" + m.group(1)) == uname:
            return True
    return False


async def revoke_referral_for(user_id: int, chat, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Referred user required channel chhadle referrer-er balance theke reward kete nibe."""
    if not is_required_chat(chat):
        return
    db = load_users_db()
    rec = db.get(str(user_id))
    if not rec or rec.get("refer_revoked") or not rec.get("refer_paid"):
        return
    amt = float(rec.get("refer_paid") or 0)
    rec["refer_revoked"] = True
    ref_id = rec.get("referred_by")
    if ref_id is not None and str(ref_id) in db and amt > 0:
        ref = db[str(ref_id)]
        ref["balance"] = max(0.0, round(float(ref.get("balance", 0.0)) - amt, 2))
        ref["refer_count"] = max(0, int(ref.get("refer_count", 0)) - 1)
    save_users_db(db)
    if ref_id is not None:
        cur = load_config().get("currency", "₹")
        tpl = str(load_config().get("revoke_msg", "") or "")
        try:
            text = tpl.format(amount=f"{cur}{amt:.2f}")
        except (KeyError, IndexError, ValueError):
            text = f"⚠️ A user you referred left a required channel, so {cur}{amt:.2f} has been deducted from your balance."
        try:
            await context.bot.send_message(chat_id=int(ref_id), text=text)
        except TelegramError:
            pass


def load_welcome_photo() -> str | None:
    data = _read_json(WELCOME_PHOTO_FILE, {})
    return str(data["file_id"]) if isinstance(data, dict) and data.get("file_id") else None


def load_welcome_kind() -> str:
    data = _read_json(WELCOME_PHOTO_FILE, {})
    return str(data.get("type", "photo")) if isinstance(data, dict) else "photo"


def save_welcome_media(file_id: str, kind: str) -> None:
    _write_json(WELCOME_PHOTO_FILE, {"file_id": file_id, "type": kind})


def save_welcome_photo(file_id: str) -> None:
    save_welcome_media(file_id, "photo")


def remove_welcome_photo() -> bool:
    try:
        WELCOME_PHOTO_FILE.unlink()
        return True
    except FileNotFoundError:
        return False


def load_admins() -> set[int]:
    data = _read_json(ADMINS_FILE, [])
    return {int(x) for x in data} if isinstance(data, list) else set()


def save_admins(admins: set[int]) -> None:
    _write_json(ADMINS_FILE, sorted(admins))


def is_owner(update: Update) -> bool:
    return bool(ADMIN_CHAT_ID and update.effective_user and update.effective_user.id == ADMIN_CHAT_ID)


def is_admin(update: Update) -> bool:
    if not update.effective_user:
        return False
    uid = update.effective_user.id
    return uid == ADMIN_CHAT_ID or uid in load_admins()


def load_slots() -> list[dict]:
    data = _read_json(SLOTS_FILE, [])
    if not isinstance(data, list):
        return []
    slots = []
    for item in data[:MAX_SLOTS]:
        if isinstance(item, dict):
            color = item.get("color")
            slots.append({
                "name": str(item.get("name") or f"Channel {len(slots) + 1}"),
                "url": str(item.get("url") or ""),
                "chat_id": item.get("chat_id"),
                "color": color if color in COLOR_META else None,
            })
    return slots


def save_slots(slots: list[dict]) -> None:
    _write_json(SLOTS_FILE, slots[:MAX_SLOTS])


def valid_channel_link(url: str) -> bool:
    return bool(re.match(r"^https?://t\.me/[A-Za-z0-9_+/-]+/?$", url))


# ---------------- Join Requests & Membership Tracking ----------------

def load_join_requests() -> dict:
    data = _read_json(JOIN_REQ_FILE, {})
    if not isinstance(data, dict):
        return {"by_chat": {}, "by_user": {}}
    data.setdefault("by_chat", {})
    data.setdefault("by_user", {})
    return data


def save_join_requests(data: dict) -> None:
    _write_json(JOIN_REQ_FILE, data)


def norm_invite(url: str | None) -> str:
    """Same channel link in any form -> one comparable string (https, www, joinchat/, trailing slash)."""
    u = (url or "").strip()
    u = re.sub(r"^https?://", "", u, flags=re.I)
    u = re.sub(r"^www\.", "", u, flags=re.I)
    u = u.rstrip("/")
    m = re.match(r"^t\.me/joinchat/([A-Za-z0-9_-]+)$", u, re.I)
    if m:
        u = "t.me/+" + m.group(1)
    return u.lower()


def learn_chat_id(cid: int, username: str | None, invite_link: str | None) -> None:
    """Auto-fill missing chat_id for a slot when a join/join-request event matches its link."""
    slots = load_slots()
    changed = False
    inv = norm_invite(invite_link)
    uname = ("@" + username).lower() if username else ""
    for s in slots:
        if s.get("chat_id") is not None or not s.get("url"):
            continue
        surl = norm_invite(s["url"])
        m = re.match(r"^t\.me/([a-z0-9_]{5,})$", surl)
        slot_user = ("@" + m.group(1)).lower() if m and not m.group(1).startswith("+") else ""
        if (inv and inv == surl) or (uname and slot_user and uname == slot_user):
            s["chat_id"] = cid
            changed = True
    if changed:
        save_slots(slots)


async def on_join_request(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Records join requests WITHOUT auto-approving."""
    req = update.chat_join_request
    if not req:
        return
    reqs = load_join_requests()
    cid = str(req.chat.id)
    uid = str(req.from_user.id)
    now = int(time.time())
    chat_username = req.chat.username or ""
    invite_link = req.invite_link.invite_link if req.invite_link else ""

    reqs.setdefault("by_chat", {}).setdefault(cid, {})
    reqs["by_chat"][cid][uid] = {
        "name": req.from_user.full_name,
        "username": req.from_user.username or "",
        "status": "pending",
        "joined": False,
        "ts": now,
    }
    reqs.setdefault("by_user", {}).setdefault(uid, {})
    reqs["by_user"][uid][cid] = {
        "status": "pending",
        "joined": False,
        "invite_link": invite_link,
        "chat_username": chat_username,
        "ts": now,
    }
    learn_chat_id(req.chat.id, req.chat.username, invite_link)
    save_join_requests(reqs)
    ensure_user(req.from_user)


def _is_in_chat(member) -> bool:
    if member.status in ("member", "administrator", "creator"):
        return True
    if member.status == "restricted":
        return bool(getattr(member, "is_member", False))
    return False


async def on_chat_member_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Keeps membership state in sync:
    - joined (via request approval OR direct join) -> record as joined
    - left / kicked -> remove record, so CLAIM is blocked
    """
    cmu = update.chat_member
    if not cmu:
        return
    new_member = cmu.new_chat_member
    cid = str(cmu.chat.id)
    uid = str(new_member.user.id)
    username = cmu.chat.username or ""
    _inv = cmu.invite_link.invite_link if getattr(cmu, "invite_link", None) else ""
    learn_chat_id(cmu.chat.id, cmu.chat.username, _inv)
    now = int(time.time())

    reqs = load_join_requests()

    if new_member.status in ("left", "kicked") or (
        new_member.status == "restricted" and not getattr(new_member, "is_member", False)
    ):
        reqs.setdefault("by_chat", {}).get(cid, {}).pop(uid, None)
        reqs.setdefault("by_user", {}).get(uid, {}).pop(cid, None)
        save_join_requests(reqs)
        await revoke_referral_for(int(uid), cmu.chat, context)
        return

    if _is_in_chat(new_member):
        reqs.setdefault("by_chat", {}).setdefault(cid, {})
        reqs["by_chat"][cid][uid] = {
            "name": new_member.user.full_name,
            "username": new_member.user.username or "",
            "status": "member",
            "joined": True,
            "ts": now,
        }
        reqs.setdefault("by_user", {}).setdefault(uid, {})
        old = reqs["by_user"][uid].get(cid, {})
        reqs["by_user"][uid][cid] = {
            "status": "member",
            "joined": True,
            "invite_link": old.get("invite_link", ""),
            "chat_username": username or old.get("chat_username", ""),
            "ts": now,
        }
        save_join_requests(reqs)


def _find_req_record(reqs: dict, uid_str: str, cid_str: str | None, username: str | None, url: str | None) -> dict | None:
    """Find THIS channel's record for the user only (never another channel's)."""
    user_map = reqs.get("by_user", {}).get(uid_str, {})
    if cid_str and cid_str in user_map:
        return user_map[cid_str]
    for info in user_map.values():
        chat_username = info.get("chat_username") or ""
        if username and chat_username and ("@" + chat_username).lower() == username.lower():
            return info
        if url and info.get("invite_link") and norm_invite(info["invite_link"]) == norm_invite(url):
            return info
    return None


async def _bot_is_admin_in(chat, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if chat is None:
        return False
    try:
        me = await context.bot.get_chat_member(chat_id=chat, user_id=context.bot.id)
        return me.status in ("administrator", "creator")
    except TelegramError:
        return False


async def _slot_target(slot: dict):
    if slot.get("chat_id") is not None:
        return slot["chat_id"]
    m = re.match(r"^https?://t\.me/([A-Za-z0-9_]{5,})/?$", slot.get("url", ""))
    if m and not m.group(1).startswith("+"):
        return "@" + m.group(1)
    return None


async def check_all_channels_joined(user_id: int, context: ContextTypes.DEFAULT_TYPE) -> tuple[bool, list[str]]:
    slots = [s for s in load_slots() if s.get("url")]
    if not slots:
        return True, []
    reqs = load_join_requests()
    uid_str = str(user_id)
    missing = []
    log = logging.getLogger(__name__)

    for slot in slots:
        name = slot.get("name") or "Channel"
        chat_id = slot.get("chat_id")
        url = slot.get("url", "")
        target = await _slot_target(slot)
        username = target if isinstance(target, str) else None
        rec = _find_req_record(reqs, uid_str, None if chat_id is None else str(chat_id), username, url)

        # 1) Live check: most reliable when bot is admin in the channel
        if target is not None:
            try:
                member = await context.bot.get_chat_member(chat_id=target, user_id=user_id)
                if _is_in_chat(member):
                    continue
                # not in channel: pending join request still counts
                if rec and rec.get("status") == "pending" and not rec.get("joined"):
                    continue
                missing.append(name)
                continue
            except TelegramError as exc:
                log.warning("get_chat_member failed for %s: %s", target, exc)

        # 2) Live check unavailable: trust stored state, only if bot is admin there
        if rec and rec.get("status") in ("pending", "member") and (
            target is None or await _bot_is_admin_in(target, context)
        ):
            continue
        missing.append(name)

    return len(missing) == 0, missing


async def diag(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin-only: shows exactly why each slot passes or fails for the admin's own account."""
    if not is_admin(update):
        return
    uid = update.effective_user.id
    slots = [s for s in load_slots() if s.get("url")]
    if not slots:
        await update.message.reply_text("No slots yet.")
        return
    lines = [f"Your ID: {uid}"]
    for s in slots:
        target = await _slot_target(s)
        if target is None:
            lines.append(f"- {s['name']}\n  target: NONE (no chat_id, private link)\n  chat_id is saved automatically after the first join or request.")
            continue
        bot_adm = await _bot_is_admin_in(target, context)
        try:
            m = await context.bot.get_chat_member(chat_id=target, user_id=uid)
            st = m.status
        except TelegramError as exc:
            st = f"ERROR: {exc}"
        lines.append(f"- {s['name']}\n  target: {target}\n  bot admin: {bot_adm}\n  your status: {st}")
    await update.message.reply_text("\n".join(lines))


# ---------------- Withdrawals ----------------

def load_withdrawals() -> dict:
    data = _read_json(WITHDRAW_FILE, {})
    return data if isinstance(data, dict) else {}


def save_withdrawals(data: dict) -> None:
    _write_json(WITHDRAW_FILE, data)


# ---------------- Single-Page Replace Helper (No Duplicates) ----------------

async def render_page(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    reply_markup: InlineKeyboardMarkup,
    *,
    photo: str | None = None,
    media_type: str = "photo",
    parse_mode: str | None = None,
    replace_previous: bool = True,
) -> None:
    chat_id = update.effective_chat.id
    query = update.callback_query

    if replace_previous and query and query.message:
        try:
            await query.message.delete()
        except TelegramError:
            pass

    if photo and media_type == "video":
        await context.bot.send_video(
            chat_id=chat_id,
            video=photo,
            caption=text,
            reply_markup=reply_markup,
            parse_mode=parse_mode,
        )
    elif photo:
        await context.bot.send_photo(
            chat_id=chat_id,
            photo=photo,
            caption=text,
            reply_markup=reply_markup,
            parse_mode=parse_mode,
        )
    else:
        await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=reply_markup,
            parse_mode=parse_mode,
        )


# ---------------- Keyboards ----------------

def force_join_keyboard() -> InlineKeyboardMarkup:
    slots = [s for s in load_slots() if s.get("url")]
    buttons = [
        mk_btn(s["name"], url=s["url"], force_style=slot_style_value(s))
        for s in slots
    ]
    rows = [[b] for b in buttons]
    claim_text = str(load_config().get("claim_text") or DEFAULT_CONFIG["claim_text"])
    rows.append([mk_btn(claim_text, style_key="claim", callback_data="claim_verify")])
    return InlineKeyboardMarkup(rows)


def main_menu_keyboard() -> InlineKeyboardMarkup:
    updates_url = load_config().get("updates_url") or "https://t.me/telegram"
    return InlineKeyboardMarkup([
        [
            mk_btn("👤 Profile", style_key="profile", callback_data="user:profile"),
            mk_btn("🎁 Refer & Earn", style_key="refer", callback_data="user:refer"),
        ],
        [
            mk_btn("💸 Withdrawal", style_key="withdraw", callback_data="user:withdraw"),
            mk_btn("📣 Updates Channel", style_key="updates", url=updates_url),
        ],
    ])


def admin_keyboard() -> InlineKeyboardMarkup:
    cfg = load_config()
    curr = cfg.get("currency", "₹")
    return InlineKeyboardMarkup([
        [
            mk_btn("📢 Broadcast", style_key="broadcast", callback_data="admin:broadcast"),
            mk_btn("👥 Total User", style_key="total_users", callback_data="admin:total_users"),
        ],
        [
            mk_btn("📦 Force Slots", style_key="slots", callback_data="admin:slots"),
            mk_btn("📣 Updates Link", style_key="set_updates", callback_data="admin:set_updates"),
        ],
        [
            mk_btn(f"💰 Refer ({curr}{cfg['refer_reward']})", style_key="set_refer", callback_data="admin:set_refer"),
            mk_btn(f"🏦 Min WD ({curr}{cfg['min_withdraw']})", style_key="set_min_wd", callback_data="admin:set_min_wd"),
        ],
        [
            mk_btn("✏️ Welcome Text", style_key="set_welcome", callback_data="admin:set_welcome_text"),
            mk_btn("💸 Pending WD", style_key="pending_wd", callback_data="admin:withdrawals"),
        ],
        [
            mk_btn("🖼 Set Photo / Video", style_key="set_photo", callback_data="welcome_photo:set"),
            mk_btn("🗑 Remove Photo", style_key="remove_photo", callback_data="welcome_photo:remove"),
        ],
        [
            mk_btn("🔘 CLAIM Button", style_key="claim", callback_data="admin:claim_btn"),
        ],
        [
            mk_btn("📝 Force Join Text", style_key="set_welcome", callback_data="admin:force_text"),
        ],
        [
            mk_btn("📨 Messages", style_key="set_welcome", callback_data="admin:msgs"),
        ],
        [
            mk_btn("💾 Backup Now", style_key="set_welcome", callback_data="admin:backup_now"),
            mk_btn("♻️ Restore", style_key="set_welcome", callback_data="admin:restore"),
        ],
        [
            mk_btn("⏱ Backup Interval", style_key="set_welcome", callback_data="admin:set_backup_hours"),
        ],
        [
            mk_btn("🎨 Button Colors", style_key="colors_menu", callback_data="admin:colors"),
            mk_btn("👑 Admin Panel", style_key="admin_panel", callback_data="admin:manage"),
        ],
        [
            mk_btn("⬅️ Back", style_key="back", callback_data="user:home"),
        ],
    ])


def claim_menu_text() -> str:
    cfg = load_config()
    ck = load_button_styles().get("claim", "green")
    _, label, _ = COLOR_META[ck]
    return (
        "🔘 𝐂𝐋𝐀𝐈𝐌 𝐁𝐮𝐭𝐭𝐨𝐧\n\n"
        f"Current Name: {cfg.get('claim_text')}\n"
        f"Current Colour: {label}\n\n"
        "Change the name (emoji allowed) or cycle the colour."
    )


def claim_menu_keyboard() -> InlineKeyboardMarkup:
    ck = load_button_styles().get("claim", "green")
    marker, label, _ = COLOR_META[ck]
    return InlineKeyboardMarkup([
        [mk_btn("✏️ Change Name", style_key="set_welcome", callback_data="admin:claim_text")],
        [mk_btn(f"{marker} Colour: {label}", style_key="claim", callback_data="admin:claim_cycle")],
        [mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")],
    ])


def colors_menu_keyboard() -> InlineKeyboardMarkup:
    styles = load_button_styles()
    rows = []
    keys = list(BUTTON_LABELS.keys())
    for i in range(0, len(keys), 2):
        row = []
        for k in keys[i:i + 2]:
            ck = styles.get(k, "default")
            marker, label, _ = COLOR_META[ck]
            row.append(mk_btn(f"{marker} {BUTTON_LABELS[k]} ({label})", style_key=k, callback_data=f"cycle_color:{k}"))
        rows.append(row)
    rows.append([mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")])
    return InlineKeyboardMarkup(rows)


def admin_management_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            mk_btn("➕ Add Admin", style_key="admin_panel", callback_data="admins:add"),
            mk_btn("➖ Remove Admin", style_key="remove_photo", callback_data="admins:remove"),
        ],
        [mk_btn("📋 List Admins", style_key="broadcast", callback_data="admins:list")],
        [mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")],
    ])


def slots_manager_markup(slots: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    for i, s in enumerate(slots):
        cid = s.get("chat_id") or "None"
        rows.append([
            mk_btn(f"📌 {s['name']} (ID:{cid})", style_key="slots", force_style=slot_style_value(s), callback_data=f"slot:view:{i}")
        ])
        row = []
        if s.get("url"):
            row.append(mk_btn("🔗 Open", style_key="updates", url=s["url"]))
        row.append(mk_btn("✏️ Name/Link", style_key="set_welcome", callback_data=f"slot:edit:{i}"))
        row.append(mk_btn(f"🎨 {slot_color_label(s)}", style_key="slots", callback_data=f"slot:color:{i}"))
        row.append(mk_btn("🗑 Remove", style_key="remove_photo", callback_data=f"slot:remove:{i}"))
        rows.append(row)
    if len(slots) < MAX_SLOTS:
        rows.append([mk_btn("➕ Add New Slot", style_key="claim", callback_data="slot:add")])
    rows.append([mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")])
    return InlineKeyboardMarkup(rows)


# ---------------- Pages ----------------

async def show_force_page(update: Update, context: ContextTypes.DEFAULT_TYPE, replace_previous: bool = True) -> None:
    user = update.effective_user
    full_name = " ".join(p for p in [user.first_name, user.last_name] if p) or "User"
    text = load_config()["force_text"].format(name=full_name, user_id=user.id)
    await render_page(update, context, text, force_join_keyboard(), replace_previous=replace_previous)


async def show_main_page(update: Update, context: ContextTypes.DEFAULT_TYPE, replace_previous: bool = True) -> None:
    user = update.effective_user
    rec = load_users_db().get(str(user.id), {})
    cfg = load_config()
    curr = cfg.get("currency", "₹")
    full_name = " ".join(p for p in [user.first_name, user.last_name] if p) or "User"
    caption = cfg["welcome_text"].format(name=full_name, user_id=user.id)
    caption += (
        f"\n\n💰 Balance: {curr}{float(rec.get('balance', 0.0)):.2f}"
        f"\n👥 Refers: {int(rec.get('refer_count', 0))}"
    )
    await render_page(
        update, context, caption, main_menu_keyboard(),
        photo=load_welcome_photo(), media_type=load_welcome_kind(), replace_previous=replace_previous,
    )


async def show_admin_page(update: Update, context: ContextTypes.DEFAULT_TYPE, replace_previous: bool = True) -> None:
    await render_page(
        update,
        context,
        "⚙️ 𝐀𝐝𝐦𝐢𝐧 𝐏𝐚𝐧𝐞𝐥 (A-Z Control)\n\n𝐌ᴀᴋᴇ 𝐁ʏ :- 𝐒ᴜʙʜᴏ 乂 𝐇ᴀᴄᴋs",
        admin_keyboard(),
        replace_previous=replace_previous,
    )


async def show_slot_view(update: Update, context: ContextTypes.DEFAULT_TYPE, idx: int, replace_previous: bool = True) -> None:
    slots = load_slots()
    if not 0 <= idx < len(slots):
        await show_slots_page(update, context, replace_previous=replace_previous)
        return
    s = slots[idx]
    text = (
        f"📌 {s['name']}\n🔗 {s['url']}\n🆔 {s.get('chat_id') or 'not set'}\n"
        f"🎨 Colour: {slot_color_label(s)}"
    )
    kb = InlineKeyboardMarkup([
        [
            mk_btn("✏️ Name", style_key="set_welcome", callback_data=f"slot:name:{idx}"),
            mk_btn("🔗 Link", style_key="set_welcome", callback_data=f"slot:link:{idx}"),
        ],
        [
            mk_btn("🆔 Chat ID", style_key="set_welcome", callback_data=f"slot:chatid:{idx}"),
            mk_btn(f"🎨 {slot_color_label(s)}", style_key="slots", callback_data=f"slot:vcolor:{idx}"),
        ],
        [mk_btn("🗑 Remove", style_key="remove_photo", callback_data=f"slot:remove:{idx}")],
        [mk_btn("⬅️ Back", style_key="back", callback_data="admin:slots")],
    ])
    await render_page(update, context, text, kb, replace_previous=replace_previous)


async def show_slots_page(update: Update, context: ContextTypes.DEFAULT_TYPE, replace_previous: bool = True) -> None:
    slots = load_slots()
    text = (
        "📦 𝐂𝐡𝐚𝐧𝐧𝐞𝐥 𝐒𝐥𝐨𝐭𝐬 𝐌𝐚𝐧𝐚𝐠𝐞𝐫\n\n"
        f"📊 Total Slots: {len(slots)} / {MAX_SLOTS}\n"
        "ℹ️ Each slot's name, link and colour can be set separately.\n"
        "🎨 Auto = Button Colors wala Force Slots colour.\n"
        "For a private channel, give the numeric chat_id (e.g. -1001234567890)."
    )
    await render_page(update, context, text, slots_manager_markup(slots), replace_previous=replace_previous)


# ---------------- Commands ----------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    ref_by = None
    if context.args:
        arg = context.args[0].strip()
        if arg.startswith("ref_") and arg[4:].isdigit():
            ref_by = int(arg[4:])

    _, is_new = ensure_user(user, referred_by=ref_by)
    if is_new:
        notif = f"🎉 New user\n👤 Name: {user.full_name}\n🆔 ID: {user.id}"
        for aid in ({ADMIN_CHAT_ID} | load_admins()):
            if aid:
                try:
                    await context.bot.send_message(chat_id=aid, text=notif)
                except TelegramError:
                    pass

    slots = [s for s in load_slots() if s.get("url")]
    ok = True
    if slots:
        ok, _ = await check_all_channels_joined(user.id, context)
    if ok:
        await notify_referral_reward(context, credit_referrer_if_eligible(user.id))
        await show_main_page(update, context, replace_previous=False)
    else:
        await show_force_page(update, context, replace_previous=False)


async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        await update.message.reply_text("⛔ Admins only.")
        return
    await show_admin_page(update, context, replace_previous=False)


async def reqcheck(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update):
        return
    reqs = load_join_requests()
    chats = list(reqs.get("by_chat", {}).keys())
    await update.message.reply_text(f"Recorded request chats: {chats or 'None'}")


# ---------------- Callbacks ----------------

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    data = query.data or ""
    user = query.from_user

    if data == "claim_verify":
        ok, missing = await check_all_channels_joined(user.id, context)
        if not ok:
            await query.answer(
                "❌ Pehle sab channels join karo!\nMissing: " + ", ".join(missing[:3]),
                show_alert=True,
            )
            return
        await query.answer("✅ Verified!")
        await notify_referral_reward(context, credit_referrer_if_eligible(user.id))
        await show_main_page(update, context, replace_previous=True)
        return

    # Claim korar pore channel chhere dile je kono button-e join page ferot ashbe
    if not is_admin(update):
        rec = load_users_db().get(str(user.id), {})
        if rec.get("claimed") and [s for s in load_slots() if s.get("url")]:
            ok_now, missing_now = await check_all_channels_joined(user.id, context)
            if not ok_now:
                await query.answer(
                    "❌ Pehle sab channels join karo!\nMissing: " + ", ".join(missing_now[:3]),
                    show_alert=True,
                )
                await show_force_page(update, context, replace_previous=True)
                return

    await query.answer()

    if data == "user:home":
        await show_main_page(update, context, replace_previous=True)
        return

    if data == "user:profile":
        rec = load_users_db().get(str(user.id), {})
        curr = load_config().get("currency", "₹")
        text = (
            "👤 𝐘𝐨𝐮𝐫 𝐏𝐫𝐨𝐟𝐢𝐥𝐞\n\n"
            f"Name: {user.full_name}\n"
            f"User ID: {user.id}\n"
            f"Balance: {curr}{float(rec.get('balance', 0.0)):.2f}\n"
            f"Total Refers: {int(rec.get('refer_count', 0))}\n"
            f"Total Withdrawn: {curr}{float(rec.get('total_withdrawn', 0.0)):.2f}"
        )
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="user:home")]])
        await render_page(update, context, text, kb, replace_previous=True)
        return

    if data == "user:refer":
        bot_user = await context.bot.get_me()
        cfg = load_config()
        curr = cfg.get("currency", "₹")
        ref_link = f"https://t.me/{bot_user.username}?start=ref_{user.id}"
        text = (
            "🎁 𝐑𝐞𝐟𝐞𝐫 & 𝐄𝐚𝐫𝐧\n\n"
            f"Per Refer Reward: {curr}{float(cfg.get('refer_reward', 5.0)):.2f}\n"
            f"Your Invite Link:\n{ref_link}"
        )
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="user:home")]])
        await render_page(update, context, text, kb, replace_previous=True)
        return

    if data == "user:withdraw":
        rec = load_users_db().get(str(user.id), {})
        cfg = load_config()
        curr = cfg.get("currency", "₹")
        bal = float(rec.get("balance", 0.0))
        min_wd = float(cfg.get("min_withdraw", 20.0))
        if bal < min_wd:
            # query.answer() আগেই একবার হয়ে গেছে; আবার answer করলে Telegram error দেয়, তাই পেজে দেখাই
            text = (
                f"❌ 𝐌𝐢𝐧𝐢𝐦𝐮𝐦 𝐰𝐢𝐭𝐡𝐝𝐫𝐚𝐰𝐚𝐥 {curr}{min_wd:.2f}\n\n"
                f"Aapka balance: {curr}{bal:.2f}\n"
                f"Withdraw karne ke liye aur {curr}{min_wd - bal:.2f} chahiye."
            )
            kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="user:home")]])
            await render_page(update, context, text, kb, replace_previous=True)
            return
        context.user_data["waiting_withdraw_amount"] = True
        text = (
            f"💸 𝐖𝐢𝐭𝐡𝐝𝐫𝐚𝐰𝐚𝐥 𝐑𝐞𝐪𝐮𝐞𝐬𝐭\n\n"
            f"Balance: {curr}{bal:.2f} | Min: {curr}{min_wd:.2f}\n"
            "Kitna amount withdraw karna hai, likhiye.\n/cancel se cancel kijiye."
        )
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="user:home")]])
        await render_page(update, context, text, kb, replace_previous=True)
        return

    if not is_admin(update):
        await query.answer("⛔ Admins only.", show_alert=True)
        return

    if data == "admin:back":
        await show_admin_page(update, context, replace_previous=True)
        return

    if data == "admin:colors":
        await render_page(
            update,
            context,
            "🎨 𝐁𝐮𝐭𝐭𝐨𝐧 𝐂𝐨𝐥𝐨𝐫𝐬 (each button has its own colour)\nTap to cycle:",
            colors_menu_keyboard(),
            replace_previous=True,
        )
        return

    if data.startswith("cycle_color:"):
        key = data.split(":", 1)[1]
        styles = load_button_styles()
        if key in styles:
            styles[key] = _next_in(COLOR_ORDER, styles.get(key, "default"))
            save_button_styles(styles)
        await render_page(
            update,
            context,
            "🎨 𝐁𝐮𝐭𝐭𝐨𝐧 𝐂𝐨𝐥𝐨𝐫𝐬 (each button has its own colour)\nTap to cycle:",
            colors_menu_keyboard(),
            replace_previous=True,
        )
        return

    if data == "admin:force_text":
        context.user_data["admin_input"] = "force_text"
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")]])
        await render_page(
            update, context,
            "📝 Send the new Force Join message.\nPlaceholders: {name}, {user_id}\n/cancel",
            kb, replace_previous=True,
        )
        return

    if data == "admin:claim_btn":
        await render_page(update, context, claim_menu_text(), claim_menu_keyboard(), replace_previous=True)
        return

    if data == "admin:claim_text":
        context.user_data["admin_input"] = "claim_text"
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:claim_btn")]])
        await render_page(
            update, context,
            f"✏️ Enter the new CLAIM button text (emoji allowed, max {MAX_CLAIM_TEXT} characters). /cancel",
            kb, replace_previous=True,
        )
        return

    if data == "admin:claim_cycle":
        styles = load_button_styles()
        styles["claim"] = _next_in(COLOR_ORDER, styles.get("claim", "green"))
        save_button_styles(styles)
        await render_page(update, context, claim_menu_text(), claim_menu_keyboard(), replace_previous=True)
        return

    if data == "admin:total_users":
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")]])
        await render_page(update, context, f"👥 Total Users: {len(load_users_db())}", kb, replace_previous=True)
        return

    if data == "admin:broadcast":
        context.user_data["waiting_for_broadcast"] = True
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")]])
        await render_page(update, context, "📢 Send the broadcast message. /cancel", kb, replace_previous=True)
        return

    if data == "admin:backup_now":
        if not is_admin(update):
            return
        await send_backup(context.bot, manual=True)
        await render_page(update, context, "✅ Backup sent and pinned in the backup chat.", admin_keyboard(), replace_previous=True)
        return

    if data == "admin:restore":
        if not is_admin(update):
            return
        context.user_data["waiting_restore"] = True
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")]])
        await render_page(update, context, "♻️ Send a backup .json file to restore. This replaces current data. /cancel", kb, replace_previous=True)
        return

    if data == "admin:set_backup_hours":
        if not is_admin(update):
            return
        context.user_data["admin_input"] = "backup_hours"
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")]])
        await render_page(update, context, "⏱ Enter the automatic backup interval in hours (e.g. 6). /cancel", kb, replace_previous=True)
        return

    if data == "admin:msgs":
        kb = InlineKeyboardMarkup([
            [mk_btn("🔔 Revoke Message", style_key="set_welcome", callback_data="admin:set_revoke_msg")],
            [mk_btn("🎁 Reward Message", style_key="set_welcome", callback_data="admin:set_reward_msg")],
            [mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")],
        ])
        await render_page(update, context, "📨 Konta message edit korbe?", kb, replace_previous=True)
        return

    if data in ("admin:set_revoke_msg", "admin:set_reward_msg"):
        key = "revoke_msg" if data.endswith("revoke_msg") else "reward_msg"
        context.user_data["admin_input"] = key
        hint = ("🔔 Enter the revoke message. Use {amount}. /cancel" if key == "revoke_msg"
                else "🎁 Enter the reward message. Use {amount}. To turn it off, send <code>off</code>. /cancel")
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:msgs")]])
        await render_page(update, context, hint, kb, replace_previous=True)
        return

    if data == "admin:set_refer":
        context.user_data["admin_input"] = "refer_reward"
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")]])
        await render_page(update, context, "💰 Enter the per-refer reward. /cancel", kb, replace_previous=True)
        return

    if data == "admin:set_min_wd":
        context.user_data["admin_input"] = "min_withdraw"
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")]])
        await render_page(update, context, "🏦 Enter the minimum withdrawal. /cancel", kb, replace_previous=True)
        return

    if data == "admin:set_updates":
        context.user_data["admin_input"] = "updates_url"
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")]])
        await render_page(update, context, "📣 Send the Updates Channel link. /cancel", kb, replace_previous=True)
        return

    if data == "admin:set_welcome_text":
        context.user_data["admin_input"] = "welcome_text"
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")]])
        await render_page(update, context, "✏️ Send the welcome text ({name}, {user_id}). /cancel", kb, replace_previous=True)
        return

    if data == "welcome_photo:set":
        context.user_data["waiting_for_welcome_photo"] = True
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")]])
        await render_page(update, context, "🖼 Send a welcome photo or video. /cancel", kb, replace_previous=True)
        return

    if data == "welcome_photo:remove":
        removed = remove_welcome_photo()
        msg = "✅ Welcome photo removed." if removed else "ℹ️ No photo is set."
        await render_page(update, context, msg, admin_keyboard(), replace_previous=True)
        return

    if data == "admin:slots":
        await show_slots_page(update, context, replace_previous=True)
        return

    if data == "slot:add":
        if len(load_slots()) >= MAX_SLOTS:
            await query.answer("Max 12 slots.", show_alert=True)
            return
        context.user_data["slot_setup"] = {"mode": "add", "index": None, "step": "name"}
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:slots")]])
        await render_page(update, context, "➕ Enter the exact name for this slot. /cancel", kb, replace_previous=True)
        return

    if data.startswith("slot:"):
        parts = data.split(":")
        if len(parts) == 3 and parts[2].isdigit():
            action, idx = parts[1], int(parts[2])
            slots = load_slots()
            if 0 <= idx < len(slots):
                if action == "remove":
                    slots.pop(idx)
                    save_slots(slots)
                    await show_slots_page(update, context, replace_previous=True)
                elif action == "color":
                    slots[idx]["color"] = _next_in(SLOT_COLOR_ORDER, slots[idx].get("color"))
                    save_slots(slots)
                    await show_slots_page(update, context, replace_previous=True)
                elif action == "edit":
                    context.user_data["slot_setup"] = {"mode": "edit", "index": idx, "step": "name"}
                    kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:slots")]])
                    await render_page(update, context, "✏️ Enter the new name for this slot. /cancel", kb, replace_previous=True)
                elif action == "view":
                    await show_slot_view(update, context, idx, replace_previous=True)
                elif action == "vcolor":
                    slots[idx]["color"] = _next_in(SLOT_COLOR_ORDER, slots[idx].get("color"))
                    save_slots(slots)
                    await show_slot_view(update, context, idx, replace_previous=True)
                elif action in ("name", "link", "chatid"):
                    context.user_data["slot_setup"] = {"mode": "field", "index": idx, "step": "field", "field": action}
                    prompts = {
                        "name": "✏️ Enter the new name for this slot (max 40 characters). /cancel",
                        "link": "🔗 Send the new channel link (https://t.me/...). /cancel",
                        "chatid": "🆔 Send the numeric chat_id (e.g. -1001234567890) or type `none` to clear. /cancel",
                    }
                    kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data=f"slot:view:{idx}")]])
                    await render_page(update, context, prompts[action], kb, replace_previous=True)
        return

    if data == "admin:withdrawals":
        wds = load_withdrawals()
        pending = [(wid, w) for wid, w in wds.items() if w.get("status") == "pending"]
        if not pending:
            kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")]])
            await render_page(update, context, "✅ No pending withdrawals.", kb, replace_previous=True)
            return
        curr = load_config().get("currency", "₹")
        rows = []
        lines = ["💸 𝐏𝐞𝐧𝐝𝐢𝐧𝐠 𝐖𝐢𝐭𝐡𝐝𝐫𝐚𝐰𝐚𝐥𝐬\n"]
        for wid, w in pending[:10]:
            lines.append(f"#{wid} | User: {w['user_id']} | {curr}{w['amount']:.2f}")
            rows.append([
                mk_btn(f"✅ Approve #{wid}", force_style="success", callback_data=f"wd:approve:{wid}"),
                mk_btn(f"❌ Reject #{wid}", force_style="danger", callback_data=f"wd:reject:{wid}"),
            ])
        rows.append([mk_btn("⬅️ Back", style_key="back", callback_data="admin:back")])
        await render_page(update, context, "\n".join(lines), InlineKeyboardMarkup(rows), replace_previous=True)
        return

    if data.startswith("wd:"):
        _, action, wid = data.split(":", 2)
        wds = load_withdrawals()
        w = wds.get(wid)
        if not w or w.get("status") != "pending":
            await query.answer("Already processed.", show_alert=True)
            return
        if action == "reject":
            w["status"] = "rejected"
            save_withdrawals(wds)
            db = load_users_db()
            uid = str(w["user_id"])
            if uid in db:
                db[uid]["balance"] = round(float(db[uid].get("balance", 0.0)) + float(w["amount"]), 2)
                save_users_db(db)
            try:
                await context.bot.send_message(chat_id=w["user_id"], text=f"❌ Withdrawal #{wid} reject ho gaya. Balance refund kar diya gaya hai.")
            except TelegramError:
                pass
            await render_page(update, context, f"❌ #{wid} rejected and refunded.", admin_keyboard(), replace_previous=True)
            return
        if action == "approve":
            context.user_data["pending_redeem_wd_id"] = wid
            kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:withdrawals")]])
            await render_page(update, context, f"🎟 Send the Redeem Code / Credentials for #{wid}. /cancel", kb, replace_previous=True)
            return

    if data == "admin:manage":
        if not is_owner(update):
            await query.answer("Owner only.", show_alert=True)
            return
        await render_page(update, context, "👑 Admin Management", admin_management_keyboard(), replace_previous=True)
    elif data == "admins:add" and is_owner(update):
        context.user_data["admin_management_action"] = "add"
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:manage")]])
        await render_page(update, context, "➕ Enter the numeric user ID. /cancel", kb, replace_previous=True)
    elif data == "admins:remove" and is_owner(update):
        context.user_data["admin_management_action"] = "remove"
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:manage")]])
        await render_page(update, context, "➖ Enter the numeric user ID. /cancel", kb, replace_previous=True)
    elif data == "admins:list" and is_owner(update):
        admins = sorted(load_admins())
        txt = f"👑 Owner: {ADMIN_CHAT_ID}\n" + ("\n".join(f"• {x}" for x in admins) if admins else "No extra admins.")
        kb = InlineKeyboardMarkup([[mk_btn("⬅️ Back", style_key="back", callback_data="admin:manage")]])
        await render_page(update, context, txt, kb, replace_previous=True)


# ---------------- Photo & Text ----------------

async def receive_welcome_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update) or not update.message:
        return
    if not context.user_data.get("waiting_for_welcome_photo"):
        return
    msg = update.message
    if msg.photo:
        save_welcome_media(msg.photo[-1].file_id, "photo")
    elif msg.video:
        save_welcome_media(msg.video.file_id, "video")
    else:
        return
    context.user_data.pop("waiting_for_welcome_photo", None)
    await render_page(update, context, "✅ Welcome media saved!", admin_keyboard(), replace_previous=False)


async def receive_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return
    text = update.message.text.strip()
    user = update.effective_user

    if context.user_data.get("waiting_withdraw_amount"):
        if text == "/cancel":
            context.user_data.pop("waiting_withdraw_amount", None)
            await show_main_page(update, context, replace_previous=False)
            return
        try:
            amt = float(text)
        except ValueError:
            await update.message.reply_text("❌ Sahi number likhiye.")
            return
        cfg = load_config()
        curr = cfg.get("currency", "₹")
        min_wd = float(cfg.get("min_withdraw", 20.0))
        db = load_users_db()
        rec = db.get(str(user.id), {})
        bal = float(rec.get("balance", 0.0))
        if amt < min_wd or amt > bal:
            await update.message.reply_text(f"❌ Amount {curr}{min_wd:.2f} se {curr}{bal:.2f} ke beech hona chahiye.")
            return
        rec["balance"] = round(bal - amt, 2)
        db[str(user.id)] = rec
        save_users_db(db)
        wds = load_withdrawals()
        wid = str(int(time.time() * 1000))[-6:]
        wds[wid] = {"user_id": user.id, "name": user.full_name, "amount": amt, "status": "pending"}
        save_withdrawals(wds)
        context.user_data.pop("waiting_withdraw_amount", None)
        await update.message.reply_text(f"✅ Withdrawal #{wid} submit ho gaya!")
        notif = f"💸 New Withdrawal #{wid}\nUser: {user.full_name} ({user.id})\nAmount: {curr}{amt:.2f}"
        for aid in ({ADMIN_CHAT_ID} | load_admins()):
            if aid:
                try:
                    await context.bot.send_message(chat_id=aid, text=notif)
                except TelegramError:
                    pass
        return

    if not is_admin(update):
        return

    pending_wd = context.user_data.get("pending_redeem_wd_id")
    if pending_wd:
        if text == "/cancel":
            context.user_data.pop("pending_redeem_wd_id", None)
            await show_admin_page(update, context, replace_previous=False)
            return
        wds = load_withdrawals()
        w = wds.get(pending_wd)
        if w:
            w["status"] = "approved"
            w["redeem_code"] = text
            save_withdrawals(wds)
            db = load_users_db()
            uid = str(w["user_id"])
            if uid in db:
                db[uid]["total_withdrawn"] = round(float(db[uid].get("total_withdrawn", 0.0)) + float(w["amount"]), 2)
                save_users_db(db)
            curr = load_config().get("currency", "₹")
            creds_msg = (
                "🎉 𝐖𝐢𝐭𝐡𝐝𝐫𝐚𝐰𝐚𝐥 𝐀𝐩𝐩𝐫𝐨𝐯𝐞𝐝!\n\n"
                f"🆔 Request ID: #{pending_wd}\n"
                f"💰 Amount: {curr}{float(w['amount']):.2f}\n"
                f"🎟 Redeem Code / Credentials:\n`{text}`"
            )
            try:
                await context.bot.send_message(chat_id=w["user_id"], text=creds_msg, parse_mode="Markdown")
            except TelegramError:
                await update.message.reply_text("⚠️ User ko DM nahi bheja ja saka.")
        context.user_data.pop("pending_redeem_wd_id", None)
        await render_page(update, context, f"✅ #{pending_wd} approved and credentials sent!", admin_keyboard(), replace_previous=False)
        return

    adm_in = context.user_data.get("admin_input")
    if adm_in:
        if text == "/cancel":
            context.user_data.pop("admin_input", None)
            if adm_in == "claim_text":
                await render_page(update, context, claim_menu_text(), claim_menu_keyboard(), replace_previous=False)
            else:
                await show_admin_page(update, context, replace_previous=False)
            return
        cfg = load_config()
        if adm_in in ("refer_reward", "min_withdraw"):
            try:
                cfg[adm_in] = float(text)
            except ValueError:
                await update.message.reply_text("❌ Enter a valid number.")
                return
        elif adm_in == "updates_url":
            if not valid_channel_link(text):
                await update.message.reply_text("❌ Send a valid https://t.me/... link.")
                return
            cfg["updates_url"] = text
        elif adm_in == "welcome_text":
            cfg["welcome_text"] = text
        elif adm_in in ("revoke_msg", "reward_msg"):
            if adm_in == "reward_msg" and text.lower() == "off":
                cfg[adm_in] = ""
            else:
                if adm_in == "revoke_msg" and not text.strip():
                    await update.message.reply_text("❌ An empty message cannot be saved.")
                    return
                try:
                    text.format(amount="1.00")
                except (KeyError, IndexError, ValueError):
                    await update.message.reply_text("❌ Use only the {amount} placeholder.")
                    return
                cfg[adm_in] = text
        elif adm_in == "backup_hours":
            try:
                hours = float(text)
                if hours <= 0:
                    raise ValueError
            except ValueError:
                await update.message.reply_text("❌ Enter a valid number of hours (e.g. 6).")
                return
            cfg["backup_hours"] = hours
        elif adm_in == "force_text":
            try:
                text.format(name="x", user_id=1)
            except (KeyError, IndexError, ValueError):
                await update.message.reply_text("❌ Use only the {name} and {user_id} placeholders.")
                return
            cfg["force_text"] = text
        elif adm_in == "claim_text":
            if not text or len(text) > MAX_CLAIM_TEXT:
                await update.message.reply_text(f"❌ Name must be 1 to {MAX_CLAIM_TEXT} characters.")
                return
            cfg["claim_text"] = text
        save_config(cfg)
        context.user_data.pop("admin_input", None)
        if adm_in == "claim_text":
            await render_page(update, context, "✅ CLAIM button text saved!\n\n" + claim_menu_text(), claim_menu_keyboard(), replace_previous=False)
        else:
            await render_page(update, context, "✅ Saved!", admin_keyboard(), replace_previous=False)
        return

    adm_act = context.user_data.get("admin_management_action")
    if adm_act and is_owner(update):
        if text == "/cancel":
            context.user_data.pop("admin_management_action", None)
            await show_admin_page(update, context, replace_previous=False)
            return
        if text.isdigit():
            target = int(text)
            admins = load_admins()
            if adm_act == "add":
                admins.add(target)
            elif adm_act == "remove":
                admins.discard(target)
            save_admins(admins)
            context.user_data.pop("admin_management_action", None)
            await render_page(update, context, "✅ Admin list updated!", admin_management_keyboard(), replace_previous=False)
        return

    if context.user_data.get("waiting_for_broadcast"):
        context.user_data.pop("waiting_for_broadcast", None)
        if text == "/cancel":
            await show_admin_page(update, context, replace_previous=False)
            return
        users = list(load_users_db().keys())
        sent = failed = 0
        status = await update.message.reply_text(f"📢 {len(users)} users ko broadcast ho raha hai...")
        for uid in users:
            try:
                await context.bot.send_message(chat_id=int(uid), text=text)
                sent += 1
                await asyncio.sleep(0.05)
            except TelegramError:
                failed += 1
        await status.edit_text(f"✅ Done! Sent: {sent}, Failed: {failed}")
        return

    slot_setup = context.user_data.get("slot_setup")
    if slot_setup:
        if text == "/cancel":
            context.user_data.pop("slot_setup", None)
            await show_slots_page(update, context, replace_previous=False)
            return
        if slot_setup.get("mode") == "field":
            idx = slot_setup["index"]
            field = slot_setup["field"]
            slots_now = load_slots()
            if not 0 <= idx < len(slots_now):
                context.user_data.pop("slot_setup", None)
                return
            if field == "name":
                if not text or len(text) > 40:
                    await update.message.reply_text("❌ Name 1 se 40 characters ke beech rakho.")
                    return
                slots_now[idx]["name"] = text
            elif field == "link":
                if not valid_channel_link(text):
                    await update.message.reply_text("❌ Invalid link.")
                    return
                slots_now[idx]["url"] = text
            elif field == "chatid":
                if text.lower() == "none":
                    slots_now[idx]["chat_id"] = None
                elif re.fullmatch(r"-?\d+", text):
                    slots_now[idx]["chat_id"] = int(text)
                else:
                    await update.message.reply_text("❌ Enter a numeric chat_id (e.g. -1001234567890) or type `none`.")
                    return
            save_slots(slots_now)
            context.user_data.pop("slot_setup", None)
            await update.message.reply_text("✅ Saved!")
            await show_slot_view(update, context, idx, replace_previous=False)
            return
        step = slot_setup["step"]
        if step == "name":
            if len(text) > 40:
                await update.message.reply_text("❌ Naam 40 characters ya usse kam rakho.")
                return
            slot_setup["name"] = text
            slot_setup["step"] = "url"
            await update.message.reply_text("🔗 Send the channel link (https://t.me/...). /cancel")
            return
        if step == "url":
            if not valid_channel_link(text):
                await update.message.reply_text("❌ Invalid link.")
                return
            slot_setup["url"] = text
            slot_setup["step"] = "chat_id"
            await update.message.reply_text("🆔 Send the numeric chat_id (e.g. -1001234567890) or type `skip`.")
            return
        if step == "chat_id":
            if text.lower() == "skip":
                cid = None
            elif re.fullmatch(r"-?\d+", text):
                cid = int(text)
            else:
                await update.message.reply_text("❌ Enter a numeric chat_id (e.g. -1001234567890) or type `skip`.")
                return
            slots = load_slots()
            color = None
            if slot_setup["mode"] == "edit" and 0 <= slot_setup["index"] < len(slots):
                color = slots[slot_setup["index"]].get("color")
            entry = {"name": slot_setup["name"], "url": slot_setup["url"], "chat_id": cid, "color": color}
            if slot_setup["mode"] == "add":
                slots.append(entry)
            else:
                slots[slot_setup["index"]] = entry
            save_slots(slots)
            context.user_data.pop("slot_setup", None)
            await update.message.reply_text(f"✅ Slot '{entry['name']}' saved!")
            await show_slots_page(update, context, replace_previous=False)
            return


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    for k in (
        "waiting_withdraw_amount",
        "pending_redeem_wd_id",
        "admin_input",
        "waiting_restore",
        "admin_management_action",
        "waiting_for_broadcast",
        "slot_setup",
        "waiting_for_welcome_photo",
    ):
        context.user_data.pop(k, None)
    if update.message:
        await update.message.reply_text("❎ Cancelled.")


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logging.getLogger(__name__).exception("Unhandled error", exc_info=context.error)


def start_health_server_thread() -> None:
    """Render-এর PORT-এ / আর /health থেকে 200 OK দেয়, যাতে cron-job.org ping করে bot জাগিয়ে রাখা যায়।"""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class _Health(BaseHTTPRequestHandler):
        def _ok(self) -> None:
            body = b"OK"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self) -> None:
            self._ok()

        def do_HEAD(self) -> None:
            self._ok()

        def log_message(self, *args) -> None:
            pass

    try:
        port = int((os.getenv("PORT") or "10000").strip())
        server = ThreadingHTTPServer(("0.0.0.0", port), _Health)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        logging.getLogger(__name__).info("Health server running on port %s", port)
    except Exception as exc:
        logging.getLogger(__name__).error("Health server failed to start: %s", exc)


# ---------------- Backup ----------------
BACKUP_FORMAT = "redeem-backup-v1"
BACKUP_FILES = [
    SLOTS_FILE, COLOR_FILE, USERS_FILE, ADMINS_FILE, WELCOME_PHOTO_FILE,
    CONFIG_FILE, JOIN_REQ_FILE, WITHDRAW_FILE,
]


def backup_chat_id() -> int:
    raw = (os.getenv("BACKUP_CHAT_ID") or "").strip()
    return int(raw) if raw.lstrip("-").isdigit() else ADMIN_CHAT_ID


def backup_hours() -> float:
    try:
        return max(0.1, float(load_config().get("backup_hours", 6) or 6))
    except (TypeError, ValueError):
        return 6.0


def make_backup_bytes() -> bytes:
    files = {}
    for p in BACKUP_FILES:
        if p.exists():
            try:
                files[p.name] = json.loads(p.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
    bundle = {
        "format": BACKUP_FORMAT,
        "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "files": files,
    }
    return json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8")


def restore_bundle_bytes(raw: bytes) -> tuple[bool, str]:
    try:
        bundle = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return False, "Invalid backup file."
    if not isinstance(bundle, dict) or bundle.get("format") != BACKUP_FORMAT or not isinstance(bundle.get("files"), dict):
        return False, "This is not a valid backup file."
    targets = {p.name: p for p in BACKUP_FILES}
    restored = 0
    for name, content in bundle["files"].items():
        p = targets.get(name)
        if p is None:
            continue
        _write_json(p, content)
        restored += 1
    return True, f"Restored {restored} data file(s) from backup."


async def send_backup(bot, manual: bool = False) -> None:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    buf = io.BytesIO(make_backup_bytes())
    buf.name = f"redeem_backup_{stamp}.json"
    chat = backup_chat_id()
    kind = "Manual" if manual else "Automatic"
    msg = await bot.send_document(chat_id=chat, document=buf, caption=f"💾 {kind} backup • {stamp}")
    try:
        await bot.pin_chat_message(chat_id=chat, message_id=msg.message_id, disable_notification=True)
    except TelegramError:
        pass


async def backup_loop(bot) -> None:
    while True:
        await asyncio.sleep(backup_hours() * 3600)
        try:
            await send_backup(bot)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logging.getLogger(__name__).error("Automatic backup failed: %s", exc)


async def restore_from_chat_on_boot(bot) -> None:
    if USERS_FILE.exists():
        return
    log = logging.getLogger(__name__)
    try:
        chat = await bot.get_chat(backup_chat_id())
        pm = chat.pinned_message
        if pm and pm.document:
            tg_file = await bot.get_file(pm.document.file_id)
            buf = io.BytesIO()
            await tg_file.download_to_memory(out=buf)
            ok, info = restore_bundle_bytes(buf.getvalue())
            log.info("Boot restore from pinned backup: %s %s", ok, info)
        else:
            log.info("No pinned backup found; starting with empty data.")
    except TelegramError as exc:
        log.error("Boot restore failed: %s", exc)


async def on_startup(app: Application) -> None:
    await restore_from_chat_on_boot(app.bot)
    app.bot_data["backup_task"] = asyncio.create_task(backup_loop(app.bot))


async def receive_backup_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update) or not update.message or not update.message.document:
        return
    if not context.user_data.get("waiting_restore"):
        return
    tg_file = await context.bot.get_file(update.message.document.file_id)
    buf = io.BytesIO()
    await tg_file.download_to_memory(out=buf)
    ok, info = restore_bundle_bytes(buf.getvalue())
    context.user_data.pop("waiting_restore", None)
    await render_page(update, context, ("✅ " if ok else "❌ ") + info, admin_keyboard(), replace_previous=False)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    request = HTTPXRequest(connection_pool_size=8, connect_timeout=30.0, read_timeout=30.0)
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .defaults(Defaults(parse_mode=None))
        .request(request)
        .post_init(on_startup)
        .build()
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin))
    app.add_handler(CommandHandler("reqcheck", reqcheck))
    app.add_handler(CommandHandler("diag", diag))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(ChatJoinRequestHandler(on_join_request))
    app.add_handler(ChatMemberHandler(on_chat_member_update, ChatMemberHandler.CHAT_MEMBER))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.PHOTO | filters.VIDEO, receive_welcome_photo))
    app.add_handler(MessageHandler(filters.Document.ALL, receive_backup_file))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, receive_text))
    app.add_error_handler(error_handler)
    start_health_server_thread()
    app.run_polling(
        poll_interval=1.0,
        timeout=30,
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False,
    )


if __name__ == "__main__":
    main()
