"""One bounded worker; external writes are checkpointed before sending, never blindly retried."""
import json
import os
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests
from autoposter import platforms
from autoposter.errors import RequestRejected
from autoposter.storage import worker_lock
from .state import Store, utcnow
from . import ai
from .kaggle import Client

ROOT = Path(__file__).resolve().parents[2]
IST = timezone(timedelta(hours=5, minutes=30))


def getenv(name, required=False):
    value = os.getenv(name, '').strip()
    if required and not value:
        raise ValueError('Missing ' + name)
    return value


def load_env():
    path = ROOT / '.env'
    if os.getenv('AUTOPILOT_LOAD_ENV', 'true').lower() == 'true' and path.exists():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            if line.strip() and not line.lstrip().startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                os.environ.setdefault(key.strip(), value.strip())


def get_store():
    directory = getenv('REEL_STATE_DIR') or str(Path(getenv('AUTOPILOT_STATE_DIR') or ROOT / 'state') / 'reels')
    return Store(directory, ROOT)


def preflight(config, online=False, client_factory=Client):
    results = dict(brief=bool(config['brief'].strip()), kaggle_owner=bool(config['kaggle_owner']),
                   free_api_projects=config['free_api_projects_confirmed'],
                   gemini_key=bool(getenv('GEMINI_API_KEY')), groq_key=bool(getenv('GROQ_API_KEY')),
                   hindi_font=(ROOT / 'fonts/NotoSansDevanagari-Regular.ttf').is_file(),
                   reviewed_text_model=config['gemini_model'] in ai.TEXT_MODELS,
                   reviewed_tts_model=config['tts_model'] in ai.TTS_MODELS)
    if config.get('content_profile') == 'mythology_cutout':
        try:
            catalog = ai.storytelling.sources(ROOT)
            results['mythology_evidence'] = not config.get('story_id') or config['story_id'] in catalog
        except (ValueError, OSError, KeyError):
            results['mythology_evidence'] = False
    if config.get('visual_direction') == 'cutout_v1':
        results['animation_title_font'] = (ROOT/'fonts/Poppins-Bold.ttf').is_file()
    for platform in config['platforms']:
        fields = {'ig': ('META_PAGE_TOKEN', 'IG_USER_ID'), 'fb': ('META_PAGE_TOKEN', 'FB_PAGE_ID'),
                  'threads': ('THREADS_ACCESS_TOKEN', 'THREADS_USER_ID')}[platform]
        results[platform + '_credentials'] = all(getenv(n) for n in fields)
    if online:
        try:
            client_factory(config['kaggle_owner'])
            results['kaggle_identity'] = True
        except Exception:
            results['kaggle_identity'] = False
        try:
            response = requests.get(ai.GEMINI.rstrip('/'), headers={'x-goog-api-key': getenv('GEMINI_API_KEY', True)},
                                    params={'pageSize': 1000}, timeout=(10, 30))
            models = {m['name'].removeprefix('models/') for m in ai.checked(response).get('models', [])}
            results['text_model_available'] = config['gemini_model'] in models
            results['tts_model_available'] = config['tts_model'] in models
        except Exception:
            results['text_model_available'] = results['tts_model_available'] = False
        if config.get('visual_direction') in ('cutout_v1','ai_video_v1'):
            for platform in config['platforms']:
                try:
                    user_id=getenv({'ig':'IG_USER_ID','fb':'FB_PAGE_ID','threads':'THREADS_USER_ID'}[platform],True)
                    token=getenv('THREADS_ACCESS_TOKEN' if platform=='threads' else 'META_PAGE_TOKEN',True)
                    base='https://graph.threads.net/v1.0/' if platform=='threads' else 'https://graph.facebook.com/'+(getenv('META_GRAPH_VERSION') or 'v26.0')+'/'
                    response=requests.get(base+user_id,params={'fields':'id'},headers={'Authorization':'Bearer '+token},timeout=(10,30))
                    results[platform+'_account_access']=response.ok and str(response.json().get('id'))==user_id
                except Exception:
                    results[platform+'_account_access']=False
    return results


class Publisher:
    json = json
    getenv = staticmethod(getenv)

    def __init__(self, job, store, video_url):
        self.job, self.store, self.video_url = job, store, video_url

    def public_url(self, path):
        if path != 'kaggle-output/reel.mp4':
            raise ValueError('Unexpected Reel media path')
        return self.video_url

    def publication_checkpoint(self, entry, platform):
        self.job[platform] = entry[platform]
        self.store.save(self.job)

    @staticmethod
    def request(method, url, token, data):
        try:
            response = requests.request(method, url, headers={'Authorization': 'Bearer ' + token},
                data=data if method == 'POST' else None, params=data if method == 'GET' else None,
                timeout=(10, 45))
            payload = response.json()
        except (requests.RequestException, ValueError):
            raise RuntimeError('Ambiguous publishing response; inspect the saved checkpoint') from None
        if not response.ok or not isinstance(payload, dict) or 'error' in payload:
            if method == 'POST' and (response.status_code >= 500 or response.status_code == 429):
                raise RuntimeError('Ambiguous publishing mutation')
            raise RequestRejected(response.status_code, (payload.get('error') or {}).get('code')
                                  if isinstance(payload, dict) else None)
        return payload

    def meta_request(self, method, endpoint, token, data=None):
        version = getenv('META_GRAPH_VERSION') or 'v26.0'
        return self.request(method, f'https://graph.facebook.com/{version}/{endpoint}', token, data)

    def threads_request(self, method, endpoint, token, data=None):
        return self.request(method, 'https://graph.threads.net/v1.0/' + endpoint, token, data)


