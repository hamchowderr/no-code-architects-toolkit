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

"""Carousels: a short list of slides drawn in one layout, saved as a picture per slide
(Instagram) and one PDF with a page per slide (LinkedIn document posts).

Each slide is written as HTML and drawn in Chromium, the same browser the toolkit already
runs for motion pieces and web page screenshots. Words that are too long for a slide are
made smaller until they fit; a slide that still does not fit is refused with its number,
so nothing is ever cut off.
"""

import glob
import html
import logging
import os
import zipfile
import re
import time

logger = logging.getLogger(__name__)

MAX_SLIDES = 20
KINDS = ("hook", "point", "list", "quote", "number", "cta")
LAYOUTS = ("headline", "frame-above", "full-bleed", "notebook", "magazine", "minimal-dark")
SIZES = {"4:5": (1080, 1350), "1:1": (1080, 1080)}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
FONT = re.compile(r"^[A-Za-z0-9 ._-]{1,60}$")
# Words are made smaller down to this share of their size before a slide is refused.
SMALLEST = 0.5
RENDER_TIMEOUT_MS = 60_000


class CarouselError(Exception):
    """A request the toolkit cannot draw, said in plain words."""


# Each layout: its own colours and fonts. Brand values replace the ones marked in `brand_fills`.
LAYOUT_STYLES = {
    "headline": {"bg": "primary", "fg": "auto", "accent": "auto", "heading": "Roboto", "weight": 900, "case": "none", "rule": False},
    "frame-above": {"bg": "#FFFFFF", "fg": "#15161A", "accent": "primary", "heading": "Roboto", "weight": 800, "case": "none", "rule": False},
    "full-bleed": {"bg": "#111214", "fg": "#FFFFFF", "accent": "primary", "heading": "Oswald", "weight": 700, "case": "uppercase", "rule": False},
    "notebook": {"bg": "#F7F3EA", "fg": "#1E1E1E", "accent": "primary", "heading": "Nunito", "weight": 800, "case": "none", "rule": True},
    "magazine": {"bg": "#FBFAF7", "fg": "#17171A", "accent": "primary", "heading": "Playfair Display", "weight": 400, "case": "none", "rule": False},
    "minimal-dark": {"bg": "#111214", "fg": "#F4F4F5", "accent": "primary", "heading": "Roboto", "weight": 700, "case": "none", "rule": False},
}
DEFAULT_PRIMARY = "#2563EB"
DEFAULT_BODY_FONT = "Roboto"


def luminance(color):
    r, g, b = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    lin = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def readable_on(color):
    """Near-black or white, whichever reads better on `color`."""
    return "#111214" if luminance(color) > 0.4 else "#FFFFFF"


def colors_for(layout, brand):
    """The slide's background, words and accent colours, with the brand filled in."""
    style = LAYOUT_STYLES[layout]
    primary = brand.get("primary") if HEX.match(brand.get("primary") or "") else DEFAULT_PRIMARY
    accent = brand.get("accent") if HEX.match(brand.get("accent") or "") else primary
    bg = primary if style["bg"] == "primary" else style["bg"]
    fg = readable_on(bg) if style["fg"] == "auto" else style["fg"]
    # A layout that keeps the brand's own page colours uses them when they are given.
    if layout == "frame-above":
        if HEX.match(brand.get("background") or ""):
            bg = brand["background"]
            fg = brand["text"] if HEX.match(brand.get("text") or "") else readable_on(bg)
    if style["accent"] == "auto":
        accent = fg
    elif abs(luminance(accent) - luminance(bg)) < 0.08:
        # An accent the same lightness as the background would vanish; use the words' colour.
        accent = fg
    return {"bg": bg, "fg": fg, "accent": accent, "on_accent": readable_on(accent)}


def fonts_for(layout, brand):
    style = LAYOUT_STYLES[layout]
    heading = brand.get("heading_font") if FONT.match(brand.get("heading_font") or "") else style["heading"]
    body = brand.get("body_font") if FONT.match(brand.get("body_font") or "") else DEFAULT_BODY_FONT
    return heading, body


