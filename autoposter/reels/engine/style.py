"""One versioned style contract shared by every story and render."""
import hashlib
import json
import struct
from pathlib import Path

PROFILE = json.loads(Path(__file__).with_name('style.json').read_text(encoding='utf-8'))
STYLE_SHA256 = hashlib.sha256(json.dumps(PROFILE,sort_keys=True).encode()).hexdigest()


def reference_path(root):
    return Path(root)/'.runtime/reel-style-reference.png'


def validate_reference(raw, expected):
    if (not 1000<=len(raw)<=3*1024*1024 or raw[:8]!=b'\x89PNG\r\n\x1a\n' or raw[12:16]!=b'IHDR'
            or hashlib.sha256(raw).hexdigest()!=expected):
        raise ValueError('Shared style reference is missing, changed or invalid')
    width,height=struct.unpack('>II',raw[16:24])
    if min(width,height)<256 or max(width,height)>4096:
        raise ValueError('Shared style reference resolution is outside the image contract')
    return raw


def reference_bytes(root, expected):
    return validate_reference(reference_path(root).read_bytes(),expected)


def install_reference(root, source):
    raw=Path(source).read_bytes()
    target=reference_path(root);target.parent.mkdir(parents=True,exist_ok=True)
    if len(raw)>3*1024*1024 or raw[:8]!=b'\x89PNG\r\n\x1a\n':
        raise ValueError('Provide a bounded PNG style reference')
    digest=hashlib.sha256(raw).hexdigest()
    validate_reference(raw,digest)
    temporary=target.with_suffix('.tmp');temporary.write_bytes(raw);temporary.chmod(0o600);temporary.replace(target)
    reference_bytes(root,digest)
    return digest
