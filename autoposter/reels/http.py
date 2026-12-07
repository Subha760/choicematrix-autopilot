"""One bounded retry for explicit temporary AI HTTP failures; never switch billing providers."""
import time
import requests


def post(url, **kwargs):
    positions, replayable = [], True
    files = kwargs.get('files') or {}
    for item in files.values() if isinstance(files, dict) else [value for _, value in files]:
        stream = item[1] if isinstance(item, tuple) else item
        if hasattr(stream, 'read'):
            try:
                positions.append((stream, stream.tell()))
            except (AttributeError, OSError):
                replayable = False
    for attempt in range(2):
        response = requests.post(url, **kwargs)
        if attempt or not replayable or response.status_code not in (429, 500, 502, 503, 504):
            return response
        retry_after = response.headers.get('Retry-After', '')
        delay = max(1, min(15, int(retry_after))) if isinstance(retry_after, str) and retry_after.isdecimal() else 2
        response.close()
        for stream, position in positions:
            stream.seek(position)
        time.sleep(delay)
    raise AssertionError('Unreachable retry state')