def check(request):
    """Plain-words problems the JSON schema cannot catch. Raises CarouselError."""
    slides = request.get("slides") or []
    if not slides:
        raise CarouselError("A carousel needs at least one slide.")
    if len(slides) > MAX_SLIDES:
        raise CarouselError(f"A carousel can have at most {MAX_SLIDES} slides.")
    for n, slide in enumerate(slides, 1):
        kind = slide.get("kind")
        has_words = any((slide.get(k) or "").strip() for k in ("title", "body", "number")) or any(
            (i or "").strip() for i in slide.get("items") or []
        )
        if not has_words:
            raise CarouselError(f"Slide {n} has no words.")
        if kind == "list" and not [i for i in slide.get("items") or [] if (i or "").strip()]:
            raise CarouselError(f"Slide {n} is a list but has no items.")
        if kind == "number" and not (slide.get("number") or "").strip():
            raise CarouselError(f"Slide {n} is a number slide but has no number.")


def _e(text):
    return html.escape(text or "", quote=True)


def _lines(text):
    """Escaped text with its line breaks kept."""
    return "<br>".join(_e(part) for part in (text or "").strip().split("\n"))


def slide_html(slide, index, total, layout, brand, show, image_names):
    """One slide's markup. `image_names` maps a URL to the local file name drawn for it."""
    kind = slide["kind"]
    picture = image_names.get(slide.get("image") or "")
    parts = []
    if picture and layout == "full-bleed":
        parts.append(f'<div class="bleed" style="background-image:url(\'{_e(picture)}\')"></div><div class="shade"></div>')
    words = []
    if kind == "quote":
        words.append('<div class="qmark">&ldquo;</div>')
        words.append(f'<div class="title quote fitme">{_lines(slide.get("title") or slide.get("body"))}</div>')
        if slide.get("who"):
            words.append(f'<div class="who">{_e(slide["who"])}</div>')
    elif kind == "number":
        words.append(f'<div class="big-number">{_e(slide.get("number"))}</div>')
        if slide.get("title"):
            words.append(f'<div class="title fitme">{_lines(slide["title"])}</div>')
        if slide.get("body"):
            words.append(f'<div class="body fitme">{_lines(slide["body"])}</div>')
    elif kind == "list":
        if slide.get("title"):
            words.append(f'<div class="title fitme">{_lines(slide["title"])}</div>')
        items = "".join(
            f'<li><span class="n">{k}</span><span class="t">{_e(item)}</span></li>'
            for k, item in enumerate([i for i in slide.get("items") or [] if (i or "").strip()], 1)
        )
        words.append(f'<ol class="items fitme">{items}</ol>')
    else:
        if slide.get("kicker"):
            words.append(f'<div class="kicker">{_e(slide["kicker"])}</div>')
        if slide.get("title"):
            words.append(f'<div class="title fitme">{_lines(slide["title"])}</div>')
        if slide.get("body"):
            words.append(f'<div class="body fitme">{_lines(slide["body"])}</div>')
        if kind == "cta" and brand.get("handle"):
            words.append(f'<div class="cta-handle">{_e(brand["handle"])}</div>')
    if picture and layout != "full-bleed":
        parts.append(f'<div class="pic"><img src="{_e(picture)}" alt=""></div>')
    parts.append(f'<div class="words">{"".join(words)}</div>')

    footer_left = ""
    if show.get("footer", True):
        face = image_names.get(brand.get("headshot") or "") or image_names.get(brand.get("logo") or "")
        avatar = f'<img class="avatar{" round" if image_names.get(brand.get("headshot") or "") else ""}" src="{_e(face)}" alt="">' if face else ""
        who = "".join(
            f'<span class="{cls}">{_e(brand[key])}</span>' for key, cls in (("name", "name"), ("handle", "handle")) if brand.get(key)
        )
        if avatar or who:
            footer_left = f'<div class="me">{avatar}<div class="who-line">{who}</div></div>'
    footer_right = f'<div class="count">{index}/{total}</div>' if show.get("numbers", True) and total > 1 else ""
    if kind == "hook" and show.get("swipe", True) and total > 1:
        footer_right = (
            '<div class="swipe">Swipe <svg viewBox="0 0 24 24" width="34" height="34" aria-hidden="true">'
            '<path d="M5 12h13M13 6l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2.4" '
            'stroke-linecap="round" stroke-linejoin="round"/></svg></div>'
        )
    if footer_left or footer_right:
        parts.append(f'<footer>{footer_left}<span class="grow"></span>{footer_right}</footer>')
    if show.get("progress", True) and total > 1:
        parts.append(f'<div class="progress"><i style="width:{index / total * 100:.2f}%"></i></div>')
    classes = f"slide k-{kind} l-{layout}{' has-pic' if picture else ''}"
    return f'<section class="{classes}" data-slide="{index}">{"".join(parts)}</section>'


