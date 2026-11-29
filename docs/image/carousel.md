# Carousels (`/v1/image/carousel`)

Only in this fork. Draws a carousel: a short list of slides in one layout, with the brand filled in. It saves a PNG per slide for Instagram and one PDF with a page per slide for LinkedIn document posts.

Everything runs on the toolkit itself. Each slide is written as HTML and drawn in the Chromium the toolkit already has for motion pieces and web page screenshots. No outside service is used.

## How it works

1. Pictures named in the request (slide pictures, the headshot, the logo) are downloaded.
2. All slides are laid out on one page and drawn in Chromium with the fonts installed on the toolkit.
3. Words too long for a slide are made smaller, down to half their size, until they fit. A slide that still does not fit is refused with its number (`Slide 4 has too many words to fit. Shorten it.`), so nothing is ever cut off.
4. Each slide is saved as a PNG, and all of them are printed into one PDF of the same page size.

## Request

`POST /v1/image/carousel` with the `X-API-Key` header.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `slides` | array, 1 to 20 (required) | | The slides, in order; see below |
| `layout` | `headline`, `frame-above`, `full-bleed`, `notebook`, `magazine`, `minimal-dark` | `headline` | How the slides look |
| `size` | `"4:5"` (1080 by 1350), `"1:1"` (1080 by 1080) | `"4:5"` | Slide size; Instagram crops every slide to the first one's shape, so a carousel has one size |
| `brand` | object | `{}` | See below |
| `show` | object | all `true` | `footer` (name, handle, headshot or logo), `numbers` (3/8), `progress` (a thin bar at the foot), `swipe` (a swipe hint on the hook slide) |
| `formats` | any of `"png"`, `"pdf"` and `"zip"` | `["png", "pdf"]` | What to save. `zip` also puts every slide's PNG in one zip file, to download them all at once |
| `webhook_url` | string | | Run in the queue and post the result here |
| `id` | string | | Your own id, sent back |

### A slide

| Field | Used by | Meaning |
|---|---|---|
| `kind` (required) | | `hook`, `point`, `list`, `quote`, `number` or `cta` |
| `title` | all | The big line (the quote itself on a `quote` slide), up to 200 characters |
| `body` | hook, point, number, cta | Smaller words under it, up to 500 characters |
| `kicker` | hook, point, cta | A short label above the title, such as "Tip one" |
| `items` | list | Up to 6 items, numbered for you |
| `number` | number | The big number, such as `7` or `40%` |
| `who` | quote | Who said it |
| `image` | all | A picture: on the top half (`frame-above` and most layouts) or filling the slide under a dark fade (`full-bleed`) |

Line breaks in `title` and `body` are kept.

### Brand

| Field | Meaning |
|---|---|
| `primary` | Brand colour (`#RRGGBB`). The `headline` layout paints the slide with it; the others use it as the accent |
| `accent` | A second colour for numbers, labels and the progress bar; `primary` when left out |
| `background`, `text` | Page and word colours for `frame-above` |
| `heading_font`, `body_font` | Installed font names; each layout has its own when left out |
| `logo`, `headshot` | Picture addresses for the footer; the headshot is shown round |
| `name`, `handle` | Shown in the footer; the handle is also the button on the `cta` slide |

The words colour on the brand colour is picked for contrast. An accent too close to the background's lightness is swapped for the words colour, so it never vanishes.

## Response

```json
{
  "slides": ["https://…/<job>_slide-01.png", "https://…/<job>_slide-02.png"],
  "pdf_url": "https://…/<job>_carousel.pdf",
  "zip_url": null,
  "count": 2,
  "width": 1080,
  "height": 1350,
  "layout": "frame-above",
  "scales": [1, 0.84]
}
```

`zip_url` is the zip of the slides when `formats` asked for one, else `null`. Every file is named after the job.

`scales` says how much each slide's words were made smaller to fit (1 = not at all).

`GET /v1/image/carousel/catalog` lists the layouts, slide kinds, sizes and the most slides, so a dashboard can check the toolkit is current.

## Running it

The Docker image has what it needs: Playwright's Chromium and the fonts in `fonts/`. Elsewhere, the browser is found automatically (Playwright's own, or `/usr/bin/chromium` or `/usr/bin/google-chrome`), or set `CAROUSEL_BROWSER_PATH` to a Chromium or Chrome.
