
![Original Logo Symbol](https://github.com/user-attachments/assets/75173cf4-2502-4710-998b-6b81740ae1bd)

# No-Code Architects Toolkit API 

Tired of wasting thousands of dollars on API subscriptions to support all your automations? What if there was a free alternative?

The 100% FREE No-Code Architects Toolkit API processes different types of media. It is built in Python using Flask.

## What Can It Do?

The API can convert audio files. It creates transcriptions of content. It translates content between languages. It adds captions to videos. It can do very complicated media processing for content creation. The API can also manage files across multiple cloud services like Google Drive, Amazon S3, Google Cloud Storage, and Dropbox.

You can deploy this toolkit in several ways. It works with Docker. It runs on Google Cloud Platform. It functions on Digital Ocean. You can use it with any system that hosts Docker.

Easily replace services like ChatGPT Whisper, Cloud Convert, Createomate, JSON2Video, PDF(dot)co, Placid and OCodeKit.

## 👥 No-Code Architects Community

Want help? Join a supportive community and get dedicated tech support.

Join the ONLY community where you learn to leverage AI automation and content to grow your business (and streamline your biz).

Who's this for?
- Coaches and consultants
- AI Automation agencies
- SMMA & Content agencies
- SaaS Startup Founders

Get courses, community, support, daily calls and more.

Join the **[No-Code Architects Community](https://www.skool.com/no-code-architects)** today!

---

## API Endpoints

Each endpoint is supported by robust payload validation and detailed API documentation to facilitate easy integration and usage.

### Audio

- **[`/v1/audio/concatenate`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/audio/concatenate.md)**
  - Combines multiple audio files into a single audio file.

- **[`/v1/audio/beats`](docs/audio/beats.md)**
  - Finds a song's tempo, every beat and where bars start, with plain signal processing (no AI), so an edit can cut on the beat.

- **[`/v1/audio/align`](docs/audio/align.md)**
  - Finds where a separate mic recording sits against the camera's own sound (offset and clock drift), with plain signal processing (no AI), so the two can be swapped in sync.

### Code

- **[`/v1/code/execute/python`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/code/execute/execute_python.md)**
  - Executes Python code remotely and returns the execution results.

### FFmpeg

- **[`/v1/ffmpeg/compose`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/ffmpeg/ffmpeg_compose.md)**
  - Provides a flexible interface to FFmpeg for complex media processing operations.

### Image

- **[`/v1/image/convert/video`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/image/convert/image_to_video.md)**
  - Transforms a static image into a video with custom duration and zoom effects.

- **[`/v1/image/screenshot/webpage`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/image/screenshot_webpage.md)**
  - Captures screenshots of web pages using Playwright with advanced options like viewport size, device emulation, and custom HTML/CSS/JS injection.

- **[`/v1/image/carousel`](docs/image/carousel.md)**
  - Draws a carousel (hook, point, list, quote, number and call to action slides) in one of six layouts with your brand: a PNG per slide for Instagram and one PDF for LinkedIn.
- **[`/v1/image/thumbnail`](docs/image/thumbnail.md)**
  - Draws branded thumbnails and covers (Big Face, Sticker, Headline Bar, Clean Cover, Before And After, Big Number, Point At It, Episode) from a still of the video, at each platform's size with its safe area kept clear.

### Media

- **[`/v1/media/convert`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/media/convert/media_convert.md)**
  - Converts media files from one format to another with customizable codec options.

- **[`/v1/media/convert/mp3`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/media/convert/media_to_mp3.md)**
  - Converts various media formats specifically to MP3 audio.

- **[`/v1/BETA/media/download`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/media/download.md)**
  - Downloads media content from various online sources using yt-dlp.

- **[`/v1/media/feedback`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/media/feedback.md)**
  - Provides a web interface for collecting and displaying feedback on media content.

- **[`/v1/media/transcribe`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/media/media_transcribe.md)**
  - Transcribes or translates audio/video content from a provided media URL.

- **[`/v1/media/silence`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/media/silence.md)**
  - Detects silence intervals in a given media file.

- **[`/v1/media/metadata`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/media/metadata.md)**
  - Extracts comprehensive metadata from media files including format, codecs, resolution, and bitrates.

- **[`/v1/media/check`](docs/media/check.md)**
  - Measures footage before editing with FFmpeg alone: its shape as it plays, frame rate, length, loudness and clipping, and black or frozen stretches.

- **[`/v1/media/look`](docs/media/look.md)**
  - Describes frames, pictures and words as CLIP vectors so they can be matched to each other, and finds a video's camera cuts.

### S3

- **[`/v1/s3/upload`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/s3/upload.md)**
  - Uploads files to Amazon S3 storage by streaming directly from a URL.

### Storage

- **[`/v1/storage/*`](docs/storage/storage.md)**
  - Signed upload and download links, folder listings, copy and delete for the toolkit's own bucket, so apps in front of the toolkit only need its address and API key.

### Toolkit

- **[`/v1/toolkit/authenticate`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/toolkit/authenticate.md)**
  - Provides a simple authentication mechanism to validate API keys.

- **[`/v1/toolkit/health`](docs/toolkit/health.md)**
  - Reports CPU, memory, work-file disk, the job queue, the last hour's jobs and the build.

- **[`/v1/toolkit/test`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/toolkit/test.md)**
  - Verifies that the NCA Toolkit API is properly installed and functioning.

- **[`/v1/toolkit/job/status`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/toolkit/job_status.md)**
  - Retrieves the status of a specific job by its ID.

- **[`/v1/toolkit/job/cancel`](docs/toolkit/job_cancel.md)**
  - Cancels a waiting or running job and frees its worker (needs the Redis queue).

- **[`/v1/toolkit/jobs/status`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/toolkit/jobs_status.md)**
  - Retrieves the status of all jobs within a specified time range.

### Video

- **[`/v1/video/caption`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/video/caption_video.md)**
  - Adds customizable captions to videos with various styling options.

- **[`/v1/video/concatenate`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/video/concatenate.md)**
  - Combines multiple videos into a single continuous video file.

- **[`/v1/video/thumbnail`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/video/thumbnail.md)**
  - Extracts a thumbnail image from a specific timestamp in a video.

- **[`/v1/video/cut`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/video/cut.md)**
  - Cuts specified segments from a video file with optional encoding settings.

- **[`/v1/video/split`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/video/split.md)**
  - Splits a video into multiple segments based on specified start and end times.

- **[`/v1/video/trim`](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/video/trim.md)**
  - Trims a video by keeping only the content between specified start and end times.

- **[`/v1/video/reframe`](docs/video/reframe.md)**
  - Turns a wide video into a tall (or square) one that follows whoever is talking, or shows a slide whole.

- **[`/v1/video/screens`](docs/video/screens.md)**
  - Says, every few seconds of a video, whether it shows a camera shot, a slide, or a slide too crowded to read on a phone.

- **[`/v1/video/motion`](docs/video/motion.md)**
  - Lays motion graphics (lower thirds, titles, stat cards, follow cards, tick lists, graphs, doodles and more) and sound effects over a video, in front of or behind the speaker, with sticker outlines and punch-ins. New pieces can be sent as their own HTML (blocks).

- **[`/v1/video/cutout`](docs/video/cutout.md)**
  - Cuts the speaker out of a video with no green screen and hands back their mask, kept for every effect that needs it.

- **[`/v1/video/background`](docs/video/background.md)**
  - Puts a new background (blur, colour, picture or video) behind the speaker.

- **[`/v1/video/sync/check`](docs/video/sync_check.md)**
  - Checks an edit against the recording it was cut from and says, join by join, whether the voice stayed on the lips.
- **[`/v1/video/thumbnail/frames`](docs/video/thumbnail_frames.md)**
  - Picks the frames of a video that make the best thumbnails: a big, sharp, well-lit face, spread through the video.

---

## Docker Build and Run

### Build the Docker Image

   ```bash
   docker build -t no-code-architects-toolkit .
   ```

   Or pull the prebuilt image instead of building (the build compiles FFmpeg and takes 20 to 40 minutes):

   ```bash
   docker pull ghcr.io/hamchowderr/no-code-architects-toolkit:latest
   ```

### General Environment Variables

#### `API_KEY`
- **Purpose**: Used for API authentication.
- **Requirement**: Mandatory.

---

### S3-Compatible Storage Environment Variables

#### `S3_ENDPOINT_URL`
- **Purpose**: Endpoint URL for the S3-compatible service.
- **Requirement**: Mandatory if using S3-compatible storage.

#### `S3_ACCESS_KEY`
- **Purpose**: The access key for the S3-compatible storage service.
- **Requirement**: Mandatory if using S3-compatible storage.

#### `S3_SECRET_KEY`
- **Purpose**: The secret key for the S3-compatible storage service.
- **Requirement**: Mandatory if using S3-compatible storage.

#### `S3_BUCKET_NAME`
- **Purpose**: The bucket name for the S3-compatible storage service.
- **Requirement**: Mandatory if using S3-compatible storage.

#### `S3_REGION`
- **Purpose**: The region for the S3-compatible storage service.
- **Requirement**: Mandatory if using S3-compatible storage, "None" is acceptible for some s3 providers.

#### `S3_PUBLIC_URL`
- **Purpose**: Public prefix used in returned file links instead of `S3_ENDPOINT_URL/S3_BUCKET_NAME`, for example a Cloudflare R2 custom domain. It must be an address that opens without a signature; a private bucket's own address (such as `https://<account>.r2.cloudflarestorage.com/<bucket>`) is not. The toolkit reads links into its own bucket with its own keys, so a private bucket still works as input to later steps.
- **Requirement**: Optional.

#### `S3_LINK_ENDPOINT_URL`
- **Purpose**: The bucket address browsers use when `S3_ENDPOINT_URL` is an internal one (e.g. `http://minio:9000`). Signed links from `/v1/storage/sign` are made for this address.
- **Requirement**: Optional.

#### `S3_ADDRESSING_STYLE`
- **Purpose**: `path` or `virtual` bucket addressing. Defaults to `path` for self-hosted endpoints (MinIO) and `auto` for AWS / DigitalOcean.
- **Requirement**: Optional.

---

### Nextcloud Environment Variables

Saves results to a Nextcloud folder and returns a share link. Nextcloud share links and private WebDAV paths on this server can also be used as input anywhere a media URL is accepted. Full setup with n8n: [docker-compose.nextcloud.n8n.md](docker-compose.nextcloud.n8n.md).

#### `NEXTCLOUD_URL`
- **Purpose**: The address the toolkit uses to reach Nextcloud, e.g. `http://host.docker.internal:8081`. On its own it's enough to read public share links.
- **Requirement**: Mandatory if using Nextcloud.

#### `NEXTCLOUD_USER` / `NEXTCLOUD_APP_PASSWORD`
- **Purpose**: The Nextcloud user that owns uploaded files, and an app password for it (Personal settings > Security).
- **Requirement**: Mandatory for saving to Nextcloud and for private links.

#### `NEXTCLOUD_OUTPUT_FOLDER`
- **Purpose**: Folder for results, created if missing. Default `NCA Output`.
- **Requirement**: Optional.

#### `NEXTCLOUD_PUBLIC_URL`
- **Purpose**: The address people use to open Nextcloud, when it differs from `NEXTCLOUD_URL`. Links pasted with it are fetched through `NEXTCLOUD_URL`, and returned links use it.
- **Requirement**: Optional.

#### `NEXTCLOUD_LINK_TYPE`
- **Purpose**: `download` (default) returns a direct file link that can be passed into another call; `share` returns the Nextcloud share page.
- **Requirement**: Optional.

#### `STORAGE_PROVIDER`
- **Purpose**: `s3`, `gcp` or `nextcloud`, to choose when more than one is configured. Without it: S3, then GCP, then Nextcloud.
- **Requirement**: Optional.

---

### Google Cloud Storage (GCP) Environment Variables

#### `GCP_SA_CREDENTIALS`
- **Purpose**: The JSON credentials for the GCP Service Account.
- **Requirement**: Mandatory if using GCP storage.

#### `GCP_BUCKET_NAME`
- **Purpose**: The name of the GCP storage bucket.
- **Requirement**: Mandatory if using GCP storage.

---

### Performance Tuning Variables

#### `REDIS_URL`
- **Purpose**: One shared job queue, so jobs with a `webhook_url` run side by side on `QUEUE_WORKERS` worker processes.
- **Default**: not set (each Gunicorn worker keeps its own queue)
- **Security**: on a server other apps share, give Redis a password (`redis-server --requirepass <password>`) and put it in the link: `redis://:<password>@redis:6379/0`. Jobs are stored as JSON, so nothing read from Redis is ever run as code.
- **More**: [docs/toolkit/queue_and_transcription.md](docs/toolkit/queue_and_transcription.md), which also covers `QUEUE_WORKERS` and the faster-whisper settings. Settings most people never change are in [docs/toolkit/other_settings.md](docs/toolkit/other_settings.md).

#### `MAX_QUEUE_LENGTH`
- **Purpose**: Limits the maximum number of concurrent tasks in the queue.
- **Default**: 0 (unlimited)
- **Recommendation**: Set to a value based on your server resources, e.g., 10-20 for smaller instances.

#### `GUNICORN_WORKERS`
- **Purpose**: Number of worker processes for handling requests.
- **Default**: Number of CPU cores + 1
- **Recommendation**: 2-4× number of CPU cores for CPU-bound workloads.

#### `GUNICORN_TIMEOUT`
- **Purpose**: Timeout (in seconds) for worker processes.
- **Default**: 30
- **Recommendation**: Increase for processing large media files (e.g., 300-600).

---

### Storage Configuration

#### `LOCAL_STORAGE_PATH`
- **Purpose**: Directory for temporary file storage during processing.
- **Default**: /tmp
- **Recommendation**: Set to a path with sufficient disk space for your expected workloads.

---

### Security

#### `BLOCK_PRIVATE_URLS`
- **Purpose**: Refuse links to private or internal addresses (localhost, 10.x, 192.168.x, cloud metadata, other containers on the same server), including after a redirect. Every link in a request is checked before the job starts (fields named `*_url`, and links written into FFmpeg filters), because most endpoints hand links straight to FFmpeg. Webhooks to such addresses are not sent.
- **Default**: false, so a local setup can still read from MinIO or another container.
- **Recommendation**: Set to `true` on any toolkit that other people send links to, such as one shared by several teams.

### Notes
- Ensure all required environment variables are set based on the storage provider in use (GCP or S3-compatible). 
- Missing any required variables will result in errors during runtime.
- Performance variables can be tuned based on your workload and available resources.

### Run the Docker Container:

   ```bash
   docker run -d -p 8080:8080 \
     # Authentication (required)
     -e API_KEY=your_api_key \
     
     # Cloud storage provider (choose one)

     # s3
     #
     #-e S3_ENDPOINT_URL=https://nyc3.digitaloceanspaces.com \
     #-e S3_ACCESS_KEY=your_access_key \
     #-e S3_SECRET_KEY=your_secret_key \
     #-e S3_BUCKET_NAME=your_bucket_name \
     #-e S3_REGION=nyc3 \

     # Or

     # GCP Storage
     #
     #-e GCP_SA_CREDENTIALS='{"your":"service_account_json"}' \
     #-e GCP_BUCKET_NAME=your_gcs_bucket_name \
     
     # Local storage configuration (optional)
     -e LOCAL_STORAGE_PATH=/tmp \
     
     # Performance tuning (optional)
     -e MAX_QUEUE_LENGTH=10 \
     -e GUNICORN_WORKERS=4 \
     -e GUNICORN_TIMEOUT=300 \
     
     no-code-architects-toolkit
   ```

---

## Installation Guides

This API can be deployed to various cloud platforms:

### Digital Ocean

The Digital Ocean App platform is pretty easy to set up and get going, but it can cost more then other cloud providers.

#### Important: Long running processes

You need to use the "webhook_url" (for any request that exceeds 1 min) in your API payload to avoid timeouts due to CloudFlair proxy timeout.

If you use the webhook_url, there is no limit to the processing length.

- [Digital Ocean App Platform Installation Guide](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/cloud-installation/do.md) - Deploy the API on Digital Ocean App Platform

### Google Cloud RUN Platform

Sometimes difficult for people to install (especially on Google Business Workspaces), lots of detailed security exceptions.

However this is one of the cheapest options with great performance because you're only charged when the NCA Toolkit is processesing a request.

Outside of that you are not charged.

#### Imporatnt: Requests exceeding 5+ minutes can be problemactic 

GCP Run will terminate long rununing processes, which can happen when processing larger files (whether you use the webhook_url or not).

However, when your processing times are consistant lower than 5 minutes (e.g. you're only process smaller files), it works great! The performance is also great and as soon as you stop making requests you stop paying.

They also have a GPU option that might be usable for better performance (untested).

- [Google Cloud RUN Platform (GCP) Installation Guide](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docs/cloud-installation/gcp.md) - Deploy the API on Google Cloud Run

### General Docker Instructions

You can use these instructions to deploy the NCA Toolkit to any linux server (on any platform)

You can more easily control performance and cost this way, but requires more technical skill to get up and running (not much though).

- [General Docker Compose Installation Guide](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docker-compose.md)

### Local Development with MinIO and n8n

For local development with integrated S3-compatible storage and workflow automation:

- [Local Development with MinIO and n8n Guide](https://github.com/stephengpope/no-code-architects-toolkit/blob/main/docker-compose.local.minio.n8n.md) - Complete local development environment with MinIO storage and n8n workflow automation

## Testing the API

1. Install the **[Postman Template](https://bit.ly/49Gkh61)** on your computer
2. Import the API example requests from the template
3. Configure your environment variables in Postman:
   - `base_url`: Your deployed API URL
   - `x-api-key`: Your API key configured during installation
4. Use the example requests to validate that the API is functioning correctly
5. Use the **[NCA Toolkit API GPT](https://bit.ly/4feDDk4)** to explore additional features

---

## Contributing To the NCA Toolkit API

We welcome contributions from the public! If you'd like to contribute to this project, please follow these steps:

1. Fork the repository
2. Create a new branch for your feature or bug fix
3. Make your changes
4. Submit a pull request to the "build" branch

### Pull Request Process

1. Ensure any install or build dependencies are removed before the end of the layer when doing a build.
2. Update the README.md with details of changes to the interface, this includes new environment variables, exposed ports, useful file locations and container parameters.

### Adding New Routes

If you want to add new API endpoints, check out our [Adding Routes Guide](docs/adding_routes.md) to learn how to use the dynamic route registration system.

Thank you for your contributions!

---

## How To Get Support

Get courses, community, support daily calls and more.

Join the **[No-Code Architects Community](https://www.skool.com/no-code-architects)** today!

## License

This project is licensed under the [GNU General Public License v2.0 (GPL-2.0)](LICENSE).
