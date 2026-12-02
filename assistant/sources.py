"""The single source-color mapping. The website reads it from /api/sources; nothing else defines these colors."""
from __future__ import annotations

SOURCES: dict[str, dict] = {
    # Demo calendars
    "thriveworks": {"label": "Thriveworks", "color": "#2f7d74", "color_dark": "#276c63"},
    "book": {"label": "Book", "color": "#7a4fa3", "color_dark": "#79509e"},
    "podcast": {"label": "Podcast", "color": "#c0661b", "color_dark": "#95501d"},
    # Synthetic evaluation persona (fictional, neutral responsibility areas)
    "work": {"label": "Work", "color": "#2f7d74", "color_dark": "#276c63"},
    "writing": {"label": "Writing", "color": "#7a4fa3", "color_dark": "#79509e"},
    "community": {"label": "Community", "color": "#c0661b", "color_dark": "#95501d"},
    "email": {"label": "Email", "color": "#4b5563", "color_dark": "#9ca3af"},
}
DEMO_CALENDARS = ["thriveworks", "book", "podcast"]


def label(source_id: str) -> str:
    return SOURCES.get(source_id, {}).get("label", source_id)
