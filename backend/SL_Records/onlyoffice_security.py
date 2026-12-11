"""Validation primitives for a future ONLYOFFICE session and callback API.

These functions do not expose an editor endpoint or enable editing by themselves.
"""
import re
from urllib.parse import unquote, urlsplit
import jwt
from rest_framework.exceptions import ValidationError


def verified_callback(authorization, secret, expected_key):
    """Return only signed callback claims; never trust an unsigned request body."""
    if not isinstance(secret, str) or len(secret) < 32:
        raise ValidationError('The document-server signing secret is not configured.')
    if not isinstance(authorization, str) or not authorization.startswith('Bearer '):
        raise ValidationError('A signed document-server callback is required.')
    token = authorization[7:]
    if not token or len(token) > 16384:
        raise ValidationError('Invalid document-server callback token.')
    try:
        claims = jwt.decode(token, secret, algorithms=['HS256'])
    except jwt.PyJWTError:
        raise ValidationError('Invalid document-server callback signature.')
    if not isinstance(claims, dict) or claims.get('operation', 'callback') != 'callback':
        raise ValidationError('Invalid document-server callback operation.')
    payload = claims.get('payload')
    if not isinstance(payload, dict) or payload.get('key') != expected_key:
        raise ValidationError('The callback does not match this editing session.')
    status = payload.get('status')
    if isinstance(status, bool) or not isinstance(status, int) or status not in {1, 2, 3, 4, 6, 7}:
        raise ValidationError('Invalid document-server callback status.')
    return payload


def document_server_parts(value):
    """Validate a configured HTTPS document server and optional proxy prefix."""
    if not isinstance(value, str):
        return None
    try:
        parts = urlsplit(value)
        if (parts.scheme != 'https' or not parts.hostname or parts.username or parts.password
                or parts.query or parts.fragment or any(c.isspace() or c == '\\' for c in parts.netloc)
                or not re.fullmatch(r'(?:/[A-Za-z0-9_-]+)*/*', parts.path)):
            return None
        return parts.hostname, parts.port or 443, parts.path.rstrip('/')
    except ValueError:
        return None


def trusted_download_path(url, server_origin):
    """Restrict a signed download to the configured HTTPS server origin.

    The caller must use this path with a verified HTTPS connection to that fixed
    origin, reject redirects, and enforce time and response-size limits.
    """
    if not isinstance(url, str) or not isinstance(server_origin, str) or len(url) > 8192:
        raise ValidationError('Invalid document-server download URL.')
    try:
        source, origin = urlsplit(url), document_server_parts(server_origin)
        def valid(parts):
            return (parts.scheme == 'https' and bool(parts.hostname) and not parts.username and not parts.password
                and not parts.fragment and not any(c.isspace() or c == '\\' for c in parts.netloc))
        if (not origin or not valid(source)
                or (source.hostname, source.port or 443) != origin[:2]
                or not source.path.startswith('/') or any(ord(c) < 32 for c in url)):
            raise ValidationError('The saved file is not on the configured document server.')
        prefix = origin[2]
        if prefix and not source.path.startswith(prefix + '/'):
            raise ValidationError('The saved file is outside the document server path.')
        for segment in source.path.split('/'):
            decoded = unquote(segment)
            if (decoded in ('.', '..') or '/' in decoded or '\\' in decoded
                    or any(ord(c) < 32 for c in decoded)):
                raise ValidationError('Invalid document-server download path.')
    except ValueError:
        raise ValidationError('Invalid document-server download URL.')
    return source.path + ('?' + source.query if source.query else '')
