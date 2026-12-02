"""Turns data/emails.json into the 100 emails to send to Monica's simulated inboxes.

Prints a JSON list of {id, to, subject, body}. Each body starts with the header block
that assistant/gmail_inbox.py reads (Sender, Ref) and ends with any earlier thread
messages, so the email Sage reads back matches the original dataset entry.

    python scripts/make_gmail_drafts.py > drafts.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from assistant.gmail_inbox import SIMULATED  # noqa: E402

ADDRESS = {job: addr for addr, job in SIMULATED.items()}

# Sender domain -> which of Monica's jobs the email belongs to.
BOOK = ("harborlight-press.", "riverstonebooks.", "library.")
PODCAST = ("thrivingtogetherpod.", "podhost.", "guestmail.", "speakers.", "vendor.")


def mailbox(e: dict) -> str:
    domain = e["from_email"].split("@")[1]
    if domain.startswith(BOOK):
        return "book"
    if domain.startswith(PODCAST) or e["from_name"] == "A listener":
        return "podcast"
    if e["from_name"] == "Calendar":  # invite acceptances go where the meeting lives
        return "book" if "Priya" in e["subject"] else "thriveworks"
    return "thriveworks"  # clients, Thriveworks staff, insurance, CE, colleagues


def draft(e: dict) -> dict:
    body = f"Sender: {e['from_name']} <{e['from_email']}>\nRef: {e['id']}\n---\n{e['body']}\n"
    for h in e["history"]:
        body += f"\n--- Earlier message from {h['from']} ({h['date']}) ---\n{h['body']}\n"
    return {"id": e["id"], "to": ADDRESS[mailbox(e)], "subject": e["subject"], "body": body}


if __name__ == "__main__":
    emails = json.loads((Path(__file__).resolve().parent.parent / "data/emails.json").read_text())["emails"]
    json.dump([draft(e) for e in sorted(emails, key=lambda e: e["received_at"])], sys.stdout, indent=1)
