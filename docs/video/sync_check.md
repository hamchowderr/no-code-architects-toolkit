# Check lip sync after an edit

`POST /v1/video/sync/check` checks an edited video against the recording it was cut from and says, join by join, whether the voice stayed on the lips. No AI.

The caller says which stretches of the recording the edit kept, in order. Right after each join:

1. **Sound.** A second and a half of the edit's sound is found in the recording's sound near where it should be (GCC-PHAT, to well under a millisecond).
2. **Picture.** The same moment's frames, shrunk to small grey thumbnails, are matched against the recording's frames near where they should be, to the frame.
3. The difference between the two is how far the voice moved off the lips at that join. In the recording they were together, so any difference is the edit's doing.

It works on any video, with a face in it or not. Reading lips directly (mouth movement against loudness) was tried on real interview footage first. Over the few seconds after a join it was off by up to 300 ms, so it could not tell a good join from a bad one.

A join counts as in sync when the voice is at most 45 ms ahead of the lips and at most 125 ms behind them, the points where people start to notice (ITU-R BT.1359).

## Request

| Field | Type | Notes |
|---|---|---|
| `video_url` | URL | The edited video. |
| `source_url` | URL | The recording it was cut from. |
| `segments` | array | The stretches of the recording kept, in order: `start` and `end` in the recording's seconds. `output`, where the stretch starts in the edit, is optional; without it each stretch follows straight after the one before. 1 to 2000. |
| `rate` | number | The edit's frame rate, 10 to 60. Default 30. |
| `lead_frames` | integer | For an edit with J-cuts (each stretch's sound starting this many frames before its picture), 0 to 30. These frames are skipped after each join, since sound and picture differ there on purpose. Default 0. |
| `webhook_url`, `id` | | As on every endpoint. |

```json
{
  "video_url": "https://example.com/cleaned.mp4",
  "source_url": "https://example.com/raw-take.mp4",
  "segments": [{ "start": 0.4, "end": 6.2 }, { "start": 8.9, "end": 15.1 }],
  "rate": 30,
  "lead_frames": 4
}
```

## Response

```json
{
  "in_sync": true,
  "checked": 2,
  "off": 0,
  "worst_ms": 3,
  "joins": [
    { "at": 0.0, "source": 0.4, "checked": true, "voice_late_ms": 0, "in_sync": true },
    { "at": 5.8, "source": 8.9, "checked": true, "voice_late_ms": 3, "in_sync": true }
  ]
}
```

- `voice_late_ms` is how far the voice is behind the lips after that join; below 0 it is ahead of them.
- A join that could not be checked has `checked: false` and a `reason`: `too short`, `no sound`, `sound not found in the recording`, `no picture` or `picture too still to check`.
- `in_sync` at the top is true when every checked join is in sync, false when any is not, and null when none could be checked.
- `worst_ms` is the `voice_late_ms` furthest from 0.
- A file with no picture or no sound is answered with 400.
