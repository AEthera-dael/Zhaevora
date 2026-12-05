"""Small adjustments to Django's security checks."""
import http.cookies
import logging

from django.conf import settings
from django.core.exceptions import DisallowedHost
from django.middleware.csrf import CsrfViewMiddleware

logger = logging.getLogger("django.store.preview")


class DevelopmentCsrfMiddleware(CsrfViewMiddleware):
    """Accept an https Origin that has the same host as the request, in development only.

    When the development server is opened through an https preview proxy, the
    request reaches Django as plain http while the browser sends an https Origin.
    Django's normal check compares the two and rejects every form. This relaxes
    only that comparison, and only while DEBUG is on. The security token is still
    checked, and online (DEBUG off) Django's standard middleware is used.
    """

    def _origin_verified(self, request):
        if settings.DEBUG:
            origin = request.META.get("HTTP_ORIGIN", "")
            try:
                host = request.get_host()
            except DisallowedHost:
                host = ""
            if origin and host and origin in (f"http://{host}", f"https://{host}"):
                return True
        return super()._origin_verified(request)


class _PartitionedMorsel(http.cookies.Morsel):
    """A cookie whose Set-Cookie line ends with the Partitioned attribute."""

    def OutputString(self, attrs=None):
        return super().OutputString(attrs) + "; Partitioned"


class PartitionedCookiesMiddleware:
    """Mark the session and CSRF cookies as Partitioned.

    When the shop is shown inside another site's frame, the browser treats its cookies as
    third-party, and a browser that blocks third-party cookies drops them. A cookie marked
    Partitioned is still accepted: it is kept separately for each top-level site and sent
    back to the shop inside that frame.

    Browsers only honour the attribute on cookies that are also Secure and SameSite=None,
    so any other cookie is left alone. This is switched on with DJANGO_COOKIE_PARTITIONED=1
    for a preview, and should stay off when the site is online.
    """

    COOKIE_NAMES = ("sessionid", "csrftoken")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not response.cookies:
            return response

        cookies = http.cookies.SimpleCookie()
        for name, cookie in response.cookies.items():
            partition = (
                name in self.COOKIE_NAMES
                and cookie.get("secure")
                and str(cookie.get("samesite", "")).lower() == "none"
            )
            if not partition:
                cookies[name] = cookie
                continue
            marked = _PartitionedMorsel()
            marked.set(cookie.key, cookie.value, cookie.coded_value)
            for attribute, value in cookie.items():
                marked[attribute] = value
            cookies[name] = marked
        response.cookies = cookies
        return response


class PreviewSessionMiddleware:
    """Carry the session in a header when the browser will not keep cookies (preview only).

    A preview shown inside another site's frame can lose its cookies, and without them a
    customer can never stay signed in. In preview token mode the page keeps the session key
    itself and sends it as X-Preview-Session. This middleware puts that key where Django's
    session middleware looks for it, gives every visitor a session of their own, and returns
    the current key on each API response so the page can follow a sign-in or a sign-out.

    Switched on with DJANGO_PREVIEW_TOKEN_MODE=1. It is never used online.
    """

    HEADER = "X-Preview-Session"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        key = ""
        had_cookie = settings.SESSION_COOKIE_NAME in request.COOKIES
        if settings.PREVIEW_TOKEN_MODE:
            key = request.headers.get(self.HEADER, "")
            if key:
                request.COOKIES[settings.SESSION_COOKIE_NAME] = key

        response = self.get_response(request)

        if settings.PREVIEW_TOKEN_MODE and (request.path in ("/", "/shop/") or request.path.startswith("/api/")):
            # The page and its data must never be kept by a browser or by a proxy in front
            # of it, or a visitor can be left running yesterday's shop.
            response["Cache-Control"] = "no-store"

        if settings.PREVIEW_TOKEN_MODE and request.path.startswith("/api/"):
            session = getattr(request, "session", None)
            if session is not None:
                if session.is_empty() and request.path.startswith("/api/auth/"):
                    # A visitor who is not signed in still needs a session of their own.
                    # Only the account calls create one, so the calls a page makes when it
                    # loads do not each start a session.
                    session["preview"] = True
                if not session.is_empty():
                    session.save()
                    response[self.HEADER] = session.session_key or ""
            if request.method not in ("GET", "HEAD", "OPTIONS", "TRACE"):
                logger.info(
                    "preview token mode: %s %s -> %s (session header %s, session cookie %s, "
                    "csrf cookie %s, origin %s, site %s, agent %s)",
                    request.method,
                    request.path,
                    response.status_code,
                    bool(key),
                    had_cookie,
                    settings.CSRF_COOKIE_NAME in request.COOKIES,
                    request.headers.get("Origin", "-"),
                    request.headers.get("Sec-Fetch-Site", "-"),
                    request.headers.get("User-Agent", "-"),
                )
        return response


class PreviewCsrfMiddleware(DevelopmentCsrfMiddleware):
    """Skip the CSRF cookie check for API requests that carry the preview session key.

    In preview token mode the page proves where it came from with X-Preview-Session: a key
    that a page on another site can neither read nor guess. The CSRF cookie is not available
    there, so it is not required. Everything else, the admin included, keeps the standard
    check.
    """

    def process_view(self, request, callback, callback_args, callback_kwargs):
        session = getattr(request, "session", None)
        if request.path.startswith("/api/") and session is not None and session.get("preview"):
            return None
        return super().process_view(request, callback, callback_args, callback_kwargs)
