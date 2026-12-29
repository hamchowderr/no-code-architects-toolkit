# Branded thumbnails (`/v1/image/thumbnail`)

Only in this fork. Draws a thumbnail or cover from a still of the video, with the brand's colours, fonts and logo, once for each platform asked for. Pick the still with [`/v1/video/thumbnail/frames`](../video/thumbnail_frames.md), or send a video and a time.

## Layouts

| `layout` | What it looks like | Needs |
|---|---|---|
| `big_face` | The person cut out, large, over their own blurred frame, with the words big beside (wide) or above (tall) them | A person in the frame, `words` |
| `sticker` | The person cut out with a thick outline, on a flat brand background | A person in the frame, `words` |
| `headline_bar` | The whole frame with one bold bar of words in the brand's main colour | `words` |
| `clean_cover` | The whole frame with the logo, and the words if any, kept inside the safe area | Nothing else |
| `before_after` | Two pictures side by side (one over the other when tall), tagged Before and After, the words in a band | `words`, and the after picture: `after_frame_url`, `after_second`, or else the video at 90% of its length |
| `big_number` | The first word with a digit in it ("5", "$10K", "73%") huge in the main colour, the other words under it, the person cut out beside | A person in the frame, `words` with a number |
| `point_at` | The whole frame with a ring around one spot and an arrow to it from the words | `words`; `point` says where the ring goes (default right of the middle, a little low) |
| `episode` | A series cover: the frame fading into the background colour, the title low, the episode number in a badge | `words`; `episode` for the badge |

The person is cut out of the still with the same model as [`/v1/video/cutout`](../video/cutout.md). Wrap words in `*stars*` to draw them in the main colour (in the accent colour on a headline bar). Words are sized as large as fits their space and shrink to fit; words that do not fit at the smallest size are refused with a plain reason, never cut off.

## Platforms

| `platforms` item | Size made | Kept clear |
|---|---|---|
| `youtube` | 3840 x 2160 | 5% edges, the bottom 16%, and the corner where YouTube shows the length |
| `youtube_shorts` | 2160 x 3840 | Top 10%, bottom 18%, sides 8% |
| `youtube_podcast` | 3000 x 3000 | 6% edges |
| `instagram_reels` | 1080 x 1920 | Top 14%, bottom 16%: the profile grid shows only the middle 3:4 of a Reel cover |
| `tiktok` | 1080 x 1920 | Bottom 32% and right 14% (caption and buttons) |
| `facebook`, `linkedin` | 1920 x 1080 | 5% edges, bottom 8% |

YouTube's sizes are its [published recommendation](https://support.google.com/youtube/answer/72431) (3840 x 2160 for videos, 2160 x 3840 for Shorts, JPG or PNG, up to 50 MB). Keep every version of a YouTube [Test & Compare](https://support.google.com/youtube/answer/16391400) at full size: if one is under 1280 x 720, YouTube shrinks all of them to 854 x 480.

## Request

`POST /v1/image/thumbnail` with the `X-API-Key` header.

| Field | Type | Meaning |
|---|---|---|
| `frame_url` | string | The still to draw from. Send this or `video_url` |
| `video_url` | string | A video to take the still from. Without `second`, the best frames are picked as [`/v1/video/thumbnail/frames`](../video/thumbnail_frames.md) does |
| `second` | number | When to take the still |
| `times` | array of seconds | With `video_url` and no `second`: moments to consider as well, such as best moments |
| `layout` | string (required) | One of the layouts above |
| `layouts` | array | More layouts; version 2 uses the first, and so on, taking turns |
| `versions` | integer, 1 to 3 | How many versions to make, for YouTube Test & Compare (default 1). With picked frames each version gets a different frame, best first |
| `platforms` | array (required) | One or more of the platforms above |
| `words` | string, up to 12 words | The thumbnail's words |
| `brand` | object | `primary`, `accent`, `text`, `background` (`#rrggbb`), `heading_font`, `body_font` (font names; ones the toolkit lacks are fetched from Google Fonts), `logo_url`, `light_logo_url` (used on dark backdrops) |
| `text_style` | object | `all_caps` (default true), `outline` (default true), `weight` (600, 700, 800 or 900) |
| `face` | object | The face box from `/v1/video/thumbnail/frames`, to pick the person to cut out |
| `after_frame_url` | string | Before And After: the after picture |
| `after_second` | number | Before And After with `video_url`: when to take the after picture |
| `episode` | string, up to 10 letters, numbers, spaces, `#`, `.` or `-` | Episode: the badge, such as `EP 12` or `S2 E4` |
| `point` | object | Point At It: `x` and `y`, shares of the picture (0 to 1), where the ring goes |
| `png` | boolean | Also hand back a PNG of each picture |
| `webhook_url` | string | Send the answer here when done (recommended) |
| `id` | string | Your own id, sent back |

## Answer

```json
{"layout": "big_face", "images": [
  {"platform": "youtube", "label": "YouTube", "width": 3840, "height": 2160, "layout": "big_face", "version": 1, "time": 26.5,
   "url": "https://.../thumbnail_youtube.jpg",
   "boxes": {"words": {"x": 0.05, "y": 0.18, "width": 0.43, "height": 0.6}, "logo": {"x": 0.05, "y": 0.05, "width": 0.11, "height": 0.04}}}
]}
```

Each image also has `version`, the `layout` drawn and, when it came from the video, the `time` of its frame. `boxes` says where the words and logo ended up, as shares of the picture. When a video is sent and it already shows a logo of its own along the top, such as a show's corner logo, the brand logo never covers it: on a wide thumbnail it moves to the other top corner if that one is free, otherwise it is left off, and `boxes` then has no `logo`. A tall frame, such as one from a vertical clip, on a wide thumbnail is shown whole on the right over a blurred copy of itself in `clean_cover`, `headline_bar` and `episode`, with the words kept to its left, instead of being cropped to a band that cuts off the head. When the toolkit picked the frame itself and nobody is in it, a cut-out layout is drawn as a Headline Bar instead. A cut-out layout on a frame with nobody in it, Big Number words with no number, Before And After with no after picture, or words that do not fit, answer 400 with a plain message.

## Drawing

Pages are drawn by Chromium through Playwright: the toolkit uses the Chromium Playwright installed, or the one named in `HYPERFRAMES_BROWSER_PATH`, the same as [`/v1/video/motion`](../video/motion.md). Big sizes are drawn at half size with a 2x pixel ratio, so 4K stays sharp.
