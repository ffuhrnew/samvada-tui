"""Turns Micron lines and declarative ui pages (dicts from the API) into Textual widgets."""
from __future__ import annotations
from typing import Any, Callable

from rich.style import Style as RStyle
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.message import Message
from textual.widgets import Button, Checkbox, DataTable, Input, Label, Static

from . import micron


def micron_line_text(line: micron.Line, register: Callable[[micron.Link], int] | None = None) -> Text:
    """Rich text for one Micron line. `register` gives each link an id; a click then calls app.follow_link(id)."""
    text = Text(no_wrap=False)
    for seg in line.segs:
        style = RStyle(color=seg.style.fg, bgcolor=seg.style.bg, bold=seg.style.bold,
                       italic=seg.style.italic, underline=seg.style.underline)
        if seg.link:
            action = f"app.follow_link({register(seg.link)})" if register else f"app.open_link({seg.link.target!r})"
            style = style + RStyle(underline=True, color=seg.style.fg or "bright_cyan", meta={"@click": action})
            text.append(seg.text, style)
        elif seg.input:
            i = seg.input
            shown = f"[{'x' if i.checked else ' '}] {i.label}" if i.kind in ("checkbox", "radio") \
                else "[" + (i.value or i.name).ljust(min(i.width, 30), "_") + "]"
            text.append(shown, style + RStyle(dim=True))
        else:
            text.append(seg.text, style)
    return text


class MicronView(Vertical):
    """One Static per line, so alignment, headings and dividers can differ line by line."""

    def __init__(self, source: str, **kw: Any) -> None:
        super().__init__(**kw)
        self.source = source

    def compose(self) -> ComposeResult:
        register = getattr(self.app, "register_link", None)    # the app keeps the links, clicks come back to it
        for line in micron.parse(self.source):
            if line.kind == "divider":
                widget = Static(line.char * 200, classes="mc-divider")
                widget.styles.height = 1
            else:
                text = micron_line_text(line, register)
                if line.kind == "heading":
                    text.stylize(RStyle(bold=True))
                widget = Static(text if text.plain else Text(" "), classes=f"mc-line mc-h{line.level}")
                widget.styles.text_align = line.align
            if line.depth:
                widget.styles.margin = (0, 0, 0, line.depth * 2)
            yield widget


class FormView(Vertical):
    class Submitted(Message):
        def __init__(self, action: str, values: dict[str, Any]) -> None:
            super().__init__()
            self.action, self.values = action, values

    def __init__(self, node: dict, **kw: Any) -> None:
        super().__init__(**kw)
        self.node = node

    def compose(self) -> ComposeResult:
        for i, f in enumerate(self.node.get("fields", [])):
            kind = f.get("kind", "text")
            if kind == "checkbox":
                yield Checkbox(f.get("label") or f["name"], id=f"f{i}", classes="pf")
            else:
                yield Label(f.get("label") or f["name"])
                yield Input(id=f"f{i}", classes="pf", type="number" if kind == "number" else "text")
        yield Button(self.node.get("submit", "Send"), variant="primary", id="submit")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        values: dict[str, Any] = {}
        for i, f in enumerate(self.node.get("fields", [])):
            w = self.query_one(f"#f{i}")
            if isinstance(w, Checkbox):
                values[f["name"]] = w.value
            else:
                v = w.value
                if f.get("kind") == "number" and v.strip():
                    try:
                        v = float(v) if "." in v else int(v)
                    except ValueError:
                        pass
                values[f["name"]] = v
        self.post_message(self.Submitted(self.node.get("action", ""), values))


def build_page(page: dict) -> list:
    """Widgets for the children of a page dict."""
    out: list = []
    for node in page.get("children", []):
        t = node.get("type")
        if t == "heading":
            out.append(Static(Text(node.get("text", ""), style="bold"), classes="pg-heading"))
        elif t == "text":
            out.append(Static(Text(node.get("text", "")), classes="pg-text"))
        elif t == "micron":
            out.append(MicronView(node.get("source", ""), classes="pg-micron"))
        elif t == "table":
            table = DataTable(show_cursor=False, classes="pg-table")
            table.add_columns(*[str(c) for c in node.get("columns", [])])
            for row in node.get("rows", []):
                table.add_row(*[str(c) for c in row])
            table.styles.height = min(len(node.get("rows", [])) + 2, 20)
            out.append(table)
        elif t == "form":
            out.append(FormView(node, classes="pg-form"))
        else:
            out.append(Static(Text(f"(unknown element: {t})", style="dim")))
    return out