def page_css(layout, brand, size):
    width, height = SIZES[size]
    c = colors_for(layout, brand)
    heading, body = fonts_for(layout, brand)
    style = LAYOUT_STYLES[layout]
    rule = (
        "background-image:repeating-linear-gradient(to bottom,transparent 0,transparent 63px,rgba(30,30,30,.07) 63px,rgba(30,30,30,.07) 64px);"
        if style["rule"] else ""
    )
    return f"""
@page{{size:{width}px {height}px;margin:0}}
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{background:{c['bg']};-webkit-print-color-adjust:exact;print-color-adjust:exact}}
.slide{{--s:1;position:relative;width:{width}px;height:{height}px;overflow:hidden;background:{c['bg']};color:{c['fg']};
  font-family:"{body}",sans-serif;display:flex;flex-direction:column;padding:96px 88px 72px;gap:40px;break-after:page;{rule}}}
.slide:last-child{{break-after:auto}}
.words{{flex:1;min-height:0;display:flex;flex-direction:column;justify-content:safe center;gap:28px;overflow:hidden;position:relative;z-index:2}}
.kicker{{font-weight:700;font-size:30px;letter-spacing:.14em;text-transform:uppercase;color:{c['accent']}}}
.title{{font-family:"{heading}",sans-serif;font-weight:{style['weight']};text-transform:{style['case']};font-size:calc(84px*var(--s));line-height:1.08;letter-spacing:-.01em;overflow-wrap:anywhere}}
.k-hook .title{{font-size:calc(108px*var(--s));line-height:1.02}}
.k-cta .title{{font-size:calc(88px*var(--s))}}
.body{{font-size:calc(44px*var(--s));line-height:1.35;opacity:.86;overflow-wrap:anywhere}}
.items{{list-style:none;display:flex;flex-direction:column;gap:calc(26px*var(--s))}}
.items li{{display:flex;gap:28px;align-items:baseline;font-size:calc(50px*var(--s));line-height:1.25;overflow-wrap:anywhere}}
.items .n{{flex:none;font-family:"{heading}",sans-serif;font-weight:800;color:{c['accent']};min-width:1.4em}}
.big-number{{font-family:"{heading}",sans-serif;font-weight:900;font-size:220px;line-height:.9;color:{c['accent']};font-variant-numeric:tabular-nums;overflow-wrap:anywhere}}
.qmark{{font-family:"Libre Baskerville",serif;font-size:240px;line-height:.55;height:110px;color:{c['accent']}}}
.quote{{font-size:calc(70px*var(--s));line-height:1.18}}
.who{{font-weight:700;font-size:30px;letter-spacing:.12em;text-transform:uppercase;color:{c['accent']}}}
.cta-handle{{align-self:flex-start;background:{c['accent']};color:{c['on_accent']};font-weight:800;font-size:44px;padding:18px 40px;border-radius:999px}}
.pic{{flex:none;height:44%;border-radius:28px;overflow:hidden;position:relative;z-index:2}}
.pic img{{width:100%;height:100%;object-fit:cover;display:block}}
.bleed{{position:absolute;inset:0;background-size:cover;background-position:center}}
.shade{{position:absolute;inset:0;background:linear-gradient(to bottom,rgba(0,0,0,.15) 0%,rgba(0,0,0,.35) 40%,rgba(0,0,0,.82) 100%)}}
.l-full-bleed.has-pic .words{{justify-content:safe flex-end}}
footer{{flex:none;display:flex;align-items:center;gap:20px;position:relative;z-index:2;font-size:30px}}
footer .grow{{flex:1}}
.me{{display:flex;align-items:center;gap:20px;min-width:0}}
.avatar{{width:72px;height:72px;object-fit:contain;flex:none}}
.avatar.round{{border-radius:50%;object-fit:cover}}
.who-line{{display:flex;flex-direction:column;line-height:1.2;min-width:0}}
.who-line .name{{font-weight:700}}
.who-line .handle{{opacity:.7}}
.count{{font-weight:700;font-variant-numeric:tabular-nums;opacity:.7}}
.swipe{{display:flex;align-items:center;gap:10px;font-weight:800;color:{c['accent']}}}
.progress{{position:absolute;left:0;right:0;bottom:0;height:10px;background:rgba(127,127,127,.18);z-index:3}}
.progress i{{display:block;height:100%;background:{c['accent']}}}
.l-frame-above .pic{{height:48%}}
.l-magazine .title{{letter-spacing:-.02em}}
.l-magazine .words{{border-top:2px solid currentColor;border-bottom:2px solid currentColor;padding:32px 0}}
.l-magazine .kicker,.l-magazine .who{{font-family:"{heading}",serif;font-style:italic;letter-spacing:0;text-transform:none;font-size:36px}}
.l-notebook .items .n{{font-size:1.1em}}
.l-headline .body{{opacity:.92}}
"""