def publish(job, store, client):
    if job['config'].get('visual_direction') in ('cutout_v1','ai_video_v1'):
        from .engine.review import passed
        if not passed(job.get('visual_review',{}),job.get('manifest',{})):
            job.update(status='needs_visual_review',error='Animation quality review has not passed for this media')
            store.save(job)
            return
    # Recovering an in-flight mutation is a reconciliation task, not permission to send it again.
    if any(job.get(p, {}).get('status') == 'attempting' for p in job['config']['platforms']):
        job.update(status='needs_reconciliation', error='A publishing response was interrupted; inspect platform IDs before retrying')
        store.save(job)
        return
    manifest, video_url = client.result(job)
    if manifest != job['manifest']:
        raise ValueError('Rendered media changed after it was ready')
    adapter = Publisher(job, store, video_url)
    entry = dict(job['entry'], video={'path': 'kaggle-output/reel.mp4'})
    for platform in job['config']['platforms']:
        entry[platform] = job[platform]
        if job[platform]['status'] == 'published':
            continue
        try:
            {'ig': platforms.instagram, 'fb': platforms.facebook, 'threads': platforms.threads}[platform](adapter, entry)
        except Exception as exc:
            if job[platform]['status'] == 'attempting':
                job.update(status='needs_reconciliation', error='Publishing needs account review; no automatic duplicate attempt')
            elif isinstance(exc, RequestRejected):
                job.update(status='needs_attention', error='Platform request rejected; inspect permissions or media status')
            else:
                job['error'] = 'Platform polling interrupted; will check the existing container again'
            store.save(job)
            return
    if all(job[p]['status'] == 'published' for p in job['config']['platforms']):
        job.update(status='cleaning', published_at=utcnow(), error=None)
        store.save(job)


def weekly_slot(config, now):
    now = now.astimezone(IST)
    if not config['enabled'] or not config['brief'].strip():
        return None
    hour, minute = map(int, config['time_ist'].split(':'))
    if now.weekday() != config['weekday'] or (now.hour, now.minute) < (hour, minute):
        return None
    return now.date().isoformat()


