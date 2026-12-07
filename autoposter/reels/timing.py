"""Fit scene boundaries to measured speech; never invent sixty-second subtitle timings."""
import difflib
import re
import unicodedata


def tokens(value):
    value = unicodedata.normalize('NFKC', value).lower().replace('।', ' ').replace('॥', ' ')
    return re.findall(r'[^\W_]+', value, re.UNICODE) if not re.search(r'[\u0900-\u097f]', value) else [
        re.sub(r'[^\w\u0900-\u097f]', '', w) for w in value.split() if re.sub(r'[^\w\u0900-\u097f]', '', w)]


def align(beats, words, duration):
    if not 102 <= duration <= 138:
        raise ValueError('Charon narration must be 102–138 seconds; inspect pacing instead of forcing a large speed change')
    expected, offsets = [], []
    for beat in beats:
        offsets.append(len(expected))
        expected.extend(tokens(beat['narration']))
    spoken, word_indices = [], []
    for index, word in enumerate(words):
        for token in tokens(word['word']):
            spoken.append(token)
            word_indices.append(index)
    matcher = difflib.SequenceMatcher(None, expected, spoken, autojunk=False)
    similarity = matcher.ratio()
    if similarity < .70:
        raise ValueError('Spoken Hindi does not sufficiently match the script; inspect the take before rendering')
    matches = {}
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            matches[block.a + offset] = block.b + offset
    cuts = [0]
    for boundary in offsets[1:]:
        nearest = min(matches, key=lambda n: abs(n-boundary))
        if abs(nearest-boundary) > 8:
            raise ValueError('A scene boundary cannot be anchored reliably to the narration')
        index = max(0, min(len(spoken)-1, matches[nearest] + boundary-nearest))
        # Frame-aligned cuts avoid accumulation of fractional-frame concat drift.
        cuts.append(round(words[word_indices[index]]['start'] * 120 / duration * 24) / 24)
    cuts.append(120)
    result = []
    for i, beat in enumerate(beats):
        start, end = cuts[i:i+2]
        if not 3 <= end-start <= 20:
            raise ValueError('Scene pacing is unbalanced; each spoken beat must cover 3–20 seconds')
        result.append(dict(start=start, end=end, emotion=beat['emotion'], emphasis=beat['emphasis']))
    return dict(version=1, script_similarity=round(similarity, 4), scenes=result,
                timing_source='Groq word timestamps aligned to the actual Charon take')