# Makes each slide's words smaller until they fit, then reports any slide that does not.
FIT_SCRIPT = """
() => {
  const out = [];
  for (const slide of document.querySelectorAll('.slide')) {
    const box = slide.querySelector('.words');
    let s = 1;
    const over = () => {
      const r = box.getBoundingClientRect();
      const kids = [...box.children].map(k => k.getBoundingClientRect());
      const top = Math.min(...kids.map(k => k.top)), bottom = Math.max(...kids.map(k => k.bottom));
      return top < r.top - 3 || bottom > r.bottom + 3 ||
      [...box.querySelectorAll('.fitme, .big-number, .title, .items li')].some(el => el.scrollWidth > el.clientWidth + 4);
    };
    while (over() && s > %s) { s = Math.round((s - 0.04) * 100) / 100; slide.style.setProperty('--s', s); }
    out.push({slide: Number(slide.dataset.slide), scale: s, fits: !over()});
  }
  return out;
}
""" % SMALLEST


def document_html(request, image_names):
    layout = request.get("layout") or "headline"
    size = request.get("size") or "4:5"
    brand = request.get("brand") or {}
    show = request.get("show") or {}
    slides = request["slides"]
    body = "".join(
        slide_html(s, i, len(slides), layout, brand, show, image_names) for i, s in enumerate(slides, 1)
    )
    return f'<!doctype html><html><head><meta charset="utf-8"><style>{page_css(layout, brand, size)}</style></head><body>{body}</body></html>'


