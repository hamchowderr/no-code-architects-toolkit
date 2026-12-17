# Slides or camera, every few seconds (`/v1/video/screens`)

Only in this fork. Looks at a video every few seconds and says what each frame shows:

- `camera`: a person filmed by a camera.
- `slide`: a slide or shared screen whose text is big enough to read when the whole frame is shown on a phone.
- `busy_slide`: a slide crowded with small text, such as a ten-bullet list or a table, that can't be read on a phone once the frame is shrunk to fit.

Use it to pick moments of a recorded talk that still read well as tall clips, and pair it with `screens: "fit"` on [`/v1/video/reframe`](reframe.md), which shows a slide whole instead of cropping it.

Everything runs on the toolkit's CPU in one pass over the video. No AI model reads the text.

## How it decides

The frame is read 960 pixels wide.

1. **Flat share:** how much of the picture barely changes from one pixel to the next. Slides are mostly flat background; camera pictures have grain and texture nearly everywhere. A frame under 45% flat is `camera`, and so is any frame where a face covers 1.5% of the picture or more (YuNet, as in reframe).
2. **Text marks:** letters and words, found as small shapes in the picture's outlines between 0.6% and 8% of the frame's height. A mark is small under 2.2% of the height, about 13 pixels once a 16:9 slide is shown 1080 wide on a tall video.
3. A slide with at least 40 marks, 60% or more of them small, is `busy_slide`; any other is `slide`.

Measured on two recorded lessons (December 2026): every slide frame was over 55% flat and every camera frame under 30%. Crowded slides had 65% to 85% small marks; simple slides 17% to 30%.

## Request

`POST /v1/video/screens` with the `X-API-Key` header.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `media_url` | string (required) | | The video |
| `every` | number, 0.5 to 60 | `2` | Seconds between frames. A video too long for 3,600 frames is looked at less often |
| `start` | number, seconds | `0` | Look from here |
| `end` | number, seconds | end of the video | Stop here |
| `webhook_url` | string | | Send the answer here when done (recommended for long videos) |
| `id` | string | | Your own id, sent back |

```json
{
  "media_url": "https://example.com/lesson.mp4",
  "every": 2,
  "webhook_url": "https://example.com/hook"
}
```

## Answer

```json
{
  "code": 200,
  "response": {
    "duration": 1610.9,
    "width": 1280,
    "height": 720,
    "every": 2.0,
    "frames": [
      {"time": 0.0, "kind": "slide", "flat": 0.757, "marks": 86, "small_marks": 47, "face": 0.0},
      {"time": 2.0, "kind": "busy_slide", "flat": 0.774, "marks": 164, "small_marks": 136, "face": 0.0},
      {"time": 4.0, "kind": "camera", "flat": 0.062, "marks": 825, "small_marks": 694, "face": 0.0543}
    ]
  }
}
```

- `time`: seconds into the video.
- `flat`, `marks`, `small_marks`, `face`: the numbers the kind was decided from (`face` is the share of the picture the largest face covers).

## Errors

`400` when the request is not valid or the file has no picture in it; `500` for anything else, with the reason in `message`.

## Measured speed

A 27-minute 720p lesson read over the network, a frame every 2 seconds (805 frames): 31 s on 4 CPUs.
