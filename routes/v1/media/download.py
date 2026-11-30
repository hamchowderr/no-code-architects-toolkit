from flask import Blueprint
from app_utils import *
import logging
import os
import shutil
import yt_dlp
import tempfile
from werkzeug.utils import secure_filename
import uuid
from services.cloud_storage import upload_file
from services.authentication import authenticate
from services.file_management import download_file
from urllib.parse import quote, urlparse
import requests

v1_media_download_bp = Blueprint('v1_media_download', __name__)
logger = logging.getLogger(__name__)

class NothingToDownload(Exception):
    """The link was read, but it holds no video or sound, such as a post of photos."""


def downloaded_file(expected, temp_dir):
    """
    The file yt-dlp wrote. Its name is usually the one it planned, but a format change can
    alter the ending, and a post of photos writes nothing at all (its planned name then ends
    in ".NA"), which is said plainly instead of failing on a missing file.
    """
    if os.path.isfile(expected):
        return expected
    written = [
        os.path.join(temp_dir, name)
        for name in os.listdir(temp_dir)
        if os.path.isfile(os.path.join(temp_dir, name))
        and not name.endswith((".part", ".ytdl", ".txt", ".json"))
    ]
    if not written:
        raise NothingToDownload(
            "There is no video or sound at this link to download. It may be a post of photos."
        )
    return max(written, key=os.path.getsize)


# What every download starts from. yt-dlp's own default choice of file (best picture plus
# best sound, or the best single file), joined into one MP4 so it plays and edits anywhere.
DEFAULT_FORMAT = 'bv*+ba/b'


def download_options_for(data, temp_dir):
    """The yt-dlp options for a request, using the option names yt-dlp's Python API reads."""
    format_options = data.get('format') or {}
    audio_options = data.get('audio') or {}
    thumbnail_options = data.get('thumbnails') or {}
    subtitle_options = data.get('subtitles') or {}
    download_options = data.get('download') or {}

    opts = {
        'format': DEFAULT_FORMAT,
        'merge_output_format': 'mp4',
        # Named by the video's id: titles can be long or hold characters a file can't.
        'outtmpl': os.path.join(temp_dir, '%(id)s.%(ext)s'),
        'quiet': True,
        # Warnings go to the toolkit's log, so a failed download says why.
        'logger': logger,
        'retries': 3,
        'fragment_retries': 3,
        'extractor_retries': 3,
        'socket_timeout': 30,
    }
    postprocessors = []

    # YouTube hands out its video links only after a small JavaScript puzzle, which yt-dlp
    # solves with a JavaScript runtime; the image has Node.
    node = shutil.which('node')
    if node:
        opts['js_runtimes'] = {'node': {'path': node}}

    parts = [
        format_options.get(name)
        for name in ('quality', 'format_id', 'resolution', 'video_codec', 'audio_codec')
        if format_options.get(name)
    ]
    if parts:
        opts['format'] = '+'.join(parts)

    if audio_options.get('extract'):
        opts['format'] = 'bestaudio/best'
        opts.pop('merge_output_format')
        extract = {'key': 'FFmpegExtractAudio', 'preferredcodec': audio_options.get('format') or 'best'}
        if audio_options.get('quality'):
            extract['preferredquality'] = str(audio_options['quality'])
        postprocessors.append(extract)

    if thumbnail_options.get('download') or thumbnail_options.get('download_all'):
        opts['writethumbnail'] = True
        opts['write_all_thumbnails'] = bool(thumbnail_options.get('download_all'))
        if thumbnail_options.get('convert'):
            target = (thumbnail_options.get('formats') or ['jpg'])[0]
            postprocessors.append({'key': 'FFmpegThumbnailsConvertor', 'format': target})
        if thumbnail_options.get('embed_in_audio') and audio_options.get('extract'):
            postprocessors.append({'key': 'EmbedThumbnail'})

    if subtitle_options.get('download'):
        opts['writesubtitles'] = True
        if subtitle_options.get('languages'):
            opts['subtitleslangs'] = subtitle_options['languages']
        if subtitle_options.get('format'):
            opts['subtitlesformat'] = subtitle_options['format']

    if download_options.get('max_filesize'):
        opts['max_filesize'] = download_options['max_filesize']
    if download_options.get('rate_limit'):
        opts['ratelimit'] = download_options['rate_limit']
    if download_options.get('retries'):
        opts['retries'] = download_options['retries']

    if postprocessors:
        opts['postprocessors'] = postprocessors
    return opts


