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

"""The thumbnail layouts: one HTML page each, with blanks for the still, the cut-out
person, the words, the logo and the brand.

Sizes are in --u, 1% of the picture's short side, so a layout keeps its proportions from
a 1080 x 1920 cover to a 3840 x 2160 YouTube thumbnail. Wide pictures put the person and
the words side by side; tall and square ones stack them.

Words wrapped in *stars* are drawn in the brand's main colour.
"""

import html
import functools
import re
import subprocess

LAYOUTS = {
    "big_face": "Big Face",
    "sticker": "Sticker",
    "headline_bar": "Headline Bar",
    "clean_cover": "Clean Cover",
    "before_after": "Before And After",
    "big_number": "Big Number",
    "point_at": "Point At It",
    "episode": "Episode",
}
NEEDS_CUTOUT = ("big_face", "sticker", "big_number")
NEEDS_WORDS = ("big_face", "sticker", "headline_bar", "before_after", "big_number", "point_at", "episode")
# Where Point At It circles when the caller does not say: right of the middle, a little low,
# away from the words (top) and the person (left).
DEFAULT_POINT = (0.7, 0.58)
NUMBER = re.compile(r"^[^\s]*\d[^\s]*$")
INK = "#121316"


def words_html(words):
    """Escapes the words and draws *starred* ones in the main colour."""
    safe = html.escape((words or "").strip())
    return re.sub(r"\*([^*]+)\*", r'<em>\1</em>', safe).replace("*", "")


@functools.lru_cache(maxsize=64)
def font_installed(name):
    try:
        out = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    families = {f.strip().lower() for line in out.splitlines() for f in line.split(",")}
    return name.lower() in families


