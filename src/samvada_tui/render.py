"""Turns Micron lines and declarative ui pages (dicts from the API) into Textual widgets."""
from __future__ import annotations
from typing import Any, Callable

from rich.style import Style as RStyle
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.message import Message
from textual.widgets import Button, Checkbox, DataTable, Input, Label, Select, Static, TextArea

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


def progress_text(value: float | None, label: str, width: int = 30) -> Text:
    """A text progress bar: `label [██████░░░░] 60 %`; `value` None means unknown progress (no percentage)."""
    if value is None:
        return Text(f"{label} [{'░' * width}] …".strip())
    done = round(min(1.0, max(0.0, float(value))) * width)
    return Text(f"{label} [{'█' * done}{'░' * (width - done)}] {round(min(1.0, max(0.0, float(value))) * 100)} %".strip())


class ActionButton(Button):
    """A `button` node of a plugin page: runs the plugin action with fixed values, like a form without fields."""

    def __init__(self, node: dict, **kw: Any) -> None:
        super().__init__(str(node.get("label") or node.get("action", "")), **kw)
        self.node = node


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
            default = f.get("default")
            if kind == "checkbox":
                yield Checkbox(f.get("label") or f["name"], value=bool(default), id=f"f{i}", classes="pf")
                if f.get("help"):
                    yield Static(Text(f["help"], style="dim"))
                continue
            yield Label(f.get("label") or f["name"])
            if kind == "select":
                # options arrive as [{"value", "label"}]; plain strings are accepted too
                opts = [((o.get("label", o.get("value")), o.get("value")) if isinstance(o, dict) else (str(o), o))
                        for o in f.get("options", [])]
                opts = [(str(label), value) for label, value in opts]
                values = [v for _, v in opts]
                yield Select(opts, allow_blank=not opts, value=default if default in values else (values[0] if values else Select.BLANK),
                             id=f"f{i}", classes="pf")
            elif kind == "multiline":
                yield TextArea("" if default is None else str(default), id=f"f{i}", classes="pf pf-multi")
            else:
                yield Input("" if default is None else str(default), id=f"f{i}", classes="pf",
                            type="number" if kind == "number" else "text", password=kind == "password")
            if f.get("help"):
                yield Static(Text(f["help"], style="dim"))
        yield Button(self.node.get("submit", "Send"), variant="primary", id="submit")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        values: dict[str, Any] = {}
        for i, f in enumerate(self.node.get("fields", [])):
            w = self.query_one(f"#f{i}")
            if isinstance(w, Checkbox):
                values[f["name"]] = w.value
            elif isinstance(w, Select):
                values[f["name"]] = "" if w.value is Select.BLANK else w.value
            elif isinstance(w, TextArea):
                values[f["name"]] = w.text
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
        elif t == "keyvalue":
            rows = node.get("items", [])
            width = max((len(str(it.get("key", ""))) for it in rows), default=0)
            body = Text()
            for it in rows:
                body.append(str(it.get("key", "")).ljust(width) + "  ", style="dim")
                body.append(str(it.get("value", "")) + "\n")
            body.rstrip()
            out.append(Static(body, classes="pg-text"))
        elif t == "bullets":
            out.append(Static(Text("\n".join("• " + str(x) for x in node.get("items", []))), classes="pg-text"))
        elif t == "progress":
            out.append(Static(progress_text(node.get("value"), str(node.get("label", ""))), classes="pg-text"))
        elif t == "divider":
            out.append(Static("─" * 200, classes="mc-divider"))
        elif t == "button":
            out.append(ActionButton(node, classes="pg-button"))
        elif t == "form":
            out.append(FormView(node, classes="pg-form"))
        else:
            out.append(Static(Text(f"(unknown element: {t})", style="dim")))
    return out