@v1_media_download_bp.route('/v1/BETA/media/download', methods=['POST'])
@authenticate
@validate_payload({
    "type": "object",
    "properties": {
        "media_url": {"type": "string", "format": "uri"},
        "webhook_url": {"type": "string", "format": "uri"},
        "id": {"type": "string"},
        "cookie": {"type": "string", "description": "Path to cookie file, URL to cookie file, or cookie string in Netscape format"},
        "cloud_upload": {"type": "boolean"},
        "filename": {"type": "string", "description": "Where in the bucket to put the video (a key such as folder/name.mp4). Its name by default."},
        "format": {
            "type": "object",
            "properties": {
                "quality": {"type": "string"},
                "format_id": {"type": "string"},
                "resolution": {"type": "string"},
                "video_codec": {"type": "string"},
                "audio_codec": {"type": "string"}
            }
        },
        "audio": {
            "type": "object",
            "properties": {
                "extract": {"type": "boolean"},
                "format": {"type": "string"},
                "quality": {"type": "string"}
            }
        },
        "thumbnails": {
            "type": "object",
            "properties": {
                "download": {"type": "boolean"},
                "download_all": {"type": "boolean"},
                "formats": {"type": "array", "items": {"type": "string"}},
                "convert": {"type": "boolean"},
                "embed_in_audio": {"type": "boolean"}
            }
        },
        "subtitles": {
            "type": "object",
            "properties": {
                "download": {"type": "boolean"},
                "languages": {"type": "array", "items": {"type": "string"}},
                "format": {
                    "type": "string",
                    "enum": [
                        "srt",      # SubRip Subtitle (most common)
                        "vtt",      # Web Video Text Tracks
                        "json3"     # YouTube's JSON format
                    ]
                },
                "cloud_upload": {"type": "boolean"}
            }
        },
        "download": {
            "type": "object",
            "properties": {
                "max_filesize": {"type": "integer"},
                "rate_limit": {"type": "string"},
                "retries": {"type": "integer"}
            }
        }
    },
    "required": ["media_url"],
    "additionalProperties": False
})
@queue_task_wrapper(bypass_queue=False)
def download_media(job_id, data):
    media_url = data['media_url']
    cookie = data.get('cookie')

    format_options = data.get('format', {})
    audio_options = data.get('audio', {})
    thumbnail_options = data.get('thumbnails', {})
    subtitle_options = data.get('subtitles', {})
    download_options = data.get('download', {})

    logger.info(f"Job {job_id}: Received download request for {media_url}")

    try:
        # Create a temporary directory for downloads
        with tempfile.TemporaryDirectory() as temp_dir:
            ydl_opts = download_options_for(data, temp_dir)
            # Cookies: a file on the server, a link to one, or the cookies.txt text itself.
            if cookie:
                if os.path.isfile(cookie):
                    ydl_opts['cookiefile'] = cookie
                elif urlparse(cookie).scheme in ('http', 'https'):
                    ydl_opts['cookiefile'] = download_file(cookie, temp_dir)
                else:
                    cookie_file = os.path.join(temp_dir, 'cookies.txt')
                    with open(cookie_file, 'w') as f:
                        f.write(cookie)
                    ydl_opts['cookiefile'] = cookie_file

            # Download the media
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(media_url, download=data.get('cloud_upload', True))
                
                if not data.get('cloud_upload', True):
                    media_url = info['url']
                else:
                    filename = downloaded_file(ydl.prepare_filename(info), temp_dir)
                    # Upload to cloud storage
                    # Under the key asked for, keeping the ending of the file that was written.
                    key = data.get('filename')
                    if key:
                        ending = os.path.splitext(filename)[1]
                        key = os.path.splitext(key)[0] + ending if ending else key
                    media_url = upload_file(filename, key=key) if key else upload_file(filename)
                    # Clean up the temporary file
                    os.remove(filename)

                # Prepare response
                response = {
                    "media": {
                        "media_url": media_url,
                        "title": info.get('title'),
                        "format_id": info.get('format_id'),
                        "ext": info.get('ext'),
                        "resolution": info.get('resolution'),
                        "filesize": info.get('filesize'),
                        "width": info.get('width'),
                        "height": info.get('height'),
                        "fps": info.get('fps'),
                        "video_codec": info.get('vcodec'),
                        "audio_codec": info.get('acodec'),
                        "upload_date": info.get('upload_date'),
                        "duration": info.get('duration'),
                        "view_count": info.get('view_count'),
                        "uploader": info.get('uploader'),
                        "uploader_id": info.get('uploader_id'),
                        "description": info.get('description')
                    }
                }

                # Add thumbnails if available and requested
                if info.get('thumbnails') and thumbnail_options.get('download', False):
                    response["thumbnails"] = []
                    for thumbnail in info['thumbnails']:
                        if thumbnail.get('url'):
                            try:
                                # Download the thumbnail first
                                thumbnail_path = download_file(thumbnail['url'], temp_dir)
                                # Upload to cloud storage
                                thumbnail_url = upload_file(thumbnail_path)
                                # Clean up the temporary thumbnail file
                                os.remove(thumbnail_path)
                                
                                response["thumbnails"].append({
                                    "id": thumbnail.get('id', 'default'),
                                    "image_url": thumbnail_url,
                                    "width": thumbnail.get('width'),
                                    "height": thumbnail.get('height'),
                                    "original_format": thumbnail.get('ext'),
                                    "converted": thumbnail.get('converted', False)
                                })
                            except Exception as e:
                                logger.error(f"Error processing thumbnail: {str(e)}")
                                continue

                # Process subtitles if available
                if 'subtitles' in info and subtitle_options.get('download', False):
                    logger.info(f"Job {job_id}: Found subtitles in info: {info['subtitles']}")
                    response["subtitles"] = {}  # Changed from array to object
                    requested_languages = subtitle_options.get('languages', [])
                    requested_format = subtitle_options.get('format', 'srt')
                    subtitle_cloud_upload = subtitle_options.get('cloud_upload', True)  # Default to True
                    
                    # If no languages specified, use all available languages
                    if not requested_languages:
                        requested_languages = list(info['subtitles'].keys())
                        logger.info(f"Job {job_id}: No languages specified, using all available: {requested_languages}")
                    
                    for lang, subtitle_list in info['subtitles'].items():
                        # Skip if language not in requested list
                        if lang not in requested_languages:
                            continue
                            
                        try:
                            logger.info(f"Job {job_id}: Processing subtitle for language {lang}")
                            # Find the requested format
                            subtitle_data = None
                            for subtitle in subtitle_list:
                                if subtitle['ext'] == requested_format:
                                    subtitle_data = subtitle
                                    break
                                    
                            if not subtitle_data:
                                logger.warning(f"Job {job_id}: Requested format {requested_format} not available for {lang}")
                                continue
                            
                            # If cloud upload is requested, download and upload the subtitle
                            if subtitle_cloud_upload:
                                try:
                                    subtitle_path = download_file(subtitle_data['url'], temp_dir)
                                    cloud_url = upload_file(subtitle_path)
                                    subtitle_data['url'] = cloud_url
                                except Exception as e:
                                    logger.warning(f"Job {job_id}: Failed to download subtitle for {lang}: {str(e)}")
                                    continue
                            
                            # Add subtitle data to response using language code as key
                            response["subtitles"][lang] = subtitle_data
                            logger.info(f"Job {job_id}: Successfully processed subtitle for {lang}")
                        except Exception as e:
                            logger.error(f"Job {job_id}: Error processing subtitle: {str(e)}")
                            continue
                else:
                    logger.info(f"Job {job_id}: No subtitles found in info or download not requested")
                
                return response, "/v1/media/download", 200

    except NothingToDownload as e:
        logger.info(f"Job {job_id}: {e}")
        return str(e), "/v1/media/download", 400
    except Exception as e:
        logger.error(f"Job {job_id}: Error during download process - {str(e)}")
        return str(e), "/v1/media/download", 500 