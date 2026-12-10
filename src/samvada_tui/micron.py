"""Micron markup parser (the page format of NomadNet), independent of any front end.

parse(source) -> list[Line]. A front end turns lines and segments into its own widgets.
Supported: comments (#), headings (>, <), dividers (-), bold/italic/underline, foreground and
background colour, alignment, literal blocks, links and input fields (parsed; how they react is up to the front end).
Written from the public Micron description, no code taken from other projects."""
from __future__ import annotations
from dataclasses import dataclass, field, replace
from typing import Any


@dataclass(frozen=True)
class Style:
    fg: str | None = None        # "#rrggbb"
    bg: str | None = None
    bold: bool = False
    italic: bool = False
    underline: bool = False


@dataclass
class Link:
    label: str
    target: str                  # "hash:/page/path.mu", ":/page.mu" (same node) or "lxmf@hash"
    fields: list[str] = field(default_factory=list)


@dataclass
class Input:
    kind: str                    # "text" | "password" | "checkbox" | "radio"
    name: str
    value: str = ""
    label: str = ""
    width: int = 24
    checked: bool = False


@dataclass
class Seg:
    text: str = ""
    style: Style = Style()
    link: Link | None = None
    input: Input | None = None


@dataclass
class Line:
    kind: str = "text"           # text | heading | divider
    level: int = 0               # heading level (1..3), otherwise 0
    depth: int = 0               # section depth, indents the line
    align: str = "left"          # left | center | right
    segs: list[Seg] = field(default_factory=list)
    char: str = "─"              # divider character


def _color(code: str) -> str | None:
    """3 hex digits ('f80') -> '#ff8800'; 'g' + 2 digits is a grey level."""
    if len(code) == 3 and all(c in "0123456789abcdefABCDEF" for c in code):
        return "#" + "".join(c * 2 for c in code.lower())
    if len(code) == 3 and code[0] == "g" and code[1:].isdigit():
        v = min(99, int(code[1:])) * 255 // 99
        return "#%02x%02x%02x" % (v, v, v)
    return None


def _parse_link(body: str) -> Link:
    parts = body.split("`")
    if len(parts) == 1:
        return Link(parts[0], parts[0])
    label, target = parts[0], parts[1]
    fields = [f for f in parts[2].split("|") if f] if len(parts) > 2 and parts[2] else []
    return Link(label or target, target, fields)


def _parse_input(body: str) -> Input:
    """`<name`value>, `<!name`value> (password), `<?name|value|label> (checkbox), `<^name|value|label> (radio),
    optional width prefix as `<24|name`value>."""
    kind, rest = "text", body
    if rest[:1] == "!":
        kind, rest = "password", rest[1:]
    elif rest[:1] in ("?", "^"):
        kind = "checkbox" if rest[0] == "?" else "radio"
        rest = rest[1:]
        parts = rest.split("|")
        name = parts[0]
        value = parts[1] if len(parts) > 1 else "1"
        label = parts[2].rstrip("*") if len(parts) > 2 else ""
        return Input(kind, name, value, label, checked=len(parts) > 2 and parts[2].endswith("*"))
    width = 24
    if "|" in rest.split("`")[0]:
        w, rest = rest.split("|", 1)
        if w.isdigit():
            width = max(1, min(int(w), 200))
    name, _, value = rest.partition("`")
    return Input(kind, name, value, width=width)


