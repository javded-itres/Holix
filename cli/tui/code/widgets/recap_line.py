"""Footnote above the prompt: Recap — what this session already did."""

from __future__ import annotations

from textual.widgets import Static

from cli.tui.shared.text_escape import escape_for_markup


class CodeRecapLine(Static):
    """Hidden until a recap sentence exists. Not a chat message."""

    def __init__(self, **kwargs) -> None:
        kwargs.setdefault("id", "recap-line")
        super().__init__("", **kwargs)
        self.display = False

    def set_recap(self, text: str) -> None:
        body = " ".join((text or "").split())
        if not body:
            self.update("")
            self.display = False
            self.remove_class("visible")
            return
        self.update(f"[dim]Recap —[/dim] {escape_for_markup(body)}")
        self.display = True
        self.add_class("visible")
