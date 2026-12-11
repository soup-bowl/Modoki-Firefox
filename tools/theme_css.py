"""Minimal reader for the theme's CSS: follows @imports from userChrome.css and
pulls out the selectors and custom properties each rule uses.

Standard library only. It is not a full CSS parser: it tracks just enough
(comments, strings, brackets, nesting) to find rule selectors and declarations.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHROME = ROOT / "IE6" / "chrome"

# Pseudo-classes whose argument is itself a selector list.
SELECTOR_ARG_PSEUDOS = {"not", "is", "where", "has", "-moz-any", "host", "host-context", "state"}


@dataclass
class Rule:
    file: str
    line: int
    selector: str           # as written (nested rules: the inner selector only)
    ids: set[str] = field(default_factory=set)
    classes: set[str] = field(default_factory=set)
    tags: set[str] = field(default_factory=set)
    attrs: set[str] = field(default_factory=set)
    parts: set[str] = field(default_factory=set)


@dataclass
class Sheet:
    path: Path
    rules: list[Rule] = field(default_factory=list)
    imports: list[tuple[int, str]] = field(default_factory=list)
    vars_used: dict[str, list[int]] = field(default_factory=dict)
    vars_defined: set[str] = field(default_factory=set)
    vars_with_fallback: set[str] = field(default_factory=set)
    problems: list[tuple[int, str]] = field(default_factory=list)


def _strip_comments(text: str) -> str:
    # Keep newlines so line numbers survive.
    return re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)


def parse_sheet(path: Path) -> Sheet:
    text = _strip_comments(path.read_text(encoding="utf-8", errors="replace"))
    sheet = Sheet(path)
    rel = str(path.relative_to(ROOT))
    buf, buf_line = [], 1
    line, paren, quote = 1, 0, None
    stack: list[str] = []   # "rule" | "at" for each open brace

    def flush_decl(chunk: str, at_line: int):
        chunk = chunk.strip()
        if not chunk:
            return
        if chunk.startswith("@import"):
            m = re.search(r"""@import\s+(?:url\()?\s*["']?([^"')\s]+)""", chunk)
            if m:
                sheet.imports.append((at_line, m.group(1)))
            return
        if chunk.startswith("@"):
            return  # @namespace, @charset, ...
        m = re.match(r"(--[\w-]+)\s*:", chunk)
        if m:
            sheet.vars_defined.add(m.group(1))
        for v, comma in re.findall(r"var\(\s*(--[\w-]+)\s*(,?)", chunk):
            sheet.vars_used.setdefault(v, []).append(at_line)
            if comma:
                sheet.vars_with_fallback.add(v)
        if "@" in chunk.split(":", 1)[-1] and re.search(r":\s*[^;]*@[\w-]+", chunk):
            sheet.problems.append((at_line, f"invalid value (GTK-style @variable?): {chunk.split(':',1)[0].strip()}"))

    for ch in text:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch == "(":
            paren += 1
            buf.append(ch)
        elif ch == ")":
            paren = max(0, paren - 1)
            buf.append(ch)
        elif paren == 0 and ch == ";":
            flush_decl("".join(buf), buf_line)
            buf = []
        elif paren == 0 and ch == "{":
            prelude = "".join(buf).strip()
            if prelude.startswith("@"):
                stack.append("at")
            else:
                stack.append("rule")
                raw = "".join(buf)
                lead = len(raw) - len(raw.lstrip())
                for off, sel in split_selector_list(raw.strip(), with_offsets=True):
                    sel_line = buf_line + raw[lead:lead + off].count("\n")
                    sheet.rules.append(selector_rule(rel, sel_line, sel))
            buf = []
        elif paren == 0 and ch == "}":
            flush_decl("".join(buf), buf_line)
            buf = []
            if stack:
                stack.pop()
        else:
            if not "".join(buf).strip() and not ch.isspace():
                buf_line = line
            buf.append(ch)
        if ch == "\n":
            line += 1
    return sheet


def split_selector_list(prelude: str, with_offsets: bool = False):
    """Split on top-level commas. With offsets: [(offset of selector, selector)]."""
    out, depth, start = [], 0, 0
    for i, ch in enumerate(prelude + ","):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch == "," and depth == 0:
            part = prelude[start:i]
            stripped = part.strip()
            if stripped:
                out.append((start + len(part) - len(part.lstrip()), stripped))
            start = i + 1
    return out if with_offsets else [s for _, s in out]


_IDENT = re.compile(r"-?(?:[A-Za-z_]|\\.)(?:[\w-]|\\.)*")


def selector_rule(file: str, line: int, sel: str) -> Rule:
    r = Rule(file, line, " ".join(sel.split()))
    _scan_selector(sel, r)
    return r


def _scan_selector(sel: str, r: Rule):
    i, n = 0, len(sel)
    at_compound_start = True
    while i < n:
        c = sel[i]
        if c in " \t\n>+~,&*":
            at_compound_start = c not in "*&"
            i += 1
            continue
        if c in "#.":
            m = _IDENT.match(sel, i + 1)
            if m:
                (r.ids if c == "#" else r.classes).add(m.group(0).replace("\\", ""))
                i = m.end()
            else:
                i += 1
            at_compound_start = False
            continue
        if c == "[":
            j = sel.find("]", i)
            j = n if j < 0 else j
            m = re.match(r"\s*(?:[\w-]*\|)?([\w-]+)", sel[i + 1:j])
            if m:
                r.attrs.add(m.group(1))
            i = j + 1
            at_compound_start = False
            continue
        if c == ":":
            pseudo_element = sel.startswith("::", i)
            i += 2 if pseudo_element else 1
            m = _IDENT.match(sel, i)
            name = m.group(0) if m else ""
            i = m.end() if m else i
            if i < n and sel[i] == "(":
                depth, j = 1, i + 1
                while j < n and depth:
                    depth += {"(": 1, ")": -1}.get(sel[j], 0)
                    j += 1
                arg = sel[i + 1:j - 1]
                if name in SELECTOR_ARG_PSEUDOS:
                    for part in split_selector_list(arg):
                        _scan_selector(part, r)
                elif name == "part":
                    r.parts.update(arg.split())
                i = j
            at_compound_start = False
            continue
        if c == "|":  # namespace prefix: html|input
            i += 1
            at_compound_start = True
            continue
        m = _IDENT.match(sel, i)
        if m:
            nxt = sel[m.end():m.end() + 1]
            if nxt != "|" and at_compound_start:
                r.tags.add(m.group(0))
            i = m.end()
            at_compound_start = nxt == "|"
            continue
        i += 1


def load_theme(entry: Path = CHROME / "userChrome.css"):
    """Return (sheets in import order, missing imports, files never imported)."""
    sheets: list[Sheet] = []
    missing: list[tuple[str, int, str]] = []
    seen: set[Path] = set()

    def visit(p: Path):
        if p in seen:
            return
        seen.add(p)
        s = parse_sheet(p)
        sheets.append(s)
        for ln, target in s.imports:
            q = (p.parent / target).resolve()
            if q.exists():
                visit(q)
            else:
                missing.append((str(p.relative_to(ROOT)), ln, target))

    visit(entry.resolve())
    unused = sorted(
        str(f.relative_to(ROOT)) for f in CHROME.rglob("*.css")
        if f.resolve() not in seen and f.name != "userContent.css"
    )
    return sheets, missing, unused
