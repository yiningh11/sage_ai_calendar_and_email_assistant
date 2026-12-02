"""Tests never touch the real state/cache folders or the real API."""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="assistant-test-")
os.environ["ASSISTANT_STATE_DIR"] = os.path.join(_tmp, "state")
os.environ["ASSISTANT_CACHE_DIR"] = os.path.join(_tmp, "cache")
os.environ.pop("ANTHROPIC_API_KEY", None)
# Tests read the simulated inbox, never a Gmail account exported in the developer's shell.
for _var in ("ASSISTANT_EMAIL_SOURCE", "GMAIL_ADDRESSES", "GMAIL_IMAP_USER", "GMAIL_IMAP_PASSWORD"):
    os.environ.pop(_var, None)
# Freeze the clock at the dataset's "now" so results don't depend on when the tests run.
os.environ["ASSISTANT_NOW"] = "dataset"
os.environ.pop("ASSISTANT_CLOCK_START", None)
