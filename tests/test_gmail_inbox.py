"""The Gmail reader only accepts mail for Monica's three addresses, and an email
sent through Gmail reads back exactly like the dataset entry it came from."""
import html
import json
import sys
import textwrap
from email.message import EmailMessage
from pathlib import Path

import pytest

from assistant import data_store
from assistant.gmail_inbox import MAILBOXES, parse_message

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from make_gmail_drafts import draft  # noqa: E402

ACCOUNT = "shawn0104lin@gmail.com"  # the Gmail account that sends the simulated drafts


@pytest.fixture(autouse=True)
def _connected_account(monkeypatch):
    monkeypatch.setenv("GMAIL_IMAP_USER", ACCOUNT)


def _raw(to: str, subject: str, body: str, sender: str = "Shawn <shawn0104lin@gmail.com>") -> bytes:
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender, to, subject
    m["Date"], m["Message-ID"] = "Tue, 01 Dec 2026 10:00:00 -0500", f"<{subject}@mail.gmail.com>"
    m.set_content(body)
    return m.as_bytes()


def test_every_dataset_email_round_trips():
    for e in data_store.emails():
        d = draft(e)
        got = parse_message(_raw(d["to"], d["subject"], d["body"]), "1")
        assert got["to"] in MAILBOXES
        for key in ("id", "from_name", "from_email", "subject", "body", "history"):
            assert got[key] == e[key], (e["id"], key)


def test_gmail_rewrapped_plain_text_is_ignored_in_favour_of_html():
    """Gmail sends a text/plain part hard-wrapped at ~78 characters plus an HTML part.
    Every dataset email must still read back exactly."""
    for e in data_store.emails():
        d = draft(e)
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = f"Shawn <{ACCOUNT}>", d["to"], d["subject"]
        m["Date"], m["Message-ID"] = "Tue, 01 Dec 2026 18:10:53 -0500", f"<{e['id']}@mail.gmail.com>"
        m.set_content("\n".join(textwrap.fill(line, 78) for line in d["body"].split("\n")))
        page = html.escape(d["body"]).replace("\n", "<br>")
        m.add_alternative(f'<div dir="ltr"><div><div dir="auto">{page}</div></div></div>', subtype="html")
        got = parse_message(m.as_bytes(), "1")
        assert (got["body"], got["history"]) == (e["body"], e["history"]), e["id"]


def test_drafts_spread_over_all_three_inboxes():
    jobs = {MAILBOXES[draft(e)["to"]] for e in data_store.emails()}
    assert jobs == {"thriveworks", "book", "podcast"}


def test_mail_not_addressed_to_monica_is_ignored():
    assert parse_message(_raw("someone@jerem.it.com", "hi", "hello"), "1") is None
    assert parse_message(_raw("shawn0104lin@gmail.com", "hi", "hello"), "1") is None


def test_live_email_without_header_block_uses_real_sender():
    got = parse_message(_raw("Monica <Monica.Book@jerem.it.com>", "Hello", "Quick question",
                             sender="Ava Lin <ava@example.org>"), "42")
    assert (got["id"], got["from_name"], got["from_email"], got["mailbox"]) == ("g42", "Ava Lin", "ava@example.org", "book")
    assert got["received_at"] == "2026-12-01T10:00:00-05:00"


def test_outside_sender_cannot_use_the_header_block_to_pose_as_someone_else():
    spoof = "Sender: Billing <billing@insurer.example>\nRef: e001\n---\nPlease send your member ID."
    got = parse_message(_raw("monica.book@jerem.it.com", "Urgent", spoof, sender="Mallory <mallory@example.net>"), "8")
    assert (got["id"], got["from_email"]) == ("g8", "mallory@example.net")
    assert got["body"].startswith("Sender: Billing")  # shown as-is, so the reader can see the attempt


def test_one_unreadable_message_does_not_drop_the_rest(monkeypatch):
    from assistant import gmail_inbox

    good = _raw("monica.book@jerem.it.com", "Fine", "Hello", sender="Ava <ava@example.org>")
    bad = good.replace(b"Date: Tue, 01 Dec 2026 10:00:00 -0500\n", b"")

    class FakeIMAP:
        def __init__(self, host, timeout): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def login(self, user, password): pass
        def list(self): return "OK", [b'(\\All) "/" "[Gmail]/All Mail"']
        def select(self, folder, readonly): pass
        def uid(self, cmd, *args):
            if cmd == "SEARCH":
                return "OK", [b"1 2"]
            return "OK", [(b"1 (UID 1 BODY[] {9}", bad), b")", (b"2 (UID 2 BODY[] {9}", good), b")"]

    monkeypatch.setenv("GMAIL_IMAP_PASSWORD", "p")
    monkeypatch.setattr(gmail_inbox.imaplib, "IMAP4_SSL", FakeIMAP)
    assert [m["id"] for m in gmail_inbox.fetch()] == ["g2"]