def find_browser():
    """Chromium: an explicit path, else the one Playwright installed, else a system Chrome."""
    for name in ("CAROUSEL_BROWSER_PATH", "HYPERFRAMES_BROWSER_PATH", "PUPPETEER_EXECUTABLE_PATH"):
        if os.environ.get(name) and os.path.exists(os.environ[name]):
            return os.environ[name]
    roots = [os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or "", os.path.expanduser("~/.cache/ms-playwright")]
    for root in roots:
        for pattern in ("chromium-*/chrome-linux*/chrome", "chromium_headless_shell-*/chrome-*/headless_shell"):
            found = sorted(glob.glob(os.path.join(root, pattern)))
            if found:
                return found[-1]
    for path in ("/usr/bin/chromium", "/usr/bin/google-chrome"):
        if os.path.exists(path):
            return path
    return None


def render(request, work_dir, image_files, name="carousel"):
    """Draws the carousel. `image_files` maps each picture URL in the request to a local file.

    Returns {"pngs": [paths], "pdf": path or None, "zip": path or None, "width", "height",
    "scales"}. With "zip" among the formats, the PNGs are also put in one zip file, so all the
    slides can be downloaded at once."""
    check(request)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise CarouselError("This toolkit cannot draw carousels yet: Playwright is not installed on it.")
    size = request.get("size") or "4:5"
    width, height = SIZES[size]
    formats = request.get("formats") or ["png", "pdf"]
    os.makedirs(work_dir, exist_ok=True)
    image_names = {}
    for k, (url, path) in enumerate(image_files.items()):
        local = f"img{k}{os.path.splitext(path)[1] or '.png'}"
        dest = os.path.join(work_dir, local)
        if os.path.abspath(path) != os.path.abspath(dest):
            os.replace(path, dest)
        image_names[url] = local
    page_path = os.path.join(work_dir, "carousel.html")
    with open(page_path, "w", encoding="utf-8") as f:
        f.write(document_html(request, image_names))

    started = time.time()
    pngs, pdf = [], None
    with sync_playwright() as p:
        browser_path = find_browser()
        browser = p.chromium.launch(headless=True, executable_path=browser_path) if browser_path else p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            page.set_default_timeout(RENDER_TIMEOUT_MS)
            page.goto("file://" + os.path.abspath(page_path), wait_until="load")
            page.evaluate("document.fonts.ready.then(() => true)")
            scales = page.evaluate(FIT_SCRIPT)
            tight = [r["slide"] for r in scales if not r["fits"]]
            if tight:
                which = ", ".join(str(n) for n in tight)
                raise CarouselError(
                    f"Slide{'s' if len(tight) > 1 else ''} {which} {'have' if len(tight) > 1 else 'has'} too many words to fit. Shorten {'them' if len(tight) > 1 else 'it'}."
                )
            if "png" in formats:
                for n, section in enumerate(page.query_selector_all(".slide"), 1):
                    out = os.path.join(work_dir, f"{name}_slide-{n:02d}.png")
                    section.screenshot(path=out)
                    pngs.append(out)
            if "pdf" in formats:
                pdf = os.path.join(work_dir, f"{name}_carousel.pdf")
                page.emulate_media(media="screen")
                page.pdf(path=pdf, width=f"{width}px", height=f"{height}px", print_background=True,
                         margin={"top": "0", "right": "0", "bottom": "0", "left": "0"}, prefer_css_page_size=True)
        finally:
            browser.close()
    archive = None
    if "zip" in formats and pngs:
        archive = os.path.join(work_dir, f"{name}_slides.zip")
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as z:
            for n, png in enumerate(pngs, 1):
                z.write(png, arcname=f"slide-{n:02d}.png")
    logger.info("Carousel: %d slides in %s, drawn in %.1f s", len(request["slides"]), request.get("layout") or "headline", time.time() - started)
    return {"pngs": pngs, "pdf": pdf, "zip": archive, "width": width, "height": height, "scales": scales}


def picture_urls(request):
    """Every picture the request draws: slide pictures, the headshot and the logo."""
    brand = request.get("brand") or {}
    urls = [s.get("image") for s in request.get("slides") or []] + [brand.get("headshot"), brand.get("logo")]
    seen = []
    for url in urls:
        if url and url not in seen:
            seen.append(url)
    return seen
