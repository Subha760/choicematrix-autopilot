"""Owner-checked private jobs. Never downloads the Reel to the VM or uploads API secrets."""
import contextlib
import io
import json
import os
import re
import shutil
from pathlib import Path
from urllib.parse import urlparse, urljoin
import requests
from . import reference_visuals


def safe_output_url(url):
    parsed = urlparse(url)
    host = parsed.hostname or ''
    return (parsed.scheme == 'https' and not parsed.username and not parsed.password
            and parsed.port in (None, 443) and (host == 'storage.googleapis.com'
            or host.endswith('.storage.googleapis.com') or host.endswith('.googleusercontent.com')
            or host in ('kaggleusercontent.com', 'www.kaggleusercontent.com')))


def fetch_output(url, headers=None):
    """Follow only official storage redirects, never arbitrary hosts from a Location header."""
    for _ in range(5):
        if not safe_output_url(url):
            raise ValueError('Kaggle output redirect is outside the approved storage hosts')
        response = requests.get(url, headers=headers, stream=True, allow_redirects=False, timeout=(10, 30))
        if response.status_code not in (301, 302, 303, 307, 308):
            return response
        location = response.headers.get('Location')
        response.close()
        if not location:
            raise ValueError('Kaggle output redirect has no destination')
        url = urljoin(url, location)
    raise ValueError('Too many Kaggle output redirects')


def check_manifest(value, visual_direction=None):
    if (not isinstance(value, dict) or value.get('version') != 1 or value.get('file') != 'reel.mp4'
            or value.get('video_codec') != 'h264' or value.get('audio_codec') != 'aac'
            or value.get('width') != 1080 or value.get('height') != 1920
            or type(value.get('duration')) not in (float, int) or not 119.5 <= value['duration'] <= 120.5
            or type(value.get('bytes')) is not int or not 1000 <= value['bytes'] <= 48 * 1024 * 1024
            or not re.fullmatch(r'[a-f0-9]{64}', value.get('sha256', ''))):
        raise ValueError('Kaggle output failed the Reel media contract')
    if visual_direction == reference_visuals.DIRECTION and (
            value.get('keyframe_conditioned') is not True or value.get('looped') is not False
            or type(value.get('generated_shots')) is not int or not 24 <= value['generated_shots'] <= 48):
        raise ValueError('Rendered media did not use the designed character keyframes and native moving shots')
    if visual_direction == 'cutout_v1' and (
            value.get('engine')!='cutout-v1' or value.get('jointed_animation') is not True
            or value.get('automatic_assets') is not True or value.get('looped') is not False
            or value.get('generated_shots')!=36 or value.get('visual_review_required') is not True
            or any(not re.fullmatch(r'[a-f0-9]{64}',value.get(k,'')) for k in
                   ('stage_sha256','script_sha256','voice_sha256','asset_manifest_sha256'))):
        raise ValueError('Rendered media did not use the automatic illustrated animation engine')
    if visual_direction=='ai_video_v1' and (value.get('engine')!='ai-video-v1' or value.get('native_ai_video') is not True
            or value.get('jointed_animation') is not False or value.get('automatic_assets') is not True
            or value.get('looped') is not False or value.get('keyframe_conditioned') is not True
            or value.get('generated_shots')!=36 or value.get('motion_qc') is not None and (
                value['motion_qc'].get('passed') is not True or value['motion_qc'].get('shots_checked')!=36)):
        raise ValueError('Native AI-video media contract failed; no cutout or looping fallback')
    return value


