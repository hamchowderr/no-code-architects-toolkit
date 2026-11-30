# Motion graphics and sound effects (`/v1/video/motion`)

Only in this fork. Lays designed motion pieces (lower thirds, title cards, keyword slams, stat cards, chapter cards, follow cards, quotes, transitions, a logo) and sound effects over a video.

Everything runs on the toolkit itself. The pieces are drawn by [HyperFrames](https://github.com/heygen-com/hyperframes) (Apache-2.0) in the Chromium the toolkit already has, animated with plain CSS. Sounds are CC0 (see `services/v1/video/motion/sounds/LICENSE.md`). No outside service is used.

## How it works

1. All the pieces of a request are laid end to end on one see-through "sheet" and drawn in one go (ProRes 4444 with alpha). Only the seconds that have a piece are drawn, so a long video with a few pieces is quick.
2. FFmpeg cuts each piece back out of the sheet and lays it over the video at its time.
3. Each piece plays a sound as it comes in (unless told not to). Extra sounds can be placed on their own. Sounds are mixed under the video's own sound without changing its loudness.

A request with only sounds keeps the picture as it is (no re-encode).

### Your own sounds

A brand's own whoosh or sound logo goes in as `sound_url`, on a sound effect or on a piece. For example, a sound logo over the first two seconds with the logo piece:

```json
{
  "video_url": "https://example.com/talk.mp4",
  "pieces": [{"type": "logo", "start": 0, "image": "https://example.com/logo.png", "sound": null}],
  "sounds": [{"sound_url": "https://example.com/sound-logo.wav", "at": 0, "duration": 2}]
}
```

The file can be any sound or video file FFmpeg reads. A file with no sound in it is refused.

### Designs of lower thirds, titles, chapters, follow cards, quotes and the logo

`design` changes how a lower third, title, chapter, follow card, quote or logo is laid out. The colours, font and weight still come from `style`. Leave it out for the first design in each list.

| `type` | `design` |
|---|---|
| `lower_third` | `bar` (name over a line in the accent colour), `box` (name on an accent box, role on a dark one), `line` (an accent line down the left), `pill` (name and role on a dark rounded pill), `news` (a dark strip across the frame) |
| `title` | `stack` (small line on an accent tag over a big title), `box` (title on an accent box), `outline` (hollow letters), `underline` (a thick accent line under the title), `frame` (accent lines above and below) |
| `chapter` | `band` (a band of the accent colour across the frame), `corner` (a small accent card low on the left), `line` (a thin accent line under the words) |
| `follow` | `card` (a white card with an accent button), `dark` (a dark card), `pill` (a small rounded pill with the handle and button), `full` (an end screen: the whole frame dark, the handle, line and button big in the middle) |
| `quote` | `card` (a dark box), `big` (large serif words with no box), `accent` (a box in the accent colour), `line` (an accent line down the left, no box) |
| `logo` | `corner` (small, top right), `sting` (an opening: the logo alone over the whole frame, with a line in the accent colour under it), `center` (big in the middle over the video) |

A design a type does not have is refused.

### Behind the speaker

A piece with `"layer": "behind"` is drawn between the background and the person, so big words, a rising graph or a doodle sit behind their head. This needs the speaker's mask from [`/v1/video/cutout`](cutout.md): pass it as `mask_url`. Without one, the toolkit cuts the speaker out first and sends the mask back as `mask_url`, so keep it with the video for the next request.

The same mask draws outlines around the person (`outlines`): a thin hand-drawn line that redraws itself a few times a second (`sketch`, the default) or a solid ring hugging them (`sticker`). Punch-ins (`zooms`) work on any video and need no mask.

### Speaker effects

`speaker` effects are short moments built from the mask, drawn by FFmpeg before any piece, outline or move (so those go on top). Each covers its own window and eases in and out; the rest of the video is untouched.

| `style` | What it does | Default length | Options |
|---|---|---|---|
| `echo` | Tinted copies of the speaker's head and shoulders fan out to both sides, one after another, while the room dims | 2.5 s | `count` 1 to 5 (default 3), `color` (default `#7c5cff`) |
| `focus` | A rack focus: the room goes soft while the speaker stays sharp, or with `"target": "speaker"` the speaker goes soft over a sharp room | 2.5 s | `target`: `room` (default) or `speaker` |
| `lineup` | Smaller copies of the speaker slide out to both sides, each playing a beat behind the last | 2.5 s | `count` 2 to 6, in pairs (default 4) |
| `layers` | The shot comes apart: the room drops back as a card on a plain colour, two glass panes with pale copies of the speaker hang between, and the speaker stays in front | 3 s | `color` behind the card (default `#14141c`) |
| `double` | A double exposure: the speaker on a plain colour, their face their own, a picture showing through them from the chin down | 3 s | `image` (a picture link; without one, their own room, softened), `color` (default `#efe9df`) |

## Request

`POST /v1/video/motion` with the `X-API-Key` header.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `video_url` | string (required) | | The video |
| `pieces` | array, up to 120 | `[]` | Motion pieces, see below |
| `sounds` | array, up to 400 | `[]` | Sound effects on their own: `{sound or sound_url, at, volume?, duration?}`. `sound` is a built-in sound's name; `sound_url` is a link to your own sound file instead (up to 20 different files per video). `volume` is 0 to 2. `duration` cuts the sound short after that many seconds, with a quick fade |
| `style.look` | `"bold"`, `"clean"`, `"editorial"`, `"neon"` | `"bold"` | How the pieces look |
| `style.accent` | `#rrggbb` | `#46e5b7` | Accent colour (use the brand colour) |
| `style.text` | `#rrggbb` | `#ffffff` | Text colour |
| `style.font` | font name | look's font | Any font installed on the toolkit or on Google Fonts |
| `mask_url` | string | | The speaker's mask from `/v1/video/cutout`. Only used by behind pieces, outlines, mask camera moves and speaker effects |
| `outlines` | array, up to 50 | `[]` | Outlines around the person: `{start?, duration?, style?, color?, width?}`. `style` is `sketch` (default) or `sticker`. No `duration` runs to the end. `width` is a percent of the frame's short side (0.3 to 4; default 0.45 for sketch, 1.4 for sticker), `color` defaults to white |
| `zooms` | array, up to 200 | `[]` | Camera moves: `{start, duration, style?, scale?, focus_y?}`. `style`: `punch` (default, a quick push in), `through` (a push into the face that speeds up and blurs at its end, for a cut; default scale 2.4), `dolly` (the room pushes in behind the speaker while they stay the same size) `pop` (the video shrinks to a card on a dark, blurred room and the speaker breaks out over its top edge), `inset` (a picture from `image`, such as an app screen, fills the frame and the speaker stands small at its bottom; `scale` 0.25 to 1, default 0.55), `paper` (the room turns to plain paper behind the speaker, with behind pieces still showing) or `pullout` (the whole video pulls back from full frame to a card on the picture in `image`). `dolly`, `pop`, `inset` and `paper` need the speaker's mask: the room behind them is painted in from one still. `scale` 1 to 2.5 (default 1.3). `focus_y` is how far down the frame to zoom into, 0 (top) to 1 (bottom), default 0.35. Moves cannot overlap |
| `speaker` | array, up to 50 | `[]` | Speaker effects: `{style, start, duration?, count?, color?, target?, image?}`, see above. Need the speaker's mask. Effects cannot overlap; lengths are kept between 0.8 and 12 seconds |
| `sound_volume` | number, 0 to 2 | `1` | Scales every sound; `0` mutes them all |
| `piece_sounds` | boolean | `true` | Whether pieces play their own sound |
| `webhook_url` | string | | Send the answer here when done (recommended) |
| `id` | string | | Your own id, sent back |

### Pieces

Each piece is `{type, start, block?, fields?, duration?, title?, subtitle?, image?, images?, items?, shape?, design?, x?, y?, layer?, sound?}`. `start` is seconds into the video. `layer` is `"front"` (default) or `"behind"`. `duration` is kept between the type's shortest and longest and inside the video. `sound` picks another sound, or `null` for none. `sound_url` plays your own sound file instead, even when `piece_sounds` is off.

| `type` | `title` | `subtitle` | Length (default, shortest to longest) | Sound |
|---|---|---|---|---|
| `lower_third` | Name | Role | 4 s (2 to 10) | slide |
| `title` | Title | Small line above it | 2.8 s (1.2 to 8) | impact |
| `keyword` | One word or a few | | 1.2 s (0.5 to 4) | pop |
| `stat` | A figure such as `40%` or `$12k` (a plain whole number counts up) | What it is | 3 s (1.5 to 8) | ding |
| `chapter` | Chapter name | Small line, such as "Chapter 2" | 2.4 s (1.2 to 6) | whoosh |
| `follow` | Handle | Call to action | 4 s (2 to 10) | pop |
| `quote` | The quote | Who said it | 4.5 s (2 to 12) | thud |
| `transition` | | | 0.7 s (0.4 to 1.5) | whoosh |
| `logo` | | | 3 s (1 s to the whole video). Needs `image` (a link to the logo) | ding |
| `big_text` | A magazine-cover name across the top: tall white serif capitals (Playfair Display) sized to fill the width. `"look": "glass"` draws heavy chrome letters instead | Small line above it | 3 s (1 s to the whole video). `y` sets the top in percent; behind the speaker with a mask, it drops so the head covers the bottom of the letters | impact |
| `graph` | Pill at the end of the line, such as `10X` | | 3.5 s (2 to 10). A thin line in the accent colour with a soft glow under it, creeping then shooting up. `items`: up to 6 labels along the top (default `JAN` to `JUN`) | riser |
| `doodle` | | | 2.5 s (1 s to the whole video). `shape`: `crown`, `star`, `heart`, `arrow`, `burst` or `circle`. `x`, `y` place its centre in percent; behind the speaker with a mask and no place given, it goes just above their head | pop |
| `checklist` | Small heading | | 4 s (2 to 12). A dark glass card with a count (`1 of 3`) and a progress bar; `items`: up to 6 lines, each typed in and ticked in turn while the rest wait as grey bars | tick |
| `cards` | | | 3 s (1.5 to 10). `items`: up to 6 short lines, such as comments, shown as white cards that pop in down the sides | pop |
| `wall` | | | 3 s (1.5 to 10). `images`: up to 9 pictures (links) that land one by one as a wall of tiles; put it behind the speaker | pop |
| `phone` | | | 3 s (1.5 to 10). `images`: 1 picture shown on a phone that slides up | slide |
| `orbit` | | | 3.5 s (2 to 10). `images`: up to 6 pictures that circle the speaker, passing behind and in front of them (needs the mask) | whoosh |
| `ransom` | Short words, such as `100%` | | 2.5 s (1 to 8). Cut-out letters, each on its own paper scrap | click |
| `waveform` | | | 3 s (1 to 10). A sound wave in the accent colour across the frame | none |

Sounds: `click`, `ding`, `impact`, `pop`, `riser`, `slide`, `thud`, `tick`, `whoosh`.

More sounds, from SoundKit (CC0), for sound kits that swap the set above for another: `accelerating-cinematic-riser`, `aggressive-braam`, `airy-shimmer-riser`, `bamboo-swoosh-3`, `bright-notification-chime`, `bubble-pop-ui-tap`, `camera-shutter-snap`, `cinematic-braam`, `cinematic-tension-riser`, `clean-mouth-pop`, `cute-ui-confirm`, `deep-bass-thump`, `digital-click`, `digital-glitch-hit`, `drop-1`, `fast-ascend-riser`, `fast-cloth-swish`, `fast-cloth-whoosh`, `filtered-sci-fi-riser`, `glass-ding`, `glitchy-digital-hit`, `glitchy-robotic-whoosh`, `hit-4`, `light-rope-whoosh`, `low-bubble-pop`, `mouse-click-crisp`, `muffled-sub-drop`, `party-popper-pop-with-air-rush`, `plastic-swipe-whoosh`, `punch-swish`, `sci-fi-glitch-blip`, `sci-fi-success-chime`, `select-1`, `short-pop`, `sliding-trailer-whoosh`, `soft-ui-button-click`, `soft-ui-tap`, `space-swoosh`, `swipe-ui-transition`, `tick-1`, `toggle-1`, `ui-click`, `warm-piano-bell`.

Some sounds hit a little after they start (a whoosh peaks, a riser builds). For those the toolkit starts the file early, so the hit lands on the time asked for; `GET /v1/video/motion/catalog` lists each one's hit point in seconds under `sync`.

`GET /v1/video/motion/catalog` lists the piece types, looks and sounds this toolkit has.

### Blocks: pieces sent as their own HTML

A piece with `"type": "block"` brings its own design, so a new effect needs no new toolkit. It is drawn on the same sheet as the pieces above, behind or in front of the speaker like any of them.

```json
{
  "type": "block",
  "start": 2,
  "block": {
    "name": "Name Tag",
    "seconds": 3,
    "sound": "pop",
    "html": "<style>.tag{position:absolute;left:var(--side);bottom:var(--lt-bottom);background:{{color}};color:var(--ink);font:800 calc(var(--u)*5) var(--font);padding:calc(var(--u)*1) calc(var(--u)*2);animation:in .4s ease-out var(--t0) both}@keyframes in{from{transform:translateY(40%);opacity:0}}</style><div class='tag'>{{name}}</div>",
    "fields": [{"name": "name", "kind": "text"}, {"name": "color", "kind": "color", "default": "#46e5b7"}]
  },
  "fields": {"name": "Ana Silva"}
}
```

- `block.html` is a piece of HTML with one `<style>` at its top level. `{{field}}` fills in a field; `{{#list}}...{{item}}...{{/list}}` repeats for each item of an `items` field (`{{i}}` is its number, from 0).
- `block.fields` names each field and its `kind`: `text`, `number`, `color` (`#rrggbb`), `font` (a font name), `image` or `logo` (a picture's link, fetched by the toolkit), or `items` (a list of up to 12 lines). A field may have a `default`, and `"optional": true` lets it be empty. `fields` on the piece holds the values.
- `block.seconds` is the default length (3 s if left out; 0.3 s to 600 s), and `block.sound` the sound it plays (none if left out).
- In its CSS, `:scope` is the piece itself. The block can use the sheet's CSS variables: `--u` (1% of the frame's short side), `--accent`, `--text`, `--ink`, `--font` (from `style`), `--d` (the piece's length), `--t0` (always `0s`), `--side` and `--lt-bottom` (the safe margins), and the `.tall` class on a vertical frame.

What a block may not do, so a block from anyone is safe to draw:

- Animate with plain CSS only: no `<script>`, no `on...` attributes, no `<iframe>`, `<video>`, `<audio>`, `<link>` or forms.
- Fetch nothing: links (`src`, `href`, `url()`) are a picture field (`{{photo}}`), a `data:image/` picture or `#id`. `@import` and other links are refused.
- Put only colour, font, number and picture fields in its CSS, never words.
- Close its tags in order and keep `<style>` at the top level.

Each block's CSS is kept to its own piece (`@scope`) and its `@keyframes` are renamed, so two blocks can share class or animation names. A block that breaks a rule is refused with a 400 that says which rule. `GET /v1/video/motion/catalog` lists the field kinds under `blocks`.

## Example

```json
{
  "video_url": "https://example.com/talk.mp4",
  "style": {"look": "bold", "accent": "#ff2a6d"},
  "pieces": [
    {"type": "title", "start": 0.2, "title": "How we film in caves", "subtitle": "Episode 4"},
    {"type": "lower_third", "start": 3, "title": "Jeanette Epps", "subtitle": "NASA astronaut"},
    {"type": "stat", "start": 11, "title": "6 days", "subtitle": "underground"},
    {"type": "follow", "start": 28, "title": "@yourchannel", "subtitle": "More every week"}
  ],
  "sounds": [{"sound": "riser", "at": 17.6}],
  "webhook_url": "https://example.com/hook"
}
```

Behind the speaker, with a sketch outline and a punch-in:

```json
{
  "video_url": "https://example.com/talk.mp4",
  "mask_url": "https://example.com/talk_mask.mp4",
  "style": {"accent": "#ffcf3f"},
  "pieces": [
    {"type": "big_text", "start": 0.3, "title": "Takewon", "layer": "behind"},
    {"type": "doodle", "start": 3.2, "shape": "crown", "layer": "behind"},
    {"type": "graph", "start": 6, "title": "10X", "items": ["Jan", "Feb", "Mar", "Apr"], "layer": "behind"},
    {"type": "checklist", "start": 9.4, "title": "Ready to post", "items": ["Cut the pauses", "Add the captions", "Ready to post"]}
  ],
  "outlines": [{"start": 3, "duration": 3, "color": "#ffffff"}],
  "zooms": [{"start": 7.5, "duration": 1.5, "scale": 1.25}]
}
```

## Answer

```json
{"file_url": "https://.../<job>_motion.mp4", "pieces": 4, "behind": 0, "outlines": 0, "zooms": 0, "speaker": 0, "sounds": 5, "duration": 32.6, "width": 1080, "height": 1920, "seconds": 64.2}
```

When the toolkit had to cut the speaker out itself, the answer also has `mask_url`.

A request that cannot be done (nothing inside the video, a piece with no words, overlapping punch-ins, a file with no picture) answers 400 with a plain message.

Phone videos filmed on their side are turned the right way up first, so the pieces are drawn for the frame people see.

## Speed

On 4 CPUs, drawing takes roughly 3 seconds per second of graphics, plus about 10 seconds to start. Nine pieces on a 33-second tall video took about 85 seconds.

Speaker effects take about 4 to 10 seconds per effect on a tall 1080 by 1920 video, plus one extra encode of the video.

## Setup

The Docker image installs Node.js and `hyperframes@0.9.70`. HyperFrames uses Playwright's Chromium (found automatically, or set `HYPERFRAMES_BROWSER_PATH`). Fonts named in `style.font` that are not installed are fetched from Google Fonts on first use and cached.
