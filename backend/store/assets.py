"""Links to the shop's stylesheet and scripts that change when the files change.

A browser, or a proxy in front of it, can keep an old copy of a script for hours. The page
therefore links each file by a name that carries a short code of its contents, so an old
copy is never used again once the file has changed.

While DEBUG is on these names are served here, by serve_asset(). Online, the static file
server does the same job with its own content codes and this module only builds the links.
"""
import hashlib
import re
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404
from django.templatetags.static import static

FILES = {"styles": "css/styles.css", "content": "js/content.js", "app": "js/app.js"}
CONTENT_TYPES = {".css": "text/css", ".js": "text/javascript"}
NAME = re.compile(r"^(styles|content|app)\.[0-9a-f]{10}\.(css|js)$")


def file_path(name):
    return Path(settings.STATICFILES_DIRS[0], name)


def asset_version():
    """A short code of the three files. It changes whenever any of them changes."""
    digest = hashlib.sha256()
    for key, name in FILES.items():
        content = file_path(name).read_bytes()
        digest.update(key.encode("ascii"))
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()[:10]


def asset_urls():
    """The addresses the page uses for its stylesheet and its two scripts."""
    if settings.DEBUG:
        version = asset_version()
        return {key: f"/assets/{key}.{version}{Path(name).suffix}" for key, name in FILES.items()}
    return {key: static(name) for key, name in FILES.items()}


def serve_asset(request, name):
    """Send one of the three files. Only the names built by asset_urls() are accepted."""
    match = NAME.match(name)
    if not match:
        raise Http404("Unknown file.")
    path = file_path(FILES[match.group(1)])
    response = FileResponse(path.open("rb"), content_type=CONTENT_TYPES[path.suffix])
    # The name changes when the file does, so this copy can be kept for good.
    response["Cache-Control"] = "public, max-age=31536000, immutable"
    return response
