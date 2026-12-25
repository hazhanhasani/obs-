#!/usr/bin/env python3
"""Show private sender ID candidates from a dedicated, not-yet-enabled bot."""
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
from telegram_ingest import TelegramAPI, Retryable, ImportRejected


def private_sender_ids(updates):
    if not isinstance(updates, list):
        return []
    ids=set()
    for update in updates:
        if not isinstance(update,dict):
            continue
        message=update.get("message")
        if not isinstance(message,dict):
            continue
        sender,chat=message.get("from"),message.get("chat")
        if not isinstance(sender,dict) or not isinstance(chat,dict):
            continue
        ident=sender.get("id")
        if (type(ident) is int and 0<ident<2**52 and
            sender.get("is_bot") is False and chat.get("type")=="private" and
            type(chat.get("id")) is int and chat["id"]==ident):
            ids.add(ident)
    return sorted(ids)


def main():
    # Never accept credentials through CLI args or print an exception containing
    # a request URL. No offset is sent and the update contents are not printed.
    if not sys.stdin.isatty():
        print("Run interactively from a trusted VPS terminal.",file=sys.stderr)
        return 2
    try:
        token=getpass.getpass("Private BotFather token (hidden): ").strip()
        updates=TelegramAPI(token).call("getUpdates",limit=10,timeout=0,allowed_updates=["message"])
    except (ValueError,Retryable,ImportRejected,EOFError,KeyboardInterrupt):
        print("Unable to read Telegram updates. Verify the new dedicated bot and send /start privately.",file=sys.stderr)
        return 1
    ids=private_sender_ids(updates)
    if not ids:
        print("No private sender found. Send /start to the new bot and retry.")
        return 1
    print("Private sender ID candidates:",", ".join(map(str,ids)))
    if len(ids)!=1:
        print("Multiple senders found. Do not guess your ID; verify it independently.")
        return 1
    print("Use this ID only after confirming you were the sole sender to the new private bot.")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
