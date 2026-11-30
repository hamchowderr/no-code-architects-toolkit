# Copyright (c) 2026 Otaku Solutions
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License along
# with this program; if not, write to the Free Software Foundation, Inc.,
# 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA.

"""Blocks: a motion piece sent as its own HTML, so a new effect needs no toolkit release.

A block is a small piece of HTML with a <style> and named fill-in fields:

    {"html": "<style>.tag{color:{{color}}}</style><div class='tag a-in'>{{title}}</div>",
     "fields": [{"name": "title", "kind": "text"}, {"name": "color", "kind": "color", "default": "#ffffff"}]}

It is drawn on the same see-through sheet as the built-in pieces, with the same CSS
variables (--u, --accent, --text, --ink, --font, --t0, --d, --side, --lt-bottom) and the same
rules: plain CSS animations only, no scripts and nothing fetched from the network. The
pictures a block shows are fields of kind "image" or "logo", fetched by the toolkit first.

Each block's CSS is kept to its own piece (@scope), and its @keyframes are renamed, so two
blocks can use the same class or animation names without touching each other.
"""

import hashlib
import html
import re
from html.parser import HTMLParser


COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")  # as in pieces.py
FONT = re.compile(r"^[A-Za-z0-9 ._-]{1,60}$")
MAX_HTML = 200_000
MAX_FIELDS = 40
MAX_TEXT = 200
MAX_ITEMS = 12
FIELD_KINDS = ("text", "number", "color", "font", "image", "items", "logo")
PICTURE_KINDS = ("image", "logo")
FIELD_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
NUMBER = re.compile(r"^-?\d{1,9}(\.\d{1,6})?$")
PLACEHOLDER = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}")
SECTION = re.compile(r"\{\{#\s*([a-z][a-z0-9_]*)\s*\}\}(.*?)\{\{/\s*\1\s*\}\}", re.S)

# Tags a block may use. Anything that runs code, fetches or plays media is left out.
TAGS = {
    "div", "span", "p", "b", "i", "em", "strong", "small", "br", "ul", "ol", "li", "h1", "h2", "h3", "h4",
    "img", "figure", "figcaption", "section", "header", "footer", "style", "sup", "sub", "mark",
    "svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "tspan",
    "defs", "lineargradient", "radialgradient", "stop", "clippath", "mask", "pattern", "use", "symbol",
    "filter", "fegaussianblur", "feoffset", "feblend", "fecolormatrix", "femerge", "femergenode",
    "feflood", "fecomposite", "femorphology", "feturbulence", "fedisplacementmap",
}
VOID = {"br", "img", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "stop", "use",
        "fegaussianblur", "feoffset", "feblend", "fecolormatrix", "femergenode", "feflood", "fecomposite",
        "femorphology", "feturbulence", "fedisplacementmap"}
LINK_ATTRS = {"src", "href", "xlink:href"}
# Anything that reaches out: a scheme, a protocol-relative link, @import or a CSS function
# that loads a file. url() is checked on its own (data:, #id and picture fields only).
REMOTE = re.compile(r"(?i)(?:\b[a-z][a-z0-9+.-]*:)?//|@import|javascript:|vbscript:|expression\s*\(|image-set\s*\(|-webkit-image-set\s*\(")
CSS_URL = re.compile(r"(?i)url\(\s*(['\"]?)(.*?)\1\s*\)")
# SVG's namespace names look like links but fetch nothing.
NAMESPACE = re.compile(r"(?i)https?://www\.w3\.org/[\w/.#-]*")
RESERVED = ("item", "i")


def _remote(text):
    return REMOTE.search(NAMESPACE.sub("", text))


class BlockError(Exception):
    """A block that cannot be drawn as sent. The message is shown to the person."""


