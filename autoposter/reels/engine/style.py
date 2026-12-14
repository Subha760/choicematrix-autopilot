"""One versioned style contract shared by every story and render."""
import hashlib
import json
from pathlib import Path

PROFILE = json.loads(Path(__file__).with_name('style.json').read_text(encoding='utf-8'))
STYLE_SHA256 = hashlib.sha256(json.dumps(PROFILE,sort_keys=True).encode()).hexdigest()
