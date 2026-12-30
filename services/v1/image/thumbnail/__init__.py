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

"""Branded thumbnails and covers made from a still of the video.

A layout (layouts.py) is an HTML page with blanks: the still, the person cut out of it
(cutout.cut_still), the words, the logo and the brand's colours and fonts. It is drawn
once per platform size with Chromium (the one Playwright or HyperFrames uses), and saved
as a JPEG (and a PNG when asked).

Each platform keeps a safe area clear: YouTube's length badge in the bottom-right corner,
the Instagram grid's 3:4 crop of a Reel cover, TikTok's caption and buttons. Words are
sized to fill their box and shrink to fit; words that still do not fit at the smallest
size are refused with a plain reason instead of being cut off.
"""

import logging
import os
import re
import shutil
import subprocess

from services.v1.video.cutout import CutoutError, cut_still
from services.v1.video.motion import find_browser

from .layouts import LAYOUTS, NEEDS_CUTOUT, NEEDS_WORDS, is_tall, page_html, split_number

logger = logging.getLogger(__name__)


class ThumbnailError(CutoutError):
    """A request that cannot be done as asked. The message is shown to the person."""


# name: (width, height, safe area as % of the side: top, right, bottom, left, label)
# Sizes are the platforms' published recommendations (checked 2026-11-29); see docs/image/thumbnail.md.
PLATFORMS = {
    "youtube": (3840, 2160, (5, 5, 16, 5), "YouTube"),
    "youtube_shorts": (2160, 3840, (10, 8, 18, 8), "YouTube Shorts"),
    "youtube_podcast": (3000, 3000, (6, 6, 6, 6), "YouTube podcast"),
    "instagram_reels": (1080, 1920, (14, 6, 16, 6), "Instagram Reels"),
    "tiktok": (1080, 1920, (10, 14, 32, 6), "TikTok"),
    "facebook": (1920, 1080, (5, 5, 8, 5), "Facebook"),
    "linkedin": (1920, 1080, (5, 5, 8, 5), "LinkedIn"),
}
# YouTube shows the video's length over this corner (share of width, height).
BADGE = {"youtube": (0.80, 0.84)}

COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
FONT = re.compile(r"^[A-Za-z0-9 ._-]{1,60}$")
DEFAULT_BRAND = {
    "primary": "#ffd400",
    "accent": "#ff3b30",
    "text": "#ffffff",
    "background": "#111111",
    "heading_font": "Roboto",
    "body_font": "Roboto",
}
MAX_WORDS = 12
RENDER_TIMEOUT_MS = 60000


def clean_brand(brand):
    brand = brand or {}
    out = dict(DEFAULT_BRAND)
    for key in ("primary", "accent", "text", "background"):
        if COLOR.match(brand.get(key) or ""):
            out[key] = brand[key]
    for key in ("heading_font", "body_font"):
        if FONT.match(brand.get(key) or ""):
            out[key] = brand[key]
    return out


def is_dark(color):
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b < 140


def render_size(width, height):
    """Chromium draws at half size with a 2x pixel ratio above 2000 px, so 4K stays sharp
    while the layout's sizes stay in a normal range."""
    scale = 2 if max(width, height) > 2000 else 1
    return width // scale, height // scale, scale


EPISODE = re.compile(r"^[A-Za-z0-9 #.-]{1,10}$")


def check_request(layout, platforms, words, after=None):
    if layout not in LAYOUTS:
        raise ThumbnailError(f"Unknown layout '{layout}'. Layouts: {', '.join(sorted(LAYOUTS))}.")
    unknown = [p for p in platforms if p not in PLATFORMS]
    if unknown:
        raise ThumbnailError(f"Unknown platform '{unknown[0]}'. Platforms: {', '.join(PLATFORMS)}.")
    if not platforms:
        raise ThumbnailError("Name at least one platform.")
    count = len((words or "").replace("*", " ").split())
    if layout in NEEDS_WORDS and count == 0:
        raise ThumbnailError(f"The {LAYOUTS[layout]} layout needs words.")
    if count > MAX_WORDS:
        raise ThumbnailError(f"Thumbnails hold at most {MAX_WORDS} words; these have {count}.")
    if layout == "big_number" and split_number(words)[0] is None:
        raise ThumbnailError("The Big Number layout needs a number in the words, such as 5, $10K or 73%.")
    if layout == "before_after" and not after:
        raise ThumbnailError("The Before And After layout needs a second picture: the after.")