def font_links(*names):
    """Google Fonts links for brand fonts this machine does not have (regular, bold, black)."""
    links = []
    for name in dict.fromkeys(names):
        if font_installed(name):
            continue
        family = name.replace(" ", "+")
        for weight in ("", ":wght@700", ":wght@900"):
            links.append(f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family={family}{weight}&display=block">')
    return "\n".join(links)


def _ink_on(color):
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return INK if 0.2126 * r + 0.7152 * g + 0.0722 * b >= 140 else "#ffffff"


def split_number(words):
    """The first word with a digit in it ("5", "$10K", "73%"), and the other words.
    (None, words) when there is no number."""
    parts = (words or "").replace("*", "").split()
    for i, part in enumerate(parts):
        if NUMBER.match(part):
            return part, " ".join(parts[:i] + parts[i + 1:])
    return None, (words or "")


def page_html(layout, width, height, safe, badge, words, brand, assets, person, text_style, extra=None):
    """The whole page for one layout at one size. `safe` is (top, right, bottom, left) in %
    of the matching side; `badge` is where YouTube's length badge starts, or None."""
    shape = "wide" if width > height * 1.2 else ("tall" if height > width * 1.2 else "square")
    unit = min(width, height) / 100.0
    top, right, bottom, left = safe
    upper = text_style.get("all_caps", True)
    outline = text_style.get("outline", True)
    weight = int(text_style.get("weight", 900))
    logo = assets.get("logo")
    extra = dict(extra or {}, width=width, height=height)
    if layout == "big_number":
        number, rest = split_number(words)
        extra["number"] = html.escape(number or "")
        words = rest
    words = words_html(words)
    body = BODIES[layout](shape, words, logo, person, extra)
    whole = shape == "wide" and extra.get("frame_tall") and layout in WHOLE_FRAME_LAYOUTS
    if whole:
        body = body.replace(FRAME, WHOLE_FRAME, 1)
    style = f"""
:root{{--u:{unit:.3f}px;--w:{width}px;--h:{height}px;
--st:{height * top / 100:.1f}px;--sr:{width * right / 100:.1f}px;--sb:{height * bottom / 100:.1f}px;--sl:{width * left / 100:.1f}px;
--primary:{brand['primary']};--accent:{brand['accent']};--text:{brand['text']};--bg:{brand['background']};
--on-primary:{_ink_on(brand['primary'])};--ink:{INK};
--head:"{brand['heading_font']}";--body:"{brand['body_font']}";
--case:{'uppercase' if upper else 'none'};--weight:{weight};
--stroke:{'calc(var(--u)*.55)' if outline else '0px'};
--badge-x:{(badge or (1, 1))[0] * 100:.1f}%;--badge-y:{(badge or (1, 1))[1] * 100:.1f}%}}
"""
    return f"""<!doctype html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width={width}, height={height}">
{font_links(brand['heading_font'], brand['body_font'])}
<style>{style}{CSS}</style></head>
<body><div id="root" class="l-{layout} s-{shape}{' has-logo logo-' + extra['logo_side'] if logo and extra.get('logo_side') else (' has-logo' if logo else '')}{' has-badge' if badge else ''}{' frame-whole' if whole else ''}">{body}</div>
<script>{FIT_JS}</script></body></html>
"""


def _logo(logo):
    return f'<img class="logo" src="{logo}" alt="">' if logo else ""


def _person(person):
    if not person:
        return ""
    return '<img class="person" src="person.png" alt="">'


def big_face(shape, words, logo, person, extra):
    return f"""
<img class="frame blur" src="frame.jpg" alt=""><div class="tint"></div>
{_person(person)}
<div class="words fit" data-max="22" data-min="5"><div class="in">{words}</div></div>
{_logo(logo)}"""


def sticker(shape, words, logo, person, extra):
    return f"""
<div class="flat"></div>
{_person(person)}
<div class="words fit" data-max="22" data-min="5"><div class="in">{words}</div></div>
{_logo(logo)}"""


def headline_bar(shape, words, logo, person, extra):
    return f"""
<img class="frame" src="frame.jpg" alt=""><div class="shade"></div>
<div class="bar"><div class="fit" data-max="14" data-min="4"><div class="in">{words}</div></div></div>
{_logo(logo)}"""


def clean_cover(shape, words, logo, person, extra):
    text = f'<div class="words fit" data-max="10" data-min="3.5"><div class="in">{words}</div></div>' if words else ""
    return f"""
<img class="frame" src="frame.jpg" alt=""><div class="shade"></div>
{text}
{_logo(logo)}"""


def before_after(shape, words, logo, person, extra):
    return f"""
<div class="half one"><img class="frame" src="frame.jpg" alt=""><span class="tag">Before</span></div>
<div class="half two"><img class="frame" src="after.jpg" alt=""><span class="tag">After</span></div>
<div class="seam"></div>
<div class="band"><div class="fit" data-max="12" data-min="4"><div class="in">{words}</div></div></div>
{_logo(logo)}"""


def big_number(shape, words, logo, person, extra):
    rest = f'<div class="words sub fit" data-max="9" data-min="3.5"><div class="in">{words}</div></div>' if words else ""
    return f"""
<img class="frame blur" src="frame.jpg" alt=""><div class="tint"></div>
{_person(person)}
<div class="words number fit{' alone' if not words else ''}" data-max="46" data-min="10"><div class="in"><em>{extra['number']}</em></div></div>
{rest}
{_logo(logo)}"""


def point_at(shape, words, logo, person, extra):
    w, h = extra["width"], extra["height"]
    px, py = extra.get("point") or DEFAULT_POINT
    unit = min(w, h) / 100.0
    r = unit * 11
    cx, cy = px * w, py * h
    # The arrow starts under the words and stops short of the ring.
    sx, sy = (w * 0.62, h * 0.4) if shape == "wide" else (w * 0.5, h * 0.3)
    dx, dy = cx - sx, cy - sy
    length = max(1.0, (dx * dx + dy * dy) ** 0.5)
    ex, ey = cx - dx / length * (r + unit * 2), cy - dy / length * (r + unit * 2)
    bend = f"{(sx + ex) / 2 - dy * 0.18:.1f},{(sy + ey) / 2 + dx * 0.18:.1f}"
    return f"""
<img class="frame" src="frame.jpg" alt=""><div class="shade"></div>
<svg class="pointer" viewBox="0 0 {w} {h}" width="{w}" height="{h}">
  <defs><marker id="head" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="4" markerHeight="4" orient="auto-start-reverse">
    <path d="M0,0 L10,5 L0,10 z" fill="var(--primary)"/></marker></defs>
  <circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="none" stroke="var(--primary)" stroke-width="{unit * 1.3:.1f}"/>
  <path d="M{sx:.1f},{sy:.1f} Q{bend} {ex:.1f},{ey:.1f}" fill="none" stroke="var(--primary)" stroke-width="{unit * 1.3:.1f}" stroke-linecap="round" marker-end="url(#head)"/>
</svg>
<div class="words fit" data-max="16" data-min="4.5"><div class="in">{words}</div></div>
{_logo(logo)}"""


def episode(shape, words, logo, person, extra):
    number = extra.get("episode")
    badge = f'<div class="ep"><span>{html.escape(number)}</span></div>' if number else ""
    return f"""
<img class="frame" src="frame.jpg" alt=""><div class="fade"></div>
{badge}
<div class="words fit" data-max="14" data-min="4"><div class="in">{words}</div></div>
{_logo(logo)}"""


# A tall frame (a vertical clip) on a wide thumbnail would be cropped to a band across the
# middle, cutting off the head and chin. These layouts show it whole instead, on the right
# over a blurred copy of itself, with the words kept to the left of it. Point At It keeps the crop: its ring is placed on the cropped picture.
FRAME = '<img class="frame" src="frame.jpg" alt="">'
WHOLE_FRAME = '<img class="frame blur" src="frame.jpg" alt=""><img class="frame whole" src="frame.jpg" alt="">'
WHOLE_FRAME_LAYOUTS = {"clean_cover", "headline_bar", "episode"}


def is_tall(width, height):
    """Whether a picture is portrait, like a frame of a vertical clip."""
    return height > width * 1.2


BODIES = {
    "big_face": big_face, "sticker": sticker, "headline_bar": headline_bar, "clean_cover": clean_cover,
    "before_after": before_after, "big_number": big_number, "point_at": point_at, "episode": episode,
}


CSS = """
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:var(--w);height:var(--h);overflow:hidden;background:var(--bg)}
#root{position:relative;width:var(--w);height:var(--h);overflow:hidden;font-family:var(--head),"Roboto","Liberation Sans",sans-serif;color:var(--text)}
img{display:block}
.frame{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.frame.blur{filter:blur(calc(var(--u)*1.4)) brightness(.62) saturate(1.15);transform:scale(1.08)}
.frame.whole{object-fit:contain;object-position:calc(100% - var(--sr)) center;filter:drop-shadow(0 calc(var(--u)*1) calc(var(--u)*3) rgba(0,0,0,.55))}
.tint{position:absolute;inset:0;background:var(--bg);opacity:.32}
.shade{position:absolute;inset:0;background:linear-gradient(180deg,rgba(0,0,0,.28) 0%,rgba(0,0,0,0) 30%,rgba(0,0,0,0) 62%,rgba(0,0,0,.42) 100%)}
.flat{position:absolute;inset:0;background:radial-gradient(circle at 70% 40%,color-mix(in srgb,var(--primary) 38%,var(--bg)) 0%,var(--bg) 70%)}

.fit{position:absolute;overflow:hidden;display:flex;align-items:center}
.fit .in{width:100%;font-weight:var(--weight);text-transform:var(--case);line-height:.98;letter-spacing:-.01em;overflow-wrap:normal;word-break:keep-all}
.fit em{font-style:normal;color:var(--primary)}
.words .in{-webkit-text-stroke:var(--stroke) var(--ink);paint-order:stroke fill;text-shadow:0 calc(var(--u)*.5) calc(var(--u)*2) rgba(0,0,0,.55)}

.logo{position:absolute;left:var(--sl);top:var(--st);height:calc(var(--u)*7);max-width:calc(var(--u)*26);object-fit:contain;filter:drop-shadow(0 calc(var(--u)*.3) calc(var(--u)*1) rgba(0,0,0,.45))}

/* the logo moved off a spot where the video shows a logo of its own */
#root.logo-left .logo{left:var(--sl);right:auto;transform:none}
#root.logo-right .logo{left:auto;right:var(--sr);transform:none}
#root.logo-center .logo{left:50%;right:auto;transform:translateX(-50%)}

/* person, cut out */
.person{position:absolute;object-fit:contain}
.l-big_face .person{filter:drop-shadow(0 0 calc(var(--u)*.9) var(--primary)) drop-shadow(0 calc(var(--u)*1) calc(var(--u)*3) rgba(0,0,0,.6))}
.l-sticker .person{filter:drop-shadow(calc(var(--u)*.9) 0 0 var(--text)) drop-shadow(calc(var(--u)*-.9) 0 0 var(--text)) drop-shadow(0 calc(var(--u)*.9) 0 var(--text)) drop-shadow(0 calc(var(--u)*-.9) 0 var(--text)) drop-shadow(0 calc(var(--u)*1.4) calc(var(--u)*2) rgba(0,0,0,.5))}

/* wide: person right, words left */
.s-wide .person{right:calc(var(--sr) * .6);bottom:0;height:96%;max-width:52%;object-position:right bottom}
.s-wide .words{left:var(--sl);top:var(--st);bottom:var(--sb);width:calc(50% - var(--sl))}
.s-wide.has-logo .words{top:calc(var(--st) + var(--u)*10)}
.s-wide.l-sticker .person{left:calc(var(--sl) * .6);right:auto;object-position:left bottom}
.s-wide.l-sticker .words{left:auto;right:var(--sr);width:calc(48% - var(--sr))}
.s-wide.l-sticker .words .in{text-align:right}
.s-wide.l-sticker .logo{left:auto;right:var(--sr)}

/* tall and square: words on top, person under them */
.s-tall .person,.s-square .person{left:0;right:0;margin:0 auto;bottom:0;width:100%;height:60%;object-position:center bottom}
.s-square .person{height:58%}
.s-tall .words,.s-square .words{left:var(--sl);right:var(--sr);top:var(--st);height:calc(40% - var(--st))}
.s-tall.has-logo .words,.s-square.has-logo .words{top:calc(var(--st) + var(--u)*9);height:calc(40% - var(--st) - var(--u)*9)}
.s-tall .words .in,.s-square .words .in{text-align:center}
.s-tall .logo,.s-square .logo{left:50%;transform:translateX(-50%)}

/* headline bar */
.bar{position:absolute;left:var(--sl);right:var(--sr);bottom:var(--sb);height:28%;background:var(--primary);border-radius:calc(var(--u)*1.2);box-shadow:0 calc(var(--u)*1) calc(var(--u)*3) rgba(0,0,0,.45);transform:rotate(-1.2deg)}
.bar .fit{inset:calc(var(--u)*2.2) calc(var(--u)*3)}
.bar .in{color:var(--on-primary);text-align:center}
.bar em{color:var(--accent)}
.has-badge .bar{right:max(var(--sr),calc(100% - var(--badge-x) + var(--u)*2))}
.s-tall .bar{height:20%}

/* clean cover: words and logo inside the safe band only */
.l-clean_cover .words{left:var(--sl);right:var(--sr);top:var(--st);height:22%}
.l-clean_cover.has-logo .words{top:calc(var(--st) + var(--u)*9)}
.l-clean_cover .words .in{text-align:center}
.l-clean_cover .logo{left:50%;transform:translateX(-50%)}
.l-clean_cover.s-wide .words{right:auto;width:60%}
.l-clean_cover.s-wide .words .in{text-align:left}
.l-clean_cover.s-wide .logo{left:var(--sl);transform:none}

/* before and after: two halves, side by side when wide, one over the other when tall */
.half{position:absolute;overflow:hidden}
.s-wide .half{top:0;bottom:0;width:50%}.s-wide .half.one{left:0}.s-wide .half.two{right:0}
.s-tall .half,.s-square .half{left:0;right:0;height:50%}.s-tall .half.one,.s-square .half.one{top:0}.s-tall .half.two,.s-square .half.two{bottom:0}
.half.one .frame{filter:saturate(.55) brightness(.85)}
.seam{position:absolute;background:var(--primary)}
.s-wide .seam{top:0;bottom:0;left:calc(50% - var(--u)*.6);width:calc(var(--u)*1.2)}
.s-tall .seam,.s-square .seam{left:0;right:0;top:calc(50% - var(--u)*.6);height:calc(var(--u)*1.2)}
.tag{position:absolute;top:var(--st);padding:calc(var(--u)*.8) calc(var(--u)*2);border-radius:calc(var(--u)*.8);font-weight:800;font-size:calc(var(--u)*5);text-transform:uppercase;background:var(--ink);color:#fff}
.half.two .tag{background:var(--primary);color:var(--on-primary)}
.s-wide .half.one .tag{left:var(--sl)}.s-wide .half.two .tag{right:var(--sr)}
.s-tall .tag,.s-square .tag{left:var(--sl)}
.s-tall .half.two .tag,.s-square .half.two .tag{top:calc(var(--u)*3)}
.has-logo.l-before_after .half.one .tag{top:calc(var(--st) + var(--u)*9)}
.band{position:absolute;left:var(--sl);right:var(--sr);bottom:var(--sb);height:22%;background:var(--ink);border-radius:calc(var(--u)*1.2);box-shadow:0 calc(var(--u)*1) calc(var(--u)*3) rgba(0,0,0,.45)}
.band .fit{inset:calc(var(--u)*2) calc(var(--u)*3)}
.band .in{color:#fff;text-align:center}
.has-badge .band{right:max(var(--sr),calc(100% - var(--badge-x) + var(--u)*2))}
.s-tall .band{height:14%;bottom:calc(50% - 7%)}.s-square .band{height:18%;bottom:calc(50% - 9%)}

/* big number: the number huge, the rest of the words under it, the person beside */
.l-big_number .number .in{-webkit-text-stroke:0;line-height:.9}
.s-wide.l-big_number .number{left:var(--sl);top:var(--st);height:58%;width:calc(50% - var(--sl))}
.s-wide.l-big_number.has-logo .number{top:calc(var(--st) + var(--u)*9);height:calc(58% - var(--u)*9)}
.s-wide.l-big_number .number.alone{bottom:var(--sb);height:auto}
.s-wide.l-big_number .sub{left:var(--sl);bottom:var(--sb);top:auto;height:calc(100% - 58% - var(--st) - var(--sb) - var(--u)*2);width:calc(50% - var(--sl))}
.s-tall.l-big_number .number,.s-square.l-big_number .number{top:var(--st);height:calc(30% - var(--st))}
.s-tall.l-big_number.has-logo .number,.s-square.l-big_number.has-logo .number{top:calc(var(--st) + var(--u)*9);height:calc(30% - var(--st) - var(--u)*9)}
.s-tall.l-big_number .sub,.s-square.l-big_number .sub{top:31%;height:10%}
.s-tall.l-big_number .number.alone,.s-square.l-big_number .number.alone{height:calc(40% - var(--st))}

/* point at it: the frame, a ring on the thing, an arrow from the words */
.pointer{position:absolute;inset:0;filter:drop-shadow(0 calc(var(--u)*.4) calc(var(--u)*1) rgba(0,0,0,.5))}
.s-wide.l-point_at .words{left:auto;right:var(--sr);top:var(--st);height:30%;width:calc(56% - var(--sr))}
.s-wide.l-point_at .words .in{text-align:right}
.s-wide.l-point_at .logo{left:var(--sl)}
.s-tall.l-point_at .words,.s-square.l-point_at .words{height:calc(24% - var(--st))}
.s-tall.l-point_at.has-logo .words,.s-square.l-point_at.has-logo .words{height:calc(24% - var(--st) - var(--u)*9)}

/* episode: a series cover, the number in a badge, the title low */
.fade{position:absolute;inset:0;background:linear-gradient(180deg,rgba(0,0,0,.35) 0%,rgba(0,0,0,0) 35%,color-mix(in srgb,var(--bg) 82%,transparent) 100%)}
.ep{position:absolute;right:var(--sr);top:var(--st);min-width:calc(var(--u)*20);padding:calc(var(--u)*1.6) calc(var(--u)*3);border-radius:calc(var(--u)*1.4);background:var(--primary);color:var(--on-primary);font-weight:900;font-size:calc(var(--u)*9);line-height:1;text-align:center;text-transform:uppercase;box-shadow:0 calc(var(--u)*1) calc(var(--u)*3) rgba(0,0,0,.45)}
.l-episode .words{left:var(--sl);right:var(--sr);bottom:var(--sb);height:34%}
.has-badge.l-episode .words{right:max(var(--sr),calc(100% - var(--badge-x) + var(--u)*2))}
.l-episode .words .in{text-align:left}
.s-tall.l-episode .words,.s-square.l-episode .words{height:26%}
.s-tall.l-episode .words .in,.s-square.l-episode .words .in{text-align:center}
.s-tall.l-episode .ep,.s-square.l-episode .ep{right:auto;left:50%;transform:translateX(-50%);top:auto;bottom:calc(var(--sb) + 28%)}
.s-tall.l-episode .logo,.s-square.l-episode .logo{left:50%;transform:translateX(-50%)}

/* a tall frame shown whole on the right of a wide picture: words keep left of it */
.frame-whole.l-headline_bar .bar,.frame-whole.l-episode .words{right:38%}
.frame-whole.l-episode .ep{right:38%}
"""

# Sizes each .fit box's words as large as fit, between data-max and data-min (in --u).
# Words that do not fit at the smallest size are reported in window.__overflow.
FIT_JS = """
window.__overflow = [];
function fitAll(){
  var u = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--u'));
  document.querySelectorAll('.fit').forEach(function(box){
    var inner = box.querySelector('.in');
    if (!inner || !inner.textContent.trim()) return;
    var lo = parseFloat(box.dataset.min) * u, hi = parseFloat(box.dataset.max) * u;
    var range = document.createRange();
    range.selectNodeContents(inner);
    function fits(size){
      inner.style.fontSize = size + 'px';
      if (inner.scrollWidth > box.clientWidth + 1 || inner.offsetHeight > box.clientHeight + 1) return false;
      // The letters themselves (their full height, not just the line) must stay in the box.
      var b = box.getBoundingClientRect(), t = range.getBoundingClientRect();
      return t.top >= b.top - 1 && t.bottom <= b.bottom + 1 && t.left >= b.left - 1 && t.right <= b.right + 1;
    }
    if (fits(hi)) return;
    if (!fits(lo)) { window.__overflow.push(box.className); return; }
    while (hi - lo > 0.5) { var mid = (lo + hi) / 2; if (fits(mid)) lo = mid; else hi = mid; }
    fits(lo);
  });
  window.__done = true;
}
window.addEventListener('load', function(){
  var fonts = document.fonts ? document.fonts.ready : Promise.resolve();
  var timeout = new Promise(function(r){ setTimeout(r, 8000); });
  Promise.race([fonts, timeout]).then(fitAll);
});
"""