class _Checker(HTMLParser):
    def __init__(self, pictures):
        super().__init__(convert_charrefs=False)
        self.pictures = pictures
        self.open = []
        self.styles = []
        self.markup = []
        self.in_style = False

    def handle_starttag(self, tag, attrs):
        self._tag(tag, attrs)
        if tag == "style":
            if self.open:
                raise BlockError("A block's <style> goes at its top level, not inside another tag.")
            self.in_style = True
            return
        if tag not in VOID:
            self.open.append(tag)
        self.markup.append(self.get_starttag_text())

    def handle_startendtag(self, tag, attrs):
        self._tag(tag, attrs)
        if tag == "style":
            raise BlockError("A block's <style> needs its CSS inside it.")
        self.markup.append(self.get_starttag_text())

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False
            return
        if tag in VOID:
            return
        if not self.open or self.open[-1] != tag:
            raise BlockError(f"A block's tags must close in order: </{tag}> does not match.")
        self.open.pop()
        self.markup.append(f"</{tag}>")

    def handle_data(self, data):
        (self.styles if self.in_style else self.markup).append(data)

    def handle_entityref(self, name):
        self.markup.append(f"&{name};")

    def handle_charref(self, name):
        self.markup.append(f"&#{name};")

    def handle_comment(self, data):
        pass  # dropped

    def handle_decl(self, decl):
        raise BlockError("A block is a piece of HTML, not a whole page.")

    def handle_pi(self, data):
        raise BlockError("A block cannot hold processing instructions.")

    def unknown_decl(self, data):
        raise BlockError("A block cannot hold CDATA or other declarations.")

    def _tag(self, tag, attrs):
        if tag not in TAGS:
            raise BlockError(f"A block cannot use <{tag}>.")
        for name, value in attrs:
            value = value or ""
            if name.startswith("on"):
                raise BlockError("A block cannot run code (on... attributes are not allowed).")
            if name in ("srcset", "formaction", "action", "background", "poster", "ping"):
                raise BlockError(f"A block cannot use the {name} attribute.")
            if name in LINK_ATTRS:
                _check_link(value, self.pictures, f"<{tag} {name}>")
            elif name == "style":
                _check_css(value, self.pictures)
            elif name != "xmlns" and not name.startswith("xmlns:") and _remote(value):
                raise BlockError("A block cannot fetch anything from the network.")


def _check_link(value, pictures, where):
    value = value.strip()
    if value.startswith("#") and not _remote(value):
        return
    if value.lower().startswith("data:image/") and not _remote(value):
        return
    match = PLACEHOLDER.fullmatch(value)
    if match and match.group(1) in pictures:
        return
    raise BlockError(f"A block's {where} must be a picture field such as {{{{photo}}}}, a data: picture or #id.")


def _check_css(css, pictures):
    for _, link in CSS_URL.findall(css):
        _check_link(link, pictures, "url()")
    if _remote(CSS_URL.sub("", css)):
        raise BlockError("A block cannot fetch anything from the network.")


def _fields(block):
    fields = block.get("fields") or []
    if len(fields) > MAX_FIELDS:
        raise BlockError(f"A block has at most {MAX_FIELDS} fields.")
    out = {}
    for field in fields:
        name, kind = field.get("name") or "", field.get("kind") or "text"
        if not FIELD_NAME.match(name) or name in RESERVED:
            raise BlockError(f"A block's field name must be lower case letters, digits and _: {name!r} is not.")
        if kind not in FIELD_KINDS:
            raise BlockError(f"A block field's kind is one of: {', '.join(FIELD_KINDS)}.")
        out[name] = dict(field, name=name, kind=kind)
    return out


def check(block):
    """Checks a block as sent and returns its fields by name. Raises BlockError."""
    source = block.get("html") or ""
    if not source.strip():
        raise BlockError("A block needs its HTML.")
    if len(source) > MAX_HTML:
        raise BlockError("A block's HTML is too long.")
    fields = _fields(block)
    pictures = {n for n, f in fields.items() if f["kind"] in PICTURE_KINDS}
    for name in set(PLACEHOLDER.findall(source)) | set(_section_names(source)):
        if name not in fields and name not in RESERVED:
            raise BlockError(f"The block uses {{{{{name}}}}} but has no field called {name}.")
    checker = _Checker(pictures)
    try:
        checker.feed(source)
        checker.close()
    except BlockError:
        raise
    except Exception:
        raise BlockError("A block's HTML could not be read.")
    if checker.open:
        raise BlockError(f"A block's <{checker.open[-1]}> is never closed.")
    if checker.in_style:
        raise BlockError("A block's <style> is never closed.")
    css = "".join(checker.styles)
    _check_css(css, pictures)
    # Only colour, font, number and picture fields may go into the CSS: words could break out.
    for name in PLACEHOLDER.findall(css):
        if fields.get(name, {}).get("kind") not in ("color", "font", "number", "image", "logo"):
            raise BlockError(f"Only colour, font, number and picture fields can go in a block's CSS, not {name}.")
    if SECTION.search(css):
        raise BlockError("Repeated items cannot go in a block's CSS.")
    return fields


def _section_names(source):
    return [m.group(1) for m in re.finditer(r"\{\{[#/]\s*([a-z][a-z0-9_]*)\s*\}\}", source)]