def _launch(playwright):
    browser = find_browser()
    args = ["--no-sandbox", "--disable-dev-shm-usage", "--font-render-hinting=none"]
    if browser:
        return playwright.chromium.launch(executable_path=browser, args=args)
    return playwright.chromium.launch(args=args)


def logo_side(layout, width, height, taken=()):
    """Where the team logo goes on a thumbnail of this size: "left", "center" or "right"
    along the top, or None to leave it off. `taken` holds the spots where the video shows a
    logo of its own (frames.logo_spots): the team logo never covers it, moving to the other
    top corner of a wide thumbnail when that one is free, and left off otherwise."""
    wide = width > height * 1.2
    if not wide:
        side = "center"
    else:
        side = "right" if layout == "sticker" else "left"
    if side not in taken:
        return side
    other = {"left": "right", "right": "left"}.get(side)
    return other if other and other not in taken else None


def make_thumbnails(frame_path, work_dir, layout, platforms, words="", brand=None, logo_path=None,
                    light_logo_path=None, text_style=None, png=False, face=None, fallback_layout=None,
                    after_path=None, episode=None, point=None, logo_taken=()):
    """Draws `layout` for each platform. Returns [{platform, label, width, height, layout, boxes, jpg, png?}].

    `fallback_layout` is drawn instead when `layout` cuts the person out and nobody is in
    the frame (for frames we picked ourselves, where the person had no say).
    `after_path` is the second picture of Before And After, `episode` the badge of Episode
    ("12", "S2 E4") and `point` the (x, y) share of the picture Point At It circles."""
    check_request(layout, platforms, words, after_path)
    brand = clean_brand(brand)
    os.makedirs(work_dir, exist_ok=True)
    assets = {"frame": "frame.jpg"}
    shutil.copy(frame_path, os.path.join(work_dir, "frame.jpg"))

    person = None
    if layout in NEEDS_CUTOUT:
        person = cut_still(frame_path, os.path.join(work_dir, "person.png"), face=face)
        if person is None and fallback_layout and fallback_layout not in NEEDS_CUTOUT:
            return make_thumbnails(frame_path, work_dir, fallback_layout, platforms, words, brand, logo_path,
                                   light_logo_path, text_style, png, face, after_path=after_path,
                                   episode=episode, point=point, logo_taken=logo_taken)
        if person is None:
            raise ThumbnailError(
                f"Nobody could be found in this frame, and the {LAYOUTS[layout]} layout cuts the person out. "
                "Pick a frame with a person in it, or use the Headline Bar or Clean Cover layout."
            )
        assets["person"] = "person.png"

    if after_path:
        shutil.copy(after_path, os.path.join(work_dir, "after.jpg"))
    extra = {"frame_tall": is_tall(*frame_size(frame_path))}
    if episode and EPISODE.match(str(episode)):
        extra["episode"] = str(episode)
    if point:
        extra["point"] = (min(1.0, max(0.0, float(point["x"]))), min(1.0, max(0.0, float(point["y"]))))

    dark_backdrop = layout != "sticker" or is_dark(brand["background"])
    chosen_logo = (light_logo_path if (dark_backdrop and light_logo_path) else None) or logo_path or light_logo_path
    if chosen_logo:
        ext = os.path.splitext(chosen_logo)[1].lower() or ".png"
        shutil.copy(chosen_logo, os.path.join(work_dir, "logo" + ext))
        assets["logo"] = "logo" + ext

    from playwright.sync_api import sync_playwright

    results = []
    with sync_playwright() as p:
        browser = _launch(p)
        try:
            for name in platforms:
                width, height, safe, label = PLATFORMS[name]
                cw, ch, scale = render_size(width, height)
                side = logo_side(layout, cw, ch, logo_taken) if assets.get("logo") else None
                drawn = assets if side else {k: v for k, v in assets.items() if k != "logo"}
                html = page_html(layout, cw, ch, safe, BADGE.get(name), words, brand, drawn, person,
                                 text_style or {}, dict(extra, logo_side=side))
                page_path = os.path.join(work_dir, f"{name}.html")
                with open(page_path, "w", encoding="utf-8") as f:
                    f.write(html)
                page = browser.new_page(viewport={"width": cw, "height": ch}, device_scale_factor=scale)
                try:
                    page.goto("file://" + page_path, wait_until="load", timeout=RENDER_TIMEOUT_MS)
                    page.wait_for_function("window.__done === true", timeout=RENDER_TIMEOUT_MS)
                    overflow = page.evaluate("window.__overflow")
                    if overflow:
                        raise ThumbnailError(
                            f"The words do not fit on the {label} thumbnail, even at the smallest size. Use fewer or shorter words."
                        )
                    out = {"platform": name, "label": label, "width": width, "height": height, "layout": layout,
                           "boxes": page.evaluate(BOXES_JS)}
                    png_path = os.path.join(work_dir, f"thumbnail_{name}.png")
                    page.screenshot(path=png_path, type="png")
                    jpg_path = os.path.join(work_dir, f"thumbnail_{name}.jpg")
                    _to_jpeg(png_path, jpg_path)
                    out["jpg"] = jpg_path
                    if png:
                        out["png"] = png_path
                    results.append(out)
                finally:
                    page.close()
        finally:
            browser.close()
    logger.info("Thumbnails: layout %s, %s", layout, ", ".join(r["platform"] for r in results))
    return results