def _parse_text(raw: str, style: Style) -> tuple[list[Seg], Style, str | None]:
    """One line of markup -> segments. Returns the style at the end of the line and an alignment change."""
    segs: list[Seg] = []
    buf: list[str] = []
    align: str | None = None

    def flush() -> None:
        if buf:
            segs.append(Seg("".join(buf), style))
            buf.clear()

    i, n = 0, len(raw)
    while i < n:
        ch = raw[i]
        if ch == "\\" and i + 1 < n:
            buf.append(raw[i + 1]); i += 2; continue
        if ch != "`":
            buf.append(ch); i += 1; continue
        i += 1
        if i >= n:
            break
        code = raw[i]
        if code == "`":                        # `` resets everything
            flush(); style = Style(); align = "left"; i += 1
        elif code == "!":
            flush(); style = replace(style, bold=not style.bold); i += 1
        elif code == "*":
            flush(); style = replace(style, italic=not style.italic); i += 1
        elif code == "_":
            flush(); style = replace(style, underline=not style.underline); i += 1
        elif code in "FB" and i + 1 < n:
            flush()
            if raw[i + 1] == "T":                       # `FTrrggbb: 24-bit colour
                six = raw[i + 2:i + 8]
                col = "#" + six.lower() if len(six) == 6 and all(c in "0123456789abcdefABCDEF" for c in six) else None
                i += 8 if col else 1
            else:
                col = _color(raw[i + 1:i + 4])
                i += 4 if col else 1
            style = replace(style, fg=col) if code == "F" else replace(style, bg=col)
        elif code in "fb":
            flush(); style = replace(style, fg=None) if code == "f" else replace(style, bg=None); i += 1
        elif code in "clra":
            flush(); align = {"c": "center", "l": "left", "r": "right", "a": "left"}[code]; i += 1
        elif code == "[":
            end = raw.find("]", i)
            if end == -1:
                buf.append("`["); i += 1; continue
            flush()
            link = _parse_link(raw[i + 1:end])
            segs.append(Seg(link.label, replace(style, underline=True), link=link))
            i = end + 1
        elif code == "<":
            end = raw.find(">", i)
            if end == -1:
                buf.append("`<"); i += 1; continue
            flush()
            inp = _parse_input(raw[i + 1:end])
            segs.append(Seg("", style, input=inp))
            i = end + 1
        else:
            buf.append("`" + code); i += 1
    flush()
    return segs, style, align


def parse(source: str) -> list[Line]:
    lines: list[Line] = []
    style, align, depth = Style(), "left", 0
    literal = False
    for raw in source.replace("\r\n", "\n").split("\n"):
        if raw.strip() == "`=":
            literal = not literal
            continue
        if literal:
            lines.append(Line("text", 0, depth, "left", [Seg(raw)]))
            continue
        if raw.startswith("#"):
            continue
        if raw.startswith("<"):
            depth = 0
            raw = raw[1:]
        if raw.startswith(">"):
            level = len(raw) - len(raw.lstrip(">"))
            depth = level
            text = raw[level:]
            segs, style, new_align = _parse_text(text, style)
            if new_align:
                align = new_align
            if segs:
                lines.append(Line("heading", min(level, 3), depth - 1, align, segs))
            continue
        if raw.startswith("-"):
            char = raw[1:2] or "─"
            lines.append(Line("divider", 0, depth, "left", [], char if char != "-" else "─"))
            continue
        segs, style, new_align = _parse_text(raw, style)
        if new_align:
            align = new_align
        lines.append(Line("text", 0, depth, align, segs))
    return lines


def plain(source: str) -> str:
    """Text without markup, for front ends that cannot style (and for tests)."""
    out = []
    for ln in parse(source):
        out.append("".join(s.text if not s.input else f"[{s.input.name}]" for s in ln.segs))
    return "\n".join(out)


# -- links -----------------------------------------------------------------------------------------
# What: turns a Micron link target into something a front end can act on (same rules as samvada-web's micron.js).
# Why: NomadNet pages link to other pages ("hash:/page/x.mu"), to the same node (":/page/x.mu"),
#      to a bare node hash (its index page) or to an LXMF conversation ("lxmf@hash").
# How: returns ("page", node, path) | ("lxmf", peer, "") | ("unsupported", target, "").
def _is_hash(h: str) -> bool:
    return len(h) == 32 and all(c in "0123456789abcdef" for c in h)


def resolve_link(target: str, current_node: str | None) -> tuple[str, str, str]:
    t = (target or "").strip()
    low = t.lower()
    if low.startswith("lxmf@"):
        return ("lxmf", low[5:], "") if _is_hash(low[5:]) else ("unsupported", t, "")
    if _is_hash(low):
        return "page", low, "/page/index.mu"
    i = t.find(":")
    if i < 0:
        return "unsupported", t, ""
    node = current_node if i == 0 else low[:i]
    path = t[i + 1:] or "/page/index.mu"
    if not node or not _is_hash(node):
        return "unsupported", t, ""
    if path.startswith("/file/"):       # a download (GET /api/v1/files/{node}), not a page
        return "file", node, path
    if not path.startswith("/page/"):
        return "unsupported", t, ""
    return "page", node, path


def link_request(link: Link, values: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """(fields, vars) a link sends along: listed field names ("*" = all fields) and fixed "key=value" variables."""
    fields: dict[str, str] = {}
    variables: dict[str, str] = {}
    for f in link.fields:
        if "=" in f and not f.startswith("="):
            k, v = f.split("=", 1)
            variables[k] = v
        elif f == "*":
            fields.update(values)
        elif f in values:
            fields[f] = values[f]
    return fields, variables
