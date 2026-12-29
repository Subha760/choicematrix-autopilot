"""Pinned local ComfyUI runtime, used only on Kaggle, without custom/paid nodes."""
import hashlib
import importlib.metadata
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

COMMIT = '4ff9e8438fef74e5953a852e9ce22b738f0c837a'
BASE = 'http://127.0.0.1:8188'


def run(command, timeout=600, **kwargs):
    subprocess.run(command, check=True, timeout=timeout, **kwargs)


def install(directory, image_models=True):
    directory = Path(directory)
    if not directory.exists():
        run(['git', 'clone', '--depth', '1', '--branch', 'v0.47.0',
             'https://github.com/Comfy-Org/ComfyUI.git', str(directory)])
    actual = subprocess.check_output(['git', '-C', str(directory), 'rev-parse', 'HEAD'], text=True).strip()
    if actual != COMMIT:
        raise ValueError('ComfyUI revision does not match the reviewed engine')
    constraints = directory.parent / 'constraints.txt'
    constraints.write_text('\n'.join(f'{n}=={importlib.metadata.version(n)}'
                                    for n in ('torch', 'torchvision', 'numpy')))
    run([sys.executable, '-m', 'pip', 'install', '--no-cache-dir', '-r',
         str(directory / 'requirements.txt'), '-c', str(constraints)])
    for spec in json.loads(Path(__file__).with_name('models.json').read_text()) if image_models else []:
        target = directory / 'models' / spec['directory'] / spec['name']
        target.parent.mkdir(parents=True, exist_ok=True)
        marker = target.with_suffix('.sha256')
        if (target.is_file() and target.stat().st_size == spec['bytes']
                and marker.is_file() and marker.read_text() == spec['sha256']):
            continue
        partial = target.with_suffix('.partial')
        digest = hashlib.sha256()
        url = f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/{spec['path']}"
        with requests.get(url, stream=True, timeout=(30, 180)) as response:
            response.raise_for_status()
            with partial.open('wb') as out:
                for chunk in response.iter_content(8 * 1024 * 1024):
                    out.write(chunk)
                    digest.update(chunk)
        if partial.stat().st_size != spec['bytes'] or digest.hexdigest() != spec['sha256']:
            raise ValueError('Pinned asset model checksum mismatch')
        partial.replace(target)
        marker.write_text(spec['sha256'])
    return directory


class Runtime:
    def __init__(self, directory, log, video=False):
        if video not in (False, True, 'wan_t2v'):
            raise ValueError('Unknown reviewed ComfyUI runtime')
        self.directory, self.log, self.process = Path(directory), Path(log), None
        self.video=video

    def __enter__(self):
        self.logfile = self.log.open('a')
        arguments=[sys.executable, str(self.directory / 'main.py'),
            '--listen', '127.0.0.1', '--port', '8188', '--cuda-device', '0', '--force-fp16',
            '--fp16-text-enc', '--fp32-vae', '--disable-all-custom-nodes', '--disable-partner-nodes',
            '--disable-auto-launch', '--disable-dynamic-vram', '--disable-pinned-memory',
            '--use-pytorch-cross-attention', '--cache-none']
        if self.video:
            arguments.remove('--fp32-vae');arguments.append('--fp16-vae')
            if self.video is True:arguments+=['--whitelist-custom-nodes','ComfyUI-GGUF']
        self.process = subprocess.Popen(arguments, cwd=self.directory,
            stdout=self.logfile, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 180
        while True:
            try:
                response = requests.get(BASE + '/object_info', timeout=10)
                response.raise_for_status()
                required=({'UNETLoader','EmptyHunyuanLatentVideo'} if self.video=='wan_t2v' else
                    {'UnetLoaderGGUFAdvanced','WanImageToVideo'} if self.video else
                    {'ReferenceLatent','Flux2Scheduler','EmptyFlux2LatentImage'})
                if not required <= response.json().keys():
                    self.__exit__(None, None, None)
                    raise ValueError('Required reviewed model nodes are unavailable')
                return self
            except requests.RequestException:
                if self.process.poll() is not None or time.monotonic() > deadline:
                    self.__exit__(None, None, None)
                    raise RuntimeError('ComfyUI asset runtime did not start') from None
                time.sleep(3)

    def generate(self, graph, target, timeout=600):
        response = requests.post(BASE + '/prompt', json={'prompt': graph}, timeout=30)
        if response.status_code != 200 or not response.json().get('prompt_id'):
            raise ValueError('Native asset graph was rejected')
        pid, deadline = response.json()['prompt_id'], time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError('ComfyUI exited during asset generation')
            r = requests.get(BASE + '/history/' + pid, timeout=30)
            r.raise_for_status()
            item = r.json().get(pid)
            if item:
                if item.get('status', {}).get('status_str') == 'error':
                    raise RuntimeError('Asset generation failed; inspect private runtime diagnostics')
                images = item.get('outputs', {}).get('13', {}).get('images', [])
                if len(images) != 1:
                    raise ValueError('Expected exactly one generated asset')
                source = (self.directory / 'output' / images[0].get('subfolder', '') / images[0]['filename']).resolve()
                if not source.is_relative_to((self.directory / 'output').resolve()):
                    raise ValueError('Generated asset escaped its directory')
                shutil.copyfile(source, target)
                return
            time.sleep(2)
        raise TimeoutError('Asset generation exceeded its bounded time')

    def __exit__(self, *args):
        if self.process is not None:
            self.process.terminate()
            try:
                self.process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)
        self.logfile.close()
