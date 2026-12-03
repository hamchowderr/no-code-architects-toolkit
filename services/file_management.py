# Copyright (c) 2025 Stephen G. Pope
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



import ipaddress
import re
import os
import socket
import uuid
import requests
from urllib.parse import urlparse, parse_qs
import mimetypes
from services import nextcloud

def get_extension_from_url(url):
    """Extract file extension from URL or content type.
    
    Args:
        url (str): The URL to extract the extension from
        
    Returns:
        str: The file extension including the dot (e.g., '.jpg')
        
    Raises:
        ValueError: If no valid extension can be determined from the URL or content type
    """
    # First try to get extension from URL
    parsed_url = urlparse(url)
    path = parsed_url.path
    if path:
        ext = os.path.splitext(path)[1].lower()
        if ext:
            return ext

    # If no extension in URL, try to determine from content type
    try:
        response = requests.head(url, allow_redirects=True)
        content_type = response.headers.get('content-type', '').split(';')[0]
        ext = mimetypes.guess_extension(content_type)
        if ext:
            return ext.lower()
    except:
        pass

    # If we can't determine the extension, raise an error
    raise ValueError(f"Could not determine file extension from URL: {url}")

def _download_nextcloud(url, storage_path, file_id):
    """Download a Nextcloud share link or private WebDAV path.

    Share links have no file extension in the URL, so the extension comes from
    the filename Nextcloud sends with the file.
    """
    fetch_url, kwargs = nextcloud.prepare_request(url)
    response = requests.get(fetch_url, stream=True, timeout=nextcloud.REQUEST_TIMEOUT, **kwargs)
    local_filename = None
    try:
        content_type = response.headers.get('content-type', '').split(';')[0].strip().lower()
        if response.status_code >= 400 or content_type == 'text/html':
            nextcloud.explain_failure(response, url)

        name = nextcloud.filename_from_response(response) or urlparse(fetch_url).path
        extension = os.path.splitext(name)[1].lower() or mimetypes.guess_extension(content_type) or ''
        if not extension:
            raise ValueError(f"Could not determine file extension from Nextcloud link: {url}")
        local_filename = os.path.join(storage_path, f"{file_id}{extension}")

        with open(local_filename, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
        return local_filename
    except Exception:
        if local_filename and os.path.exists(local_filename):
            os.remove(local_filename)
        raise
    finally:
        response.close()
MAX_REDIRECTS = 5


def private_urls_blocked():
    return os.environ.get("BLOCK_PRIVATE_URLS", "").strip().lower() in ("1", "true", "yes", "on")


def _is_private_ip(ip):
    ip = ipaddress.ip_address(ip)
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not ip.is_global or ip in ipaddress.ip_network("100.64.0.0/10")


def url_problem(url):
    """Why a link may not be downloaded, or None. Private addresses only count when
    BLOCK_PRIVATE_URLS is on."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return "Only http and https links can be downloaded."
    if not private_urls_blocked():
        return None
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror:
        return f"{parsed.hostname} could not be found."
    if any(_is_private_ip(info[4][0].split("%")[0]) for info in infos):
        return f"{parsed.hostname} is a private address, which this toolkit does not download from."
    return None


def safe_get(url, **kwargs):
    """requests.get that checks the link, and every redirect, with url_problem."""
    for _ in range(MAX_REDIRECTS + 1):
        problem = url_problem(url)
        if problem:
            raise ValueError(problem)
        response = requests.get(url, allow_redirects=False, **kwargs)
        if response.is_redirect and response.headers.get("location"):
            url = requests.compat.urljoin(url, response.headers["location"])
            response.close()
            continue
        return response
    raise ValueError("The link redirects too many times.")


LINK_IN_TEXT = re.compile(r"https?://(?:\[[0-9a-f:.]+\])?[^\s'\"\\\]\[;,]*", re.I)


def _links(value, key=""):
    """Every link a request names: values under a key with "url" in it, and links written
    into a filter graph (subtitles='https://...')."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _links(v, str(k).lower())
    elif isinstance(value, list):
        for v in value:
            yield from _links(v, key)
    elif isinstance(value, str):
        if "url" in key:
            if re.match(r"^\s*[a-z][a-z0-9+.-]*://", value, re.I):
                yield value.strip()
        elif key == "filter" or key == "argument":
            yield from LINK_IN_TEXT.findall(value)


def redirect_problem(url):
    """Follows a link's redirects without downloading it and checks each address. A server
    that refuses the check is left to the download itself."""
    for _ in range(MAX_REDIRECTS):
        try:
            response = requests.head(url, allow_redirects=False, timeout=(5, 10))
        except requests.RequestException:
            return None
        location = response.headers.get("location") if response.is_redirect else None
        response.close()
        if not location:
            return None
        url = requests.compat.urljoin(url, location)
        problem = url_problem(url)
        if problem:
            return problem
    return "The link redirects too many times."


def payload_url_problem(data):
    """Why a request's links may not be used, or None. Most endpoints hand links straight
    to FFmpeg or ffprobe, which fetch them on their own, so every link is checked here,
    before any work starts, and not only those the toolkit downloads itself."""
    if not private_urls_blocked():
        return None
    for url in _links(data):
        # The Nextcloud server the operator configured may well be on a private network.
        if nextcloud.is_nextcloud_url(url):
            continue
        problem = url_problem(url) or redirect_problem(url)
        if problem:
            return problem
    return None


def download_file(url, storage_path="/tmp/"):
    """Download a file from URL to local storage."""
    # Create storage directory if it doesn't exist
    os.makedirs(storage_path, exist_ok=True)

    file_id = str(uuid.uuid4())

    if nextcloud.is_nextcloud_url(url):
        return _download_nextcloud(url, storage_path, file_id)

    extension = get_extension_from_url(url)
    local_filename = os.path.join(storage_path, f"{file_id}{extension}")

    # A link into this toolkit's own bucket (a previous step's result) is read with the
    # toolkit's keys: the plain address is refused when the bucket is private.
    from services.v1.storage import bucket
    own = bucket.own_key(url)
    if own:
        try:
            bucket.download(own, local_filename)
            return local_filename
        except Exception:
            if os.path.exists(local_filename):
                os.remove(local_filename)
            raise

    try:
        response = safe_get(url, stream=True, timeout=(10, 300))
        response.raise_for_status()

        with open(local_filename, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)

        return local_filename
    except Exception as e:
        if os.path.exists(local_filename):
            os.remove(local_filename)
        raise e