def values(block, given, label="block"):
    """The value of every field: given, else its default. Raises BlockError when one is
    missing or of the wrong shape. Pictures stay links here; the toolkit fetches them."""
    fields = check(block)
    given = given or {}
    unknown = set(given) - set(fields)
    if unknown:
        raise BlockError(f"The {label} has no field called {sorted(unknown)[0]}.")
    out = {}
    for name, field in fields.items():
        value = given.get(name, field.get("default"))
        kind = field["kind"]
        if value is None or value == "" or value == []:
            if field.get("optional"):
                out[name] = [] if kind == "items" else ""
                continue
            raise BlockError(f"The {label} needs its {field.get('label') or name.replace('_', ' ')}.")
        if kind == "items":
            if not isinstance(value, list) or not all(isinstance(v, (str, int, float)) for v in value):
                raise BlockError(f"The {label}'s {name} is a list of words.")
            if len(value) > MAX_ITEMS:
                raise BlockError(f"The {label}'s {name} takes at most {MAX_ITEMS} items.")
            out[name] = [str(v)[:MAX_TEXT] for v in value]
            continue
        value = str(value)
        if kind == "color" and not COLOR.match(value):
            raise BlockError(f"The {label}'s {name} must be a colour like #ff0055.")
        if kind == "font" and not FONT.match(value):
            raise BlockError(f"The {label}'s {name} is not a font name.")
        if kind == "number" and not NUMBER.match(value):
            raise BlockError(f"The {label}'s {name} must be a number.")
        if kind in PICTURE_KINDS and not value.lower().startswith(("http://", "https://")):
            raise BlockError(f"The {label}'s {name} must be a picture's link.")
        out[name] = value[:MAX_TEXT] if kind == "text" else value
    return out


def pictures(block):
    """Names of the fields that hold pictures."""
    return [n for n, f in check(block).items() if f["kind"] in PICTURE_KINDS]


def _fill(source, vals, escape):
    def sections(match):
        items = vals.get(match.group(1))
        if not isinstance(items, list):
            return ""
        return "".join(
            PLACEHOLDER.sub(lambda m: escape(item) if m.group(1) == "item" else str(i) if m.group(1) == "i"
                            else escape(vals.get(m.group(1), "")), match.group(2))
            for i, item in enumerate(items)
        )

    source = SECTION.sub(sections, source)
    return PLACEHOLDER.sub(lambda m: escape(vals.get(m.group(1), "")) if not isinstance(vals.get(m.group(1)), list)
                           else escape(", ".join(vals[m.group(1)])), source)


def _split_css(css):
    """Splits CSS into its global at-rules (@keyframes, @font-face, @property) and the rest."""
    globals_, rest, i = [], [], 0
    at = re.compile(r"@(-webkit-)?(keyframes|font-face|property)\b", re.I)
    while i < len(css):
        m = at.search(css, i)
        if not m:
            rest.append(css[i:])
            break
        rest.append(css[i:m.start()])
        open_at = css.find("{", m.end())
        if open_at < 0:
            raise BlockError("A block's CSS has an at-rule with no body.")
        depth, j = 0, open_at
        while j < len(css):
            if css[j] == "{":
                depth += 1
            elif css[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if depth:
            raise BlockError("A block's CSS has an unclosed {.")
        globals_.append(css[m.start():j + 1])
        i = j + 1
    return globals_, "".join(rest)


def render(block, vals):
    """The block's markup and CSS, filled in, and the class that scopes its CSS. Copies of a
    block with the same CSS values share one scope, so their CSS is written once."""
    checker = _Checker({n for n, f in check(block).items() if f["kind"] in PICTURE_KINDS})
    checker.feed(block["html"])
    checker.close()
    markup = _fill("".join(checker.markup), vals, lambda v: html.escape(str(v), quote=True))
    css = _fill("".join(checker.styles), vals, lambda v: str(v))

    key = "b" + hashlib.sha1(css.encode()).hexdigest()[:10]
    globals_, scoped = _split_css(css)
    names = set()
    for rule in globals_:
        m = re.match(r"@(?:-webkit-)?keyframes\s+([A-Za-z_][\w-]*)", rule)
        if m:
            names.add(m.group(1))

    def rename_animation(decl):
        return re.sub(r"[A-Za-z_][\w-]*", lambda w: f"{key}-{w.group(0)}" if w.group(0) in names else w.group(0), decl)

    def rename(text):
        return re.sub(r"(animation(?:-name)?\s*:)([^;}]*)", lambda m: m.group(1) + rename_animation(m.group(2)), text)

    out = []
    for rule in globals_:
        rule = re.sub(r"^(@(?:-webkit-)?keyframes\s+)([A-Za-z_][\w-]*)", lambda m: f"{m.group(1)}{key}-{m.group(2)}", rule)
        out.append(rule)
    if scoped.strip():
        out.append(f"@scope (.{key}) {{{rename(scoped)}}}")
    markup = re.sub(r'(style=")([^"]*)', lambda m: m.group(1) + rename(m.group(2)), markup)
    return markup, "\n".join(out), key
