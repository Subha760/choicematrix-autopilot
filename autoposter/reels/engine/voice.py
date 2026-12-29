"""Measured pacing correction for unusably fast/slow TTS, before ASR or rendering."""
import hashlib
import io
import json
import wave


def duration(raw):
    with wave.open(io.BytesIO(raw)) as audio:
        if audio.getnchannels()!=1 or audio.getsampwidth()!=2 or audio.getframerate()!=24000:
            raise ValueError('Charon take is not mono 24 kHz PCM')
        return audio.getnframes()/audio.getframerate()


def ensure_pacing(plan,folder,synthesize):
    voice=folder/'narration.wav'
    seconds=duration(voice.read_bytes())
    if 102<=seconds<=138:
        return False
    digest=hashlib.sha256(plan['narration'].encode()).hexdigest()
    metadata=json.loads((folder/'voice_metadata.json').read_text(encoding='utf-8'))
    if metadata.get('script_sha256')!=digest or metadata.get('voice')!='Charon':
        raise ValueError('Existing audio belongs to a different Charon script')
    for attempt in range(1,3):
        record=folder/f'voice-pacing-{attempt}.json';take=folder/f'voice-pacing-{attempt}.wav'
        if record.exists():
            saved=json.loads(record.read_text())
            if saved.get('script_sha256')!=digest:
                raise ValueError('Pacing correction belongs to a different script')
            if saved.get('status')!='complete' or not take.exists():
                raise ValueError('Pacing synthesis was interrupted; inspect before another TTS request')
            raw=take.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=saved['sha256']:
                raise ValueError('Cached pacing take changed')
        else:
            record.write_text(json.dumps(dict(script_sha256=digest,status='attempting')))
            words=len(plan['narration'].split())
            hint=(f'Pacing correction for this unchanged {words}-word Hindi script. Override the default rate: '
                  f'target approximately {words*60/124:.0f} words per minute including natural meaningful pauses. '
                  f'The previous take lasted {seconds:.1f} seconds; aim for 120 to 128 seconds total. '
                  'Keep the same Charon identity, emotional beat styles and exact words. Speak calmly and clearly; '
                  'no chanting, extra words, extra breaths or artificial long silences. Do not read these directions aloud.')
            raw=synthesize(hint)
            take.write_bytes(raw)
            record.write_text(json.dumps(dict(script_sha256=digest,status='complete',seconds=duration(raw),
                                             sha256=hashlib.sha256(raw).hexdigest())))
        seconds=duration(raw)
        if 102<=seconds<=138:
            rejected=folder/'voice-initial-pacing-rejected.wav'
            if not rejected.exists():
                rejected.write_bytes(voice.read_bytes())
            voice.write_bytes(raw)
            # ASR and alignment must always correspond to the selected actual take.
            for name in ('words.json','whisper-raw.json','timing_qc.json'):
                path=folder/name
                if path.exists():
                    path.replace(folder/('previous-voice-'+name))
            metadata.update(pacing_repair=attempt,narration_seconds=seconds,voice_sha256=hashlib.sha256(raw).hexdigest())
            (folder/'voice_metadata.json').write_text(json.dumps(metadata),encoding='utf-8')
            return True
    raise ValueError('Charon pacing remains outside 102–138 seconds after two corrections; rendering blocked')
