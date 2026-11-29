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
}
NEEDS_CUTOUT = ("big_face", "sticker")
NEEDS_WORDS = ("big_face", "sticker", "headline_bar")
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


def page_html(layout, width, height, safe, badge, words, brand, assets, person, text_style):
    """The whole page for one layout at one size. `safe` is (top, right, bottom, left) in %
    of the matching side; `badge` is where YouTube's length badge starts, or None."""
    shape = "wide" if width > height * 1.2 else ("tall" if height > width * 1.2 else "square")
    unit = min(width, height) / 100.0
    top, right, bottom, left = safe
    upper = text_style.get("all_caps", True)
    outline = text_style.get("outline", True)
    weight = int(text_style.get("weight", 900))
    logo = assets.get("logo")
    words = words_html(words)
    body = BODIES[layout](shape, words, logo, person)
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
<body><div id="root" class="l-{layout} s-{shape}{' has-logo' if logo else ''}{' has-badge' if badge else ''}">{body}</div>
<script>{FIT_JS}</script></body></html>
"""


def _logo(logo):
    return f'<img class="logo" src="{logo}" alt="">' if logo else ""


def _person(person):
    if not person:
        return ""
    return '<img class="person" src="person.png" alt="">'


def big_face(shape, words, logo, person):
    return f"""
<img class="frame blur" src="frame.jpg" alt=""><div class="tint"></div>
{_person(person)}
<div class="words fit" data-max="22" data-min="5"><div class="in">{words}</div></div>
{_logo(logo)}"""


def sticker(shape, words, logo, person):
    return f"""
<div class="flat"></div>
{_person(person)}
<div class="words fit" data-max="22" data-min="5"><div class="in">{words}</div></div>
{_logo(logo)}"""


def headline_bar(shape, words, logo, person):
    return f"""
<img class="frame" src="frame.jpg" alt=""><div class="shade"></div>
<div class="bar"><div class="fit" data-max="14" data-min="4"><div class="in">{words}</div></div></div>
{_logo(logo)}"""


def clean_cover(shape, words, logo, person):
    text = f'<div class="words fit" data-max="10" data-min="3.5"><div class="in">{words}</div></div>' if words else ""
    return f"""
<img class="frame" src="frame.jpg" alt=""><div class="shade"></div>
{text}
{_logo(logo)}"""


BODIES = {"big_face": big_face, "sticker": sticker, "headline_bar": headline_bar, "clean_cover": clean_cover}


CSS = """
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:var(--w);height:var(--h);overflow:hidden;background:var(--bg)}
#root{position:relative;width:var(--w);height:var(--h);overflow:hidden;font-family:var(--head),"Roboto","Liberation Sans",sans-serif;color:var(--text)}
img{display:block}
.frame{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.frame.blur{filter:blur(calc(var(--u)*1.4)) brightness(.62) saturate(1.15);transform:scale(1.08)}
.tint{position:absolute;inset:0;background:var(--bg);opacity:.32}
.shade{position:absolute;inset:0;background:linear-gradient(180deg,rgba(0,0,0,.28) 0%,rgba(0,0,0,0) 30%,rgba(0,0,0,0) 62%,rgba(0,0,0,.42) 100%)}
.flat{position:absolute;inset:0;background:radial-gradient(circle at 70% 40%,color-mix(in srgb,var(--primary) 38%,var(--bg)) 0%,var(--bg) 70%)}

.fit{position:absolute;overflow:hidden;display:flex;align-items:center}
.fit .in{width:100%;font-weight:var(--weight);text-transform:var(--case);line-height:.98;letter-spacing:-.01em;overflow-wrap:normal;word-break:keep-all}
.fit em{font-style:normal;color:var(--primary)}
.words .in{-webkit-text-stroke:var(--stroke) var(--ink);paint-order:stroke fill;text-shadow:0 calc(var(--u)*.5) calc(var(--u)*2) rgba(0,0,0,.55)}

.logo{position:absolute;left:var(--sl);top:var(--st);height:calc(var(--u)*7);max-width:calc(var(--u)*26);object-fit:contain;filter:drop-shadow(0 calc(var(--u)*.3) calc(var(--u)*1) rgba(0,0,0,.45))}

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