def advance(store, job, client_factory=Client, prepare=ai.prepare):
    config = job['config']
    if job['status'] == 'publishing' and not store.config()['auto_publish'] and not store.db.read(
            'publish:' + job['id'], {}).get('requested'):
        job['status'] = 'ready'
        store.save(job)
        return
    client = client_factory(config['kaggle_owner'])
    folder = store.directory / 'jobs' / job['id']
    if job.get('qualification')=='wan_t2v':
        # Candidate previews never enter preparation, publication, or destructive cleanup.
        status=client.status(job)
        job['kaggle_status']=status
        if status=='complete':
            job.update(status='needs_visual_review',ready_at=utcnow(),
                error='Text-to-video preview finished; inspect actual motion and identity before a full Reel')
        elif status in ('error','failed','cancelled','canceled'):
            job.update(status='failed',error='Text-to-video qualification failed; no automatic GPU rerun')
        elif status in ('queued','running'):
            job.update(status='benchmark_rendering',error='Waiting for a free Kaggle GPU' if status=='queued' else None)
        store.save(job)
        return
    if job['status'] == 'queued':
        checks = preflight(config)
        if not all(checks.values()):
            job.update(status='needs_attention', error='Setup required: ' + ', '.join(k for k, v in checks.items() if not v))
            store.save(job)
            return
        job['status'] = 'preparing'
        store.save(job)
        job['entry'] = prepare(config, getenv, store.root, folder)
        job['status'] = 'inputs_uploading'
        store.save(job)
        client.upload_inputs(job, folder)
        job['status'] = 'inputs_processing'
        store.save(job)
    elif job['status'] == 'preparing':
        job.update(status='needs_attention', error='Preparation interrupted; inspect saved stages before retrying AI calls')
        store.save(job)
    elif job['status'] in ('inputs_uploading', 'inputs_processing'):
        if client.inputs_ready(job):
            # Reserve conservatively before submitting, including uncertain submissions.
            since = datetime.now(timezone.utc) - timedelta(days=7)
            reserved = sum(j['config']['gpu_budget_seconds'] for j in store.jobs()
                           if j.get('gpu_reserved_at') and datetime.fromisoformat(j['gpu_reserved_at']) > since)
            if reserved + config['gpu_budget_seconds'] > config['weekly_gpu_budget_seconds']:
                job['error'] = 'Waiting for the weekly GPU budget; no paid fallback'
                store.save(job)
                return
            job.update(status='submitting', gpu_reserved_at=utcnow(), error=None)
            store.save(job)
            job['kernel_version'] = client.submit(job, folder, store.root)
            job['status'] = 'rendering'
            store.save(job)
    elif job['status'] in ('submitting', 'rendering'):
        status = client.status(job)
        job['kaggle_status']=status
        if status == 'complete':
            job['manifest'], _ = client.result(job)
            if config.get('visual_direction') in ('cutout_v1','ai_video_v1'):
                from .engine import review
                job['visual_review'] = review.run(job,folder,client,
                    lambda prompt,images:ai.engine_json(config,getenv,prompt,images))
                if not review.passed(job['visual_review'],job['manifest']):
                    job.update(status='needs_visual_review',error='Generated animation needs visual correction; publishing is blocked')
                    store.save(job)
                    return
                if json.loads((folder/'render.json').read_text(encoding='utf-8')).get('qualify_templates'):
                    job['template_review'],job['template_manifest']=review.templates(job,folder,client,
                        lambda prompt,images:ai.engine_json(config,getenv,prompt,images))
                    if not review.passed(job['template_review'],job['template_manifest']):
                        job.update(status='needs_visual_review',error='Deity/vanara animation templates need correction; publishing is blocked')
                        store.save(job)
                        return
            job.update(status='ready', ready_at=utcnow(), error=None)
            for p in config['platforms']:
                job[p] = {'status': 'not_started'}
            store.save(job)
        elif status in ('error', 'failed', 'cancelled', 'canceled'):
            job.update(status='failed', error='Kaggle render failed or was cancelled; no automatic GPU rerun')
            store.save(job)
        elif status in ('running', 'queued'):
            job['status'] = 'rendering'
            if status=='queued':job['error']='Waiting for a free Kaggle GPU; video generation has not started'
            else:
                job.setdefault('kaggle_started_at', utcnow())
                if (job.get('error') or '').startswith('Waiting for a free Kaggle GPU'):job['error']=None
            store.save(job)
        # Queue time is outside our control and consumes no render budget. Keep checking
        # the same submitted run; never abandon it or submit a duplicate just for waiting.
        timeout_start = job.get('kaggle_started_at') or job['gpu_reserved_at']
        if (job['status'] == 'rendering' and status != 'queued'
                and datetime.now(timezone.utc) - datetime.fromisoformat(timeout_start) > timedelta(hours=24)):
            job.update(status='needs_attention', error='Kaggle did not finish within 24 hours; inspect the existing job')
            store.save(job)
    elif job['status'] == 'ready':
        if (config['auto_publish'] and store.config()['auto_publish']) or store.db.read('publish:' + job['id'], {}).get('requested'):
            job['status'] = 'publishing'
            store.save(job)
    elif job['status'] == 'publishing':
        publish(job, store, client)
    elif job['status'] == 'cleaning':
        client.cleanup(job, store.save)
        expected = (store.directory / 'jobs' / job['id']).resolve()
        if folder.resolve() != expected or not expected.is_relative_to((store.directory / 'jobs').resolve()):
            raise ValueError('Unsafe temporary input path')
        shutil.rmtree(expected, ignore_errors=False) if expected.exists() else None
        job.update(status='complete', cleaned_at=utcnow(), error=None)
        store.save(job)


ACTIVE = {'queued', 'preparing', 'inputs_uploading', 'inputs_processing', 'submitting', 'rendering',
          'ready', 'publishing', 'cleaning','benchmark_submitting','benchmark_rendering'}


def tick(store):
    with worker_lock(store.directory):
        config = store.config()
        slot = weekly_slot(config, datetime.now(IST))
        if slot:
            try:
                store.enqueue(slot=slot)
            except ValueError:
                pass  # Existing pending job takes precedence.
        for job in store.jobs():
            if job['status'] not in ACTIVE or job.get('next_poll', 0) > time.time():
                continue
            try:
                advance(store, job)
            except Exception as exc:
                if (job['config'].get('visual_direction') in ('cutout_v1','ai_video_v1') and job['status']=='preparing'
                        and isinstance(exc,ai.TemporaryAIError)):
                    attempts=job.get('temporary_ai_failures',0)+1
                    job['temporary_ai_failures']=attempts
                    if attempts<=3:
                        job.update(status='queued',error='Temporary AI outage; retrying from saved stages',
                                   next_poll=time.time()+60*2**(attempts-1))
                        store.save(job)
                        continue
                # Never log exception strings containing credentials or signed URLs.
                job['error'] = 'Worker check failed (' + type(exc).__name__ + '); inspect setup and saved checkpoint'
                job['failures'] = job.get('failures', 0) + 1
                # Read-only polling/cleanup can retry; preparation and uncertain writes require review.
                if job['status'] in ('preparing', 'inputs_uploading', 'submitting') or job['failures'] >= 12:
                    job['resume_status'] = job['status']
                    job['status'] = 'needs_attention'
            job['next_poll'] = time.time() + 60
            store.save(job)
