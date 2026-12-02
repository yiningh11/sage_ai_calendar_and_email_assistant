"""Reads Monica's inboxes from Gmail over IMAP.

By default these are her three simulated addresses @jerem.it.com, which forward to
one Gmail account. GMAIL_ADDRESSES replaces them with your own, e.g.
"you@gmail.com=thriveworks" or "a@x.com=book,b@x.com=podcast". This module only ever
asks Gmail for messages addressed to those addresses, opens the mailbox read-only,
and drops anything whose To/Cc header doesn't name one of them.

Each simulated email starts with a short header block that says who the sender is
(Gmail drafts all come from the same account):

    Sender: Quinn <quinn.hargrove2@example.net>
    Ref: e100
    ---
    <body>

The block is removed before the email reaches the website or the AI model. It is honored
only when the message's From address is the connected account (GMAIL_IMAP_USER) itself;
otherwise anyone who emails these addresses could pose as a different sender or dataset email.
"""
from __future__ import annotations

import email
import html
import imaplib
import os
import re
from email.header import decode_header, make_header
from email.message import Message
from email.utils import getaddresses, parseaddr, parsedate_to_datetime

from .calendar_merge import TZ

SIMULATED = {
    "monica.thriveworks@jerem.it.com": "thriveworks",
    "monica.book@jerem.it.com": "book",
    "monica.podcast@jerem.it.com": "podcast",
}
MAILBOXES = {addr.strip().lower(): job.strip()
             for addr, job in (pair.split("=") for pair in os.environ.get("GMAIL_ADDRESSES", "").split(",") if pair)
             } or SIMULATED
HOST = os.environ.get("GMAIL_IMAP_HOST", "imap.gmail.com")
MAX_EMAILS = 200  # newest first; a real inbox can hold tens of thousands

_SENDER = re.compile(r"^Sender:\s*(.+)$", re.M)
_REF = re.compile(r"^Ref:\s*(\S+)$", re.M)
_EARLIER = re.compile(r"^--- Earlier message from (.+?) \((.+?)\) ---$", re.M)


def _text(value: str | None) -> str:
    return str(make_header(decode_header(value))) if value else ""


def _part(msg: Message, kind: str) -> str | None:
    part = next((p for p in msg.walk() if p.get_content_type() == kind), None)
    if part is None:
        return None
    raw = part.get_payload(decode=True) or b""
    return raw.decode(part.get_content_charset() or "utf-8", errors="replace").replace("\r\n", "\n")


def _plain_body(msg: Message) -> str:
    """Body text with the sender's line breaks. Gmail re-wraps the text/plain part at
    ~78 characters when sending, so the HTML part is used when there is one."""
    page = _part(msg, "text/html")
    if page is None:
        return _part(msg, "text/plain") or ""
    page = re.sub(r"\n", "", page)
    page = re.sub(r"<(style|script)\b.*?</\1>", "", page, flags=re.I | re.S)
    page = re.sub(r"<br\s*/?>|</div>|</p>", "\n", page, flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", "", page))


def _monica_address(msg: Message) -> str | None:
    """The first of Monica's addresses in To/Cc, or None if the message isn't for her."""
    for _, addr in getaddresses(msg.get_all("To", []) + msg.get_all("Cc", [])):
        if addr.lower() in MAILBOXES:
            return addr.lower()
    return None


def _sent_by_account(msg: Message) -> bool:
    account = os.environ.get("GMAIL_IMAP_USER", "").strip().lower()
    return bool(account) and parseaddr(_text(msg["From"]))[1].lower() == account


def parse_message(raw: bytes, uid: str) -> dict | None:
    """One Gmail message -> the same shape as an entry in data/emails.json (plus `mailbox`)."""
    msg = email.message_from_bytes(raw)
    to = _monica_address(msg)
    if to is None:
        return None
    text = _plain_body(msg).strip()

    head, sep, rest = text.partition("\n---\n")
    if sep and _SENDER.search(head) and _sent_by_account(msg):
        sender = _SENDER.search(head).group(1)
        ref = _REF.search(head)
        text = rest
    else:  # a live email sent without the header block
        sender, ref = _text(msg["From"]), None
    name, addr = parseaddr(sender)

    # Earlier messages in the thread are appended after the body.
    parts = _EARLIER.split(text)
    body = parts[0].strip()
    history = [{"from": parts[i], "date": parts[i + 1], "body": parts[i + 2].strip()}
               for i in range(1, len(parts) - 2, 3)]

    return {
        "id": ref.group(1) if ref else f"g{uid}",
        "from_name": name or addr,
        "from_email": addr,
        "to": to,
        "mailbox": MAILBOXES[to],
        "subject": _text(msg["Subject"]),
        "received_at": parsedate_to_datetime(msg["Date"]).astimezone(TZ).isoformat(),
        "body": body,
        "history": history,
        "message_id": msg["Message-ID"],
    }


def _all_mail(conn: imaplib.IMAP4) -> str:
    """Gmail's All Mail folder (its name depends on the account's language)."""
    _, folders = conn.list()
    for line in folders:
        line = line.decode()
        if "\\All" in line:
            return line.rsplit(' "/" ', 1)[1]
    raise RuntimeError("Gmail's All Mail folder is not visible over IMAP")


def fetch() -> list[dict]:
    """The newest MAX_EMAILS emails sent to MAILBOXES, newest first.

    Searches All Mail rather than the inbox: Gmail keeps only the Sent copy when a
    message you sent comes back to you through forwarding.
    """
    user, password = os.environ["GMAIL_IMAP_USER"], os.environ["GMAIL_IMAP_PASSWORD"]
    with imaplib.IMAP4_SSL(HOST, timeout=30) as conn:
        conn.login(user, password)
        conn.select(_all_mail(conn), readonly=True)
        uids: set[bytes] = set()
        for addr in MAILBOXES:
            _, data = conn.uid("SEARCH", "X-GM-RAW", f'"to:{addr} -in:drafts"')
            uids.update(data[0].split())
        if not uids:
            return []
        # One request for every message (one per message took minutes). PEEK: never marks mail as read.
        newest = sorted(uids, key=int)[-MAX_EMAILS:]
        _, data = conn.uid("FETCH", b",".join(newest), "(BODY.PEEK[])")
    out, seen = [], set()
    for item in data:
        if not isinstance(item, tuple):
            continue  # the b")" that closes each message
        uid = re.search(rb"UID (\d+)", item[0]).group(1).decode()
        try:
            e = parse_message(item[1], uid)
        except (TypeError, ValueError) as err:  # e.g. a missing or malformed Date header
            print(f"Skipping Gmail message {uid}: {type(err).__name__}")
            continue
        # The same email can show up twice (sent copy + forwarded copy, or sent again).
        if e and not {e["id"], e["message_id"]} & seen:
            seen |= {e["id"], e["message_id"]}
            out.append(e)
    return sorted(out, key=lambda e: e["received_at"], reverse=True)
