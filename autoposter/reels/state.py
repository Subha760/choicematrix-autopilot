"""Durable queue, configuration and publication checkpoints, independent of daily posts."""
import copy
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from autoposter.storage import StateStore


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def validate(config):
    for name in ('enabled', 'auto_publish', 'free_api_projects_confirmed'):
        if type(config.get(name)) is not bool:
            raise ValueError(f'{name} must be a boolean')
    if not isinstance(config.get('brief'), str) or len(config['brief']) > 4000:
        raise ValueError('Provide a brief of at most 4000 characters')
    if not re.fullmatch(r'[a-zA-Z0-9_-]{0,40}', config.get('kaggle_owner', '')):
        raise ValueError('Invalid Kaggle owner')
    if config.get('duration_seconds') != 120 or config.get('scene_count') != 12:
        raise ValueError('This preset uses twelve scenes in a 120-second Hindi Reel')
    if not config.get('platforms') or set(config['platforms']) - {'ig', 'fb', 'threads'}:
        raise ValueError('Choose ig, fb and/or threads')
    if type(config.get('weekday')) is not int or not 0 <= config['weekday'] <= 6:
        raise ValueError('weekday must be Monday=0 through Sunday=6')
    if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', config.get('time_ist', '')):
        raise ValueError('time_ist must be HH:MM')
    for name, low, high in [('gpu_budget_seconds', 600, 14400),
                            ('weekly_gpu_budget_seconds', 600, 21600)]:
        if type(config.get(name)) is not int or not low <= config[name] <= high:
            raise ValueError(f'Invalid {name}')
    for name in ('gemini_model', 'tts_model', 'voice'):
        if not re.fullmatch(r'[a-zA-Z0-9._-]{1,80}', config.get(name, '')):
            raise ValueError(f'Invalid {name}')
    if config.get('content_profile', 'documentary') not in ('documentary', 'mythology_cutout'):
        raise ValueError('Unknown Reel content profile')
    if config.get('visual_direction', 'legacy') not in ('legacy', 'reference_v2', 'cutout_v1','ai_video_v1'):
        raise ValueError('Unknown visual direction')
    if config.get('visual_direction') in ('cutout_v1','ai_video_v1') and config.get('content_profile') != 'mythology_cutout':
        raise ValueError('The illustrated animation engine requires the mythology profile')
    if config.get('style_reference_sha256') and not re.fullmatch(r'[a-f0-9]{64}',config['style_reference_sha256']):
        raise ValueError('Invalid shared visual-reference fingerprint')
    if config.get('overlay_mode', 'subtitles') not in ('subtitles', 'emphasis', 'none'):
        raise ValueError('Unknown on-screen text mode')
    if config.get('overlay_mode') == 'emphasis' and config.get('content_profile') != 'mythology_cutout':
        raise ValueError('Emphasis overlays require the structured mythology storyboard')
    if not re.fullmatch(r'[a-z0-9-]{0,50}', config.get('story_id', '')):
        raise ValueError('Invalid mythology story ID')
    if config.get('content_profile') == 'mythology_cutout' and (
            config['voice'] != 'Charon' or not config['tts_model'].startswith('gemini-3.8-')):
        raise ValueError('The mythology profile requires Gemini 3.8 TTS with Charon for per-beat delivery')
    if config['enabled'] and (not config['brief'].strip() or not config['kaggle_owner']
                              or not config['free_api_projects_confirmed']):
        raise ValueError('Set the brief, correct Kaggle account and confirmed free API projects before enabling')
    return config