class Client:
    def __init__(self, owner):
        if not owner:
            raise ValueError('Choose the correct Kaggle account first')
        config_dir = Path(os.getenv('KAGGLE_CONFIG_DIR') or Path.home() / '.kaggle')
        if not (os.getenv('KAGGLE_API_TOKEN') or (os.getenv('KAGGLE_USERNAME') and os.getenv('KAGGLE_KEY'))
                or (config_dir / 'access_token').exists() or (config_dir / 'kaggle.json').exists()):
            raise ValueError('Kaggle API credential is not installed; no interactive login from the daemon')
        # Kaggle may print authentication instructions; do not expose tokens or invoke browser login.
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                from kaggle.api.kaggle_api_extended import KaggleApi
                self.api = KaggleApi()
                self.api.authenticate()
        except SystemExit:
            raise ValueError('Kaggle credential is invalid or expired; reconnect the configured account') from None
        actual = self.api.get_config_value('username')
        if not actual or actual.lower() != owner.lower():
            raise ValueError('Kaggle API account does not match the configured owner')
        self.owner = owner

    def owned(self, job, kind):
        if not re.fullmatch(r'[a-f0-9]{20}', job['id']):
            raise ValueError('Invalid job identity')
        prefix = 'cm-reel-' if kind == 'kernel' else 'cm-reel-input-'
        if kind=='kernel' and job.get('qualification')=='wan_t2v':
            if job.get('review_preview') is not True or job.get('publishable') is not False:
                raise ValueError('Text-to-video qualification must remain unpublished')
            prefix='cm-wan-t2v-qualification-'
        expected = self.owner + '/' + prefix + job['id']
        if job.get(kind) != expected:
            raise ValueError('Refusing to access a resource outside this app-owned job')
        return expected

    def upload_inputs(self, job, folder):
        ref = self.owned(job, 'dataset')
        # Copy ONLY the three prepared inputs, not arbitrary .env files or source trees.
        private = Path(folder) / 'upload'
        private.mkdir(exist_ok=True)
        allowed = {'render.json', 'words.json', 'narration.wav', 'Hindi.ttf', 'dataset-metadata.json'}
        render = json.loads((Path(folder)/'render.json').read_text(encoding='utf-8')) if (Path(folder)/'render.json').exists() else {}
        seeds = set()
        if render.get('visual_direction') in ('cutout_v1','ai_video_v1'):
            from .engine import director
            staged = json.loads((Path(folder)/'engine-stage.json').read_text(encoding='utf-8'))
            if render['visual_direction']=='cutout_v1':
                director.validate(staged['stage'],staged['plan'],render['timeline'])
                board=staged['stage']
            else:
                from .engine import video_director
                timeline=[dict(start=render['timeline'][i*3]['start'],end=render['timeline'][i*3+2]['end']) for i in range(12)]
                board=video_director.validate(staged['board'],staged['plan'],timeline)
            if (staged['script_sha256']!=render['script_sha256']
                    or director.fingerprint(board)!=render['stage_sha256']):
                raise ValueError('Animation direction does not match the reviewed inputs')
            seeds = {'engine-stage.json','Title.ttf'} if render['visual_direction']=='cutout_v1' else {'engine-stage.json','timing_qc.json'}
            if render.get('style_reference_sha256'):
                import hashlib
                if hashlib.sha256((Path(folder)/'Style.png').read_bytes()).hexdigest()!=render['style_reference_sha256']:
                    raise ValueError('Shared style image changed after preparation')
                seeds.add('Style.png')
            allowed.update(seeds)
        if render.get('visual_direction') == reference_visuals.DIRECTION:
            reference_visuals.validate(render, folder)
            seeds = set(render['seed_images'])
            allowed.update(seeds)
        if any(p.name not in allowed or not p.is_file() for p in private.iterdir()):
            raise ValueError('Unexpected file in private upload staging directory; refusing upload')
        for name in ('render.json', 'words.json', 'narration.wav', 'Hindi.ttf'):
            shutil.copyfile(Path(folder) / name, private / name)
        for name in sorted(seeds):
            shutil.copyfile(Path(folder)/name, private/name)
        (private / 'dataset-metadata.json').write_text(json.dumps({
            'id': ref, 'title': 'CM Reel Input ' + job['id'],
            'licenses': [{'name': 'other'}], 'isPrivate': True}), encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):
            result = self.api.dataset_create_new(str(private), public=False, quiet=True,
                                                  convert_to_csv=False)
        if getattr(result, 'error', None):
            raise RuntimeError('Kaggle rejected private inputs')

    def inputs_ready(self, job):
        return self.api.dataset_status(self.owned(job, 'dataset')).lower() in ('ready', 'complete')

    def submit(self, job, folder, root):
        ref = self.owned(job, 'kernel')
        if job['config'].get('visual_direction') in ('cutout_v1','ai_video_v1'):
            self.require_free_gpu(job['config']['gpu_budget_seconds'])
        source = Path(folder) / 'kernel'
        source.mkdir(exist_ok=True)
        if job['config'].get('visual_direction') in ('cutout_v1','ai_video_v1'):
            from .engine.bundle import source_code
            (source/'worker.py').write_text(source_code(root,native=job['config']['visual_direction']=='ai_video_v1'),encoding='utf-8')
        else:
            shutil.copyfile(Path(root) / 'autoposter/reels/kaggle_worker.py', source / 'worker.py')
        metadata = {'id': ref, 'title': 'CM Reel ' + job['id'], 'code_file': 'worker.py',
                    'language': 'python', 'kernel_type': 'script', 'is_private': True,
                    'enable_gpu': True, 'enable_internet': True, 'dataset_sources': [job['dataset']],
                    'kernel_sources': [], 'competition_sources': [],
                    'machine_shape': 'NvidiaTeslaT4'}
        (source / 'kernel-metadata.json').write_text(json.dumps(metadata), encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):
            result = self.api.kernels_push(str(source), timeout=str(job['config']['gpu_budget_seconds']), acc='NvidiaTeslaT4')
        if getattr(result, 'error', None):
            raise RuntimeError('Kaggle rejected the render job')
        return getattr(result, 'version_number', None)

    def require_free_gpu(self, seconds):
        # Use timedelta.total_seconds(): SDK JSON formatting can discard whole days.
        with self.api.build_kaggle_client() as api:
            quota = api.kernels.kernels_api_client.get_accelerator_quota_statistics().gpu_quota
        if quota.is_pay_to_scale_enabled is not False:
            raise ValueError('Free-only GPU jobs require paid scaling to be disabled')
        available = (quota.total_time_allowed-quota.time_used-quota.time_reserved).total_seconds()
        if available < seconds:
            raise ValueError('Not enough unreserved free GPU quota; no paid fallback')
        return available

    def status(self, job):
        result = self.api.kernels_status(self.owned(job, 'kernel'))
        return result.status.name.lower()

    def outputs(self, job):
        from kagglesdk.kernels.types.kernels_api_service import ApiListKernelSessionOutputRequest
        owner, slug = self.owned(job, 'kernel').split('/')
        request = ApiListKernelSessionOutputRequest()
        request.user_name, request.kernel_slug = owner, slug
        request.page_size = 100
        with self.api.build_kaggle_client() as api:
            response = api.kernels.kernels_api_client.list_kernel_session_output(request)
        outputs = {}
        for item in response.files or []:
            if item.file_name in ('reel.mp4', 'manifest.json', 'asset-review.jpg', 'frame-review.jpg','style-review.jpg',
                                 'rig-validation.mp4','rig-validation.json','rig-review.jpg','rig-asset-review.jpg',
                                 'engine-error.json','engine-progress.json','engine-runtime.log',
                                 't2v-preview.mp4','t2v-review.jpg','benchmark-manifest.json'):
                if not safe_output_url(item.url):
                    raise ValueError('Kaggle output URL is outside the approved storage hosts')
                outputs[item.file_name] = item.url
        return outputs

    def result(self, job):
        outputs = self.outputs(job)
        if not {'reel.mp4', 'manifest.json'} <= set(outputs):
            raise ValueError('Kaggle did not produce the complete Reel')
        # JSON only. The video remains on Kaggle storage.
        with fetch_output(outputs['manifest.json']) as response:
            response.raise_for_status()
            raw = b''
            for chunk in response.iter_content(4096):
                raw += chunk
                if len(raw) > 16384:
                    raise ValueError('Output manifest exceeds 16KB')
        manifest = check_manifest(json.loads(raw), job.get('config', {}).get('visual_direction'))
        # Prove an unauthenticated fetch works before passing the URL to Meta.
        with fetch_output(outputs['reel.mp4'], headers={'Range': 'bytes=0-0'}) as response:
            if response.status_code not in (200, 206):
                raise ValueError('Temporary video is not anonymously accessible')
            total = response.headers.get('Content-Range', '').rsplit('/', 1)[-1]
            size = total if total.isdigit() else response.headers.get('Content-Length', '')
            if not size.isdigit() or int(size) != manifest['bytes']:
                raise ValueError('Remote video size disagrees with the render manifest')
            video_url = response.url
        return manifest, video_url

    def review_artifacts(self, job, templates=False):
        outputs = self.outputs(job)
        images = []
        names=['rig-asset-review.jpg','rig-review.jpg'] if templates else ['asset-review.jpg','frame-review.jpg']
        if job['config'].get('style_reference_sha256'):
            names.append('style-review.jpg')
        for name in names:
            if name not in outputs:
                raise ValueError('Automatic character/frame contact sheets are missing')
            raw = b''
            with fetch_output(outputs[name]) as response:
                response.raise_for_status()
                for chunk in response.iter_content(65536):
                    raw += chunk
                    if len(raw)>2*1024*1024:
                        raise ValueError('Animation contact sheet is too large')
            if not raw.startswith(b'\xff\xd8'):
                raise ValueError('Invalid animation contact sheet')
            images.append(raw)
        return images

    def qualification_result(self,job):
        outputs=self.outputs(job)
        if not {'rig-validation.json','rig-validation.mp4'}<=set(outputs):
            raise ValueError('Character template qualification did not complete')
        with fetch_output(outputs['rig-validation.json']) as response:
            response.raise_for_status();raw=b''
            for chunk in response.iter_content(4096):
                raw+=chunk
                if len(raw)>16384:raise ValueError('Oversized character qualification manifest')
        result=json.loads(raw)
        if (result.get('file')!='rig-validation.mp4' or result.get('duration')!=32 or result.get('public_story') is not False
                or set(result.get('archetypes',[]))!={'deity-4','vanara-2'}
                or result.get('style_reference_sha256')!=job['config'].get('style_reference_sha256')
                or not re.fullmatch(r'[a-f0-9]{64}',result.get('sha256',''))
                or not re.fullmatch(r'[a-f0-9]{64}',result.get('fixture_sha256',''))):
            raise ValueError('Invalid character qualification media contract')
        with fetch_output(outputs['rig-validation.mp4'],headers={'Range':'bytes=0-0'}) as response:
            if response.status_code not in (200,206):
                raise ValueError('Character validation clip is unavailable')
        return result

    def cleanup(self, job, save):
        # No user notebooks, benchmark notebooks or unrelated datasets can be deleted here.
        if job.get('status') != 'cleaning' or not all(
                job.get(p, {}).get('status') == 'published' for p in job['config']['platforms']):
            raise ValueError('Cleanup requires confirmed publication on every selected platform')
        for kind in ('kernel', 'dataset'):
            ref = self.owned(job, kind)
            if job['cleanup'].get(kind):
                continue
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    if kind == 'kernel':
                        self.api.kernels_delete(ref, no_confirm=True)
                    else:
                        owner, slug = ref.split('/')
                        self.api.dataset_delete(owner, slug, no_confirm=True)
            except Exception as exc:
                if getattr(getattr(exc, 'response', None), 'status_code', None) != 404:
                    raise
            job['cleanup'][kind] = True
            save(job)
