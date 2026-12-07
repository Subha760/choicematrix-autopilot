"""Owner-only Telegram presentation, persistent controls and revision-bound editing."""
import json
import re
import time
from . import review

MENU_VERSION = 2
BUTTONS = {"📋 Status": "/status", "☀️ Afternoon post": "/afternoon", "🌙 Evening post": "/evening",
           "♻️ Recreate afternoon": "/recreate_afternoon", "♻️ Recreate evening": "/recreate_evening",
           "🩺 Health": "/health", "❓ Help": "/help", "🎬 Reels": "/reels"}
COMMANDS = [("status", "View today's posts"), ("afternoon", "Show afternoon post"),
            ("evening", "Show evening post"), ("recreate_afternoon", "Create a new afternoon version"),
            ("recreate_evening", "Create a new evening version"), ("health", "Check system and accounts"),
            ("help", "Show controls and help"), ("reels", "Hindi Reel status and controls")]


def normalize_command(text):
    text = BUTTONS.get(text, text)
    text = re.sub(r"^/([a-z_]+)(?:@[A-Za-z0-9_]+)?(?=\s|$)", r"\1", text, flags=re.I)
    aliases = {"afternoon": "preview afternoon", "evening": "preview evening",
               "recreate_afternoon": "recreate afternoon", "recreate_evening": "recreate evening"}
    return aliases.get(text.lower(), text)


def menu_keyboard():
    return {"keyboard": [["📋 Status", "☀️ Afternoon post", "🌙 Evening post"],
                         ["♻️ Recreate afternoon", "♻️ Recreate evening"], ["🎬 Reels", "🩺 Health", "❓ Help"]],
            "resize_keyboard": True, "is_persistent": True, "input_field_placeholder": "Choose a post or an action"}


def install_menu(app, *, force=False):
    store = app.state_store()
    previous = store.read("telegram_menu", {}).get("version")
    if not force and previous == MENU_VERSION:
        return
    owner = app.getenv("TG_APPROVER_ID", True)
    if not app.telegram("setMyCommands", {"scope": json.dumps({"type": "chat", "chat_id": owner}),
            "commands": json.dumps([{"command": name, "description": text} for name, text in COMMANDS])}):
        raise RuntimeError("Telegram did not accept the command menu")
    if not app.telegram("setChatMenuButton", {"chat_id": owner, "menu_button": json.dumps({"type": "commands"})}):
        raise RuntimeError("Telegram did not accept the menu button")
    if previous and not force:
        # Upgrade the command list quietly. The reply keyboard refreshes on the next owner reply.
        store.write("telegram_menu", {"version": MENU_VERSION})
        return
    sent = app.telegram("sendMessage", {"chat_id": owner,
        "text": "Your controls are ready below. Open a post to edit its caption, change music, switch its design or stop it.",
        "reply_markup": json.dumps(menu_keyboard(), ensure_ascii=False)})
    if not isinstance(sent, dict) or not sent.get("message_id"):
        raise RuntimeError("Telegram controls were not delivered")
    store.write("telegram_menu", {"version": MENU_VERSION})


def post_controls(entry, settings):
    button = lambda text, action: {"text": text, "callback_data": review.callback(action, entry)}
    first = [button("Stop post", "reject")] if settings.get("approval_required") is False else [
        button("Approve", "approve"), button("Reject", "reject")]
    return {"inline_keyboard": [first, [button("Edit caption", "caption"), button("Music", "music")],
            [button("Switch theme", "theme"), button("Recreate", "recreate")], [button("Status", "status")]]}


def caption_text(entry, settings):
    active = [p for p in entry["captions"] if p not in settings.get("paused_platforms", [])]
    chosen = next((p for p in ("ig", "fb", "threads") if p in active), next(iter(entry["captions"])))
    text = entry["captions"][chosen]
    slot = entry.get("slot") or ("evening" if "evening" in entry["date"] else "afternoon")
    schedule = f"{slot.title()} · {entry.get('publish_time_ist', '14:00')} IST"
    mode = "Scheduled automatically" if settings.get("approval_required") is False else "Ready for your approval"
    return f"{text}\n\n{schedule} · {mode}"


def edit_prompt(app, entry, settings, now):
    if not review.can_replace(entry) or app.post_is_stale(entry, settings, now):
        return "This post can no longer be edited. Open a current unpublished post."
    response = app.telegram("sendMessage", {"chat_id": app.getenv("TG_APPROVER_ID", True),
        "text": "Reply with your new caption. Music credits are added automatically.",
        "reply_markup": json.dumps({"force_reply": True, "input_field_placeholder": "Write your new caption"})})
    if not isinstance(response, dict) or not response.get("message_id"):
        raise RuntimeError("Caption reply prompt was not delivered")
    store = app.state_store()
    prompts = {key: value for key, value in store.read("telegram_prompts", {}).items()
               if value.get("expires", 0) > time.time()}
    prompts[str(response["message_id"])] = {"post": entry["date"], "revision": entry["revision"],
                                             "expires": time.time() + 1800}
    store.write("telegram_prompts", dict(list(prompts.items())[-20:]))
    return None


def apply_prompt_reply(app, message, posts, settings, now):
    key = str(message.get("reply_to_message", {}).get("message_id", ""))
    store = app.state_store()
    prompts = store.read("telegram_prompts", {})
    prompt = prompts.get(key)
    if prompt is None:
        return None
    entry = posts.get(prompt["post"])
    if (prompt.get("expires", 0) <= time.time() or not entry or entry["revision"] != prompt["revision"]
            or not review.can_replace(entry) or app.post_is_stale(entry, settings, now)):
        return "That edit belongs to an older post. Tap Edit caption under the latest post."
    from .drafts import edit_caption
    ok, result = edit_caption(app, posts, entry["date"], "post", message.get("text", ""), settings, now)
    if ok:
        prompts.pop(key, None)
        store.write("telegram_prompts", prompts)
    return result


def set_post_controls(app, entry, markup, view):
    store = app.state_store()
    views = store.read("telegram_control_views", {})
    key = str(entry["review_message_id"])
    if views.get(key) == view:
        return
    if not app.telegram("editMessageReplyMarkup", {"chat_id": app.getenv("TG_APPROVER_ID", True),
            "message_id": entry["review_message_id"], "reply_markup": json.dumps(markup)}):
        raise RuntimeError("Telegram did not update the post controls")
    views[key] = view
    store.write("telegram_control_views", dict(list(views.items())[-50:]))


def music_controls(app, entry):
    button = lambda text, action: {"text": text, "callback_data": review.callback(action, entry)}
    set_post_controls(app, entry, {"inline_keyboard": [
        [button("AI chooses music", "musicauto"), button("No music", "musicoff")], [button("Back", "controls")]]}, "music")
