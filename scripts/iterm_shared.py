"""Shared iTerm2 utility functions used across plugin scripts."""

import os
import iterm2


def get_session_id() -> str:
    """Get the current session ID from the ITERM_SESSION_ID environment variable."""
    env = os.environ.get("ITERM_SESSION_ID", "")
    return env.split(":")[-1] if ":" in env else env


async def get_session(session_id: str = None) -> tuple[iterm2.App, iterm2.Session, iterm2.Tab, iterm2.Window]:
    """Get the current iTerm2 app, session, tab, and window for the given session ID."""
    sid = session_id or get_session_id()
    if not sid:
        return None, None, None, None
    connection = await iterm2.Connection.async_create()
    app = await iterm2.async_get_app(connection)
    for window in app.windows:
        for tab in window.tabs:
            for s in tab.sessions:
                if s.session_id == sid:
                    return app, s, tab, window
    return None, None, None, None
