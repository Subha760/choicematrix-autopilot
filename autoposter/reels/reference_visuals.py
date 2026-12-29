"""Contracts for the reference-led visual pipeline, independent of approved narration."""
import json
import hashlib
import re
import struct
from pathlib import Path

DIRECTION = 'reference_v2'


def validate(plan, folder):
    if plan.get('visual_direction') != DIRECTION:
        raise ValueError('Reference-led visuals require their explicit render direction')
    scenes, seeds, timeline = [plan.get(k) for k in ('scenes', 'seed_images', 'timeline')]
    if not isinstance(scenes, list) or not 24 <= len(scenes) <= 48:
        raise ValueError('Use 24–48 short moving shots, rather than twelve long repeated scenes')
    if (not isinstance(seeds, list) or len(seeds) != len(scenes) or any(not isinstance(s, str) for s in seeds)
            or len(set(seeds)) < 12):
        raise ValueError('Provide at least twelve distinct designed keyframes for consistent characters and scenes')
    if not isinstance(timeline, list) or len(timeline) != len(scenes):
        raise ValueError('Every visual shot needs its own narration-aligned timing')
    previous = 0.
    for scene, seed, timing in zip(scenes, seeds, timeline):
        if not isinstance(scene, str) or not 30 <= len(scene) <= 2400:
            raise ValueError('Every shot requires a concrete character action and framing')
        if not isinstance(seed, str) or not re.fullmatch(r'keyframe-[0-9]{2}\.png', seed):
            raise ValueError('Keyframes must be local numbered PNG assets')
        start, end = timing.get('start'), timing.get('end')
        if (type(start) not in (int, float) or type(end) not in (int, float)
                or abs(start-previous) > .001 or not 2 <= end-start <= 6):
            raise ValueError('Moving shots must be continuous and last two to six seconds')
        previous = end
    if abs(previous-120) > .001:
        raise ValueError('The visual sequence must cover the complete two-minute story')
    total, hashes = 0, set()
    for seed in set(seeds):
        path = Path(folder) / seed
        if not path.is_file() or path.is_symlink() or not 1000 <= path.stat().st_size <= 12*1024*1024:
            raise ValueError('Missing or oversized designed keyframe')
        with path.open('rb') as source:
            header = source.read(24)
        if header[:8] != b'\x89PNG\r\n\x1a\n' or header[12:16] != b'IHDR':
            raise ValueError('Designed keyframe is not a PNG image')
        width, height = struct.unpack('>II', header[16:24])
        if min(width, height) < 256 or width*height > 16_000_000:
            raise ValueError('Designed keyframe resolution is outside the bounded image contract')
        total += path.stat().st_size
        hashes.add(hashlib.sha256(path.read_bytes()).hexdigest())
    if total > 64*1024*1024:
        raise ValueError('Designed keyframes exceed the private input size budget')
    if len(hashes) < 12:
        raise ValueError('Renaming duplicate images cannot replace twelve distinct designed keyframes')
    return plan


def apply(render, config, folder, script_hash):
    if config.get('visual_direction') != DIRECTION:
        return render
    path = Path(folder) / 'visual_storyboard.json'
    if not path.is_file():
        raise ValueError('Designed character keyframes and a moving-shot storyboard are required before rendering')
    board = json.loads(path.read_text(encoding='utf-8'))
    if board.get('script_sha256') != script_hash:
        raise ValueError('The visual storyboard must match the approved Charon narration')
    render.update(visual_direction=DIRECTION, scenes=board.get('scenes'), seed_images=board.get('seed_images'),
                  timeline=board.get('timeline'))
    return validate(render, folder)