# Where the words (the ink, not their box) and the logo ended up, as shares of the picture.
BOXES_JS = """() => {
  const W = innerWidth, H = innerHeight, out = {};
  const share = r => ({x: r.left / W, y: r.top / H, width: r.width / W, height: r.height / H});
  const ink = document.querySelectorAll('.fit .in');
  if (ink.length) {
    const rects = [];
    ink.forEach(el => { if (el.textContent.trim()) { const range = document.createRange(); range.selectNodeContents(el);
      for (const r of range.getClientRects()) if (r.width && r.height) rects.push(r); } });
    if (rects.length) {
      const l = Math.min(...rects.map(r => r.left)), t = Math.min(...rects.map(r => r.top));
      const r = Math.max(...rects.map(r => r.right)), b = Math.max(...rects.map(r => r.bottom));
      out.words = share({left: l, top: t, width: r - l, height: b - t});
    }
  }
  const logo = document.querySelector('.logo');
  if (logo) out.logo = share(logo.getBoundingClientRect());
  return out;
}"""


def frame_size(path):
    """A still's width and height."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
         "-of", "csv=p=0", path],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    width, height = out.split(",")[:2]
    return int(width), int(height)


def _to_jpeg(png_path, jpg_path):
    result = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", png_path, "-q:v", "2", "-pix_fmt", "yuvj444p", jpg_path],
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError("FFmpeg could not save the thumbnail as a JPEG.")


def still_at(video_path, second, out_path):
    """Saves the video's picture at `second` as a JPEG (the last picture if `second` is past the end)."""
    from services.v1.video.cutout import probe

    duration = probe(video_path)["duration"]
    at = max(0.0, min(float(second), duration - 0.05))
    result = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-ss", f"{at:.3f}", "-i", video_path, "-frames:v", "1", "-q:v", "2", out_path],
        capture_output=True,
    )
    if result.returncode != 0 or not os.path.exists(out_path):
        raise ThumbnailError("No picture could be taken from the video at that time.")
    return out_path


def job_named(path, job_id, *parts):
    """Renames a finished file so its name carries the job (and version), as stored files
    are kept under their file name: "<job>_v1_thumbnail_youtube.jpg"."""
    folder, name = os.path.split(path)
    named = os.path.join(folder, "_".join([str(job_id), *parts, name]))
    os.replace(path, named)
    return named
