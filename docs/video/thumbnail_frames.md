# Pick thumbnail frames (`/v1/video/thumbnail/frames`)

Only in this fork. Looks through a video and hands back the frames that make the best thumbnails, as full-size stills, spread through the video. Draw them into branded thumbnails with [`/v1/image/thumbnail`](../image/thumbnail.md).

## How it works

The video is sampled about once a second (at most 300 samples for long videos), plus any `times` you send, such as the start of a best moment. Each sample is scored on:

- **Face**: found with YuNet, the same face finder as [`/v1/video/reframe`](reframe.md). Bigger is better, up to a face a quarter of the frame's width.
- **Sharpness**: how much fine detail the face (or the middle of the frame) has, compared with the video's own sharpest frames of the same kind, so a frame caught mid-movement scores low.
- **Light**: how close the face's brightness is to a well-lit middle grey.

When the video shows a person, frames without a face are only used if there are not enough with one. Picked frames are at least 2 seconds apart (more for long videos). `times` you send get a small lift. No AI service is called.

## Request

`POST /v1/video/thumbnail/frames` with the `X-API-Key` header.

| Field | Type | Meaning |
|---|---|---|
| `video_url` | string (required) | The video |
| `count` | integer, 1 to 12 | How many frames to hand back (default 6) |
| `times` | array of seconds | Moments to consider as well, for example best moments or storyboard scenes |
| `webhook_url` | string | Send the answer here when done (recommended) |
| `id` | string | Your own id, sent back |

## Answer

```json
{
  "duration": 75.008, "width": 1280, "height": 720, "faces": true,
  "frames": [
    {"time": 26.5, "score": 0.949, "parts": {"face": 1.0, "sharp": 1.0, "light": 0.745},
     "face": {"x": 0.31, "y": 0.08, "width": 0.37, "height": 0.85}, "url": "https://.../frame_2.jpg"}
  ]
}
```

Frames come in time order. `face` is the biggest face's box as shares of the picture, or `null`; pass it to `/v1/image/thumbnail` so the right person is cut out when several are in the shot. A file with no picture answers 400 with a plain message.