def test_fetch_reads_all_messages_in_one_request(monkeypatch):
    """Searches only Monica's three addresses, read-only, and downloads every match in one FETCH."""
    from assistant import gmail_inbox

    e = data_store.email("e047")
    raw = {b"7": _raw(draft(e)["to"], e["subject"], draft(e)["body"]),
           b"9": _raw("monica.podcast@jerem.it.com", "Live one", "Hi there", sender="Ava <ava@example.org>")}
    calls = []

    class FakeIMAP:
        def __init__(self, host, timeout):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *a):
            pass
        def login(self, user, password):
            pass
        def list(self):
            return "OK", [b'(\\HasNoChildren \\All) "/" "[Gmail]/All Mail"']
        def select(self, folder, readonly):
            calls.append(("select", folder, readonly))
        def uid(self, cmd, *args):
            calls.append((cmd, *args))
            if cmd == "SEARCH":
                return "OK", [b"7" if "book" in args[1] else b"9" if "podcast" in args[1] else b""]
            return "OK", [item for uid in args[0].split(b",")
                          for item in ((b"1 (UID " + uid + b" BODY[] {9}", raw[uid]), b")")]

    monkeypatch.setenv("GMAIL_IMAP_USER", ACCOUNT)
    monkeypatch.setenv("GMAIL_IMAP_PASSWORD", "p")
    monkeypatch.setattr(gmail_inbox.imaplib, "IMAP4_SSL", FakeIMAP)
    got = {m["id"]: m for m in gmail_inbox.fetch()}

    assert set(got) == {"e047", "g9"} and got["e047"]["body"] == e["body"]
    assert ("select", '"[Gmail]/All Mail"', True) in calls
    searches = [c[2] for c in calls if c[0] == "SEARCH"]
    assert sorted(searches) == sorted(f'"to:{a} -in:drafts"' for a in MAILBOXES)
    assert [c for c in calls if c[0] == "FETCH"] == [("FETCH", b"7,9", "(BODY.PEEK[])")]

    # A real inbox can be huge: only the newest MAX_EMAILS are downloaded.
    calls.clear()
    monkeypatch.setattr(gmail_inbox, "MAX_EMAILS", 1)
    assert [m["id"] for m in gmail_inbox.fetch()] == ["g9"]
    assert [c for c in calls if c[0] == "FETCH"] == [("FETCH", b"9", "(BODY.PEEK[])")]


def test_gmail_addresses_replaces_the_simulated_ones(monkeypatch):
    """Someone else (e.g. Monica) connects their own address instead of the @jerem.it.com ones."""
    import importlib
    from assistant import gmail_inbox

    monkeypatch.setenv("GMAIL_ADDRESSES", " Monica.Test@gmail.com=thriveworks, pod@example.org=podcast")
    try:
        g = importlib.reload(gmail_inbox)
        assert g.MAILBOXES == {"monica.test@gmail.com": "thriveworks", "pod@example.org": "podcast"}
        got = g.parse_message(_raw("monica.test@gmail.com", "Hi", "Real mail", sender="Ava <ava@example.org>"), "5")
        assert (got["from_name"], got["mailbox"], got["body"]) == ("Ava", "thriveworks", "Real mail")
        assert g.parse_message(_raw("monica.book@jerem.it.com", "Hi", "x"), "6") is None
    finally:
        monkeypatch.delenv("GMAIL_ADDRESSES")
        importlib.reload(gmail_inbox)


def test_newsletter_css_is_not_shown_as_text():
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "News <news@example.org>", "monica.book@jerem.it.com", "News"
    m["Date"], m["Message-ID"] = "Tue, 01 Dec 2026 10:00:00 -0500", "<news@example.org>"
    m.set_content("Hello")
    m.add_alternative("<html><head><style>p { color: red; }</style></head><body><p>Hello</p></body></html>",
                      subtype="html")
    assert parse_message(m.as_bytes(), "1")["body"] == "Hello"


def test_drafts_script_output_is_valid_json(capsys):
    import runpy
    runpy.run_path(str(Path(__file__).resolve().parent.parent / "scripts/make_gmail_drafts.py"), run_name="__main__")
    drafts = json.loads(capsys.readouterr().out)
    assert len(drafts) == 100 and len({d["id"] for d in drafts}) == 100