class Store:
    def __init__(self, directory, root):
        self.directory = Path(directory)
        self.root = Path(root)
        self.db = StateStore(self.directory)

    def config(self):
        template = json.loads((self.root / 'reels.example.json').read_text(encoding='utf-8'))
        return validate({**template, **self.db.read('config', template)})

    def configure(self, **changes):
        initial = self.config()
        with self.db.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT payload FROM documents WHERE name='config'").fetchone()
            config = {**initial, **json.loads(row[0])} if row else initial
            config.update(changes)
            validate(config)
            db.execute("INSERT INTO documents VALUES ('config',?,1) ON CONFLICT(name) "
                       "DO UPDATE SET payload=excluded.payload,version=version+1", (json.dumps(config),))
        return config

    def jobs(self):
        with self.db.connect() as db:
            return [json.loads(row[0]) for row in db.execute(
                "SELECT payload FROM documents WHERE name LIKE 'reel:%' ORDER BY name")]

    def save(self, job):
        job['updated_at'] = utcnow()
        self.db.write('reel:' + job['id'], job)

    def enqueue(self, brief=None, slot=None):
        config = self.config()
        if brief is not None:
            config['brief'] = brief
        if not config['brief'].strip():
            raise ValueError('Tell me the video topic and style first')
        if not config['kaggle_owner'] or not config['free_api_projects_confirmed']:
            raise ValueError('Connect the correct Kaggle account and verify free API projects before queueing a Reel')
        # Config is frozen with this job. Changes cannot alter media during publication.
        config = copy.deepcopy(validate(config))
        token = uuid.uuid4().hex[:20]
        job = dict(id=token, status='queued', created_at=utcnow(), config=config,
                   slot=slot, cleanup={}, kernel=f"{config['kaggle_owner']}/cm-reel-{token}",
                   dataset=f"{config['kaggle_owner']}/cm-reel-input-{token}")
        with self.db.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = db.execute("SELECT payload FROM documents WHERE name LIKE 'reel:%'").fetchall()
            jobs = [json.loads(row[0]) for row in rows]
            if slot and any(j.get('slot') == slot for j in jobs):
                return None
            if any(j['status'] not in ('complete', 'cancelled', 'failed') for j in jobs):
                raise ValueError('A Reel is already pending; finish or inspect it first')
            if slot and config.get('visual_direction') in ('cutout_v1','ai_video_v1'):
                from .storytelling import sources
                catalog=sources(self.root)
                used={j.get('entry',{}).get('story',{}).get('id') or j['config'].get('story_id')
                      for j in jobs if j['status']=='complete' or any(
                          j.get(p,{}).get('status')=='published' for p in j['config']['platforms'])}
                ordered=([config['story_id']] if config.get('story_id') in catalog else [])+list(catalog)
                selected=next((s for s in ordered if s not in used),None)
                if not selected:
                    raise ValueError('Reviewed mythology catalog exhausted; add researched evidence before another weekly Reel')
                config.update(story_id=selected,brief='An original researched Hindi Hindu mythology story: '+catalog[selected]['title'])
            db.execute('INSERT INTO documents VALUES (?,?,1)', ('reel:' + token, json.dumps(job)))
        return job

    def status_text(self):
        config = self.config()
        mode = 'weekly schedule on' if config['enabled'] else ('weekly schedule off' if config['brief'].strip() else 'waiting for your brief')
        lines = ['Hindi Reels: ' + mode,
                 f"120 seconds · Gemini {config['voice']} Hindi voice · Groq timing · AI-selected music",
                 ('Rendering: automatic character assets and jointed 2D animation on Kaggle' if config.get('visual_direction')=='cutout_v1'
                  else 'Rendering: ComfyUI / Wan 2.2 on Kaggle; no VM video rendering'),
                 'Automatic publishing: ' + ('on' if config['auto_publish'] else 'off'),
                 'Kaggle account: ' + (config['kaggle_owner'] or 'connection required')]
        if config.get('visual_direction') == 'reference_v2':
            lines.append('Video style: designed 2D characters and moving shots; awaiting visual review')
        if config.get('visual_direction') == 'cutout_v1':
            lines.append('Video style: generated character rigs, expressions, gestures and 36 cuts; visual QC required')
        if config.get('visual_direction') == 'ai_video_v1':
            lines.append('Video style: 36 real AI-generated moving clips, guided by consistent character/style references')
        for job in self.jobs()[-3:]:
            lines.append(f"{job['id']}: {job['status']}" + (' · ' + job['error'] if job.get('error') else ''))
        return '\n'.join(lines)
