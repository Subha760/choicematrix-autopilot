"""Standalone Kaggle GPU worker. No API keys, VM callbacks, paid nodes or publishing code.

Outputs reel.mp4, manifest.json and small progress/error diagnostics.
Model weights, frames and intermediates are temporary.
"""
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse
import requests

COMFY_COMMIT = '4ff9e8438fef74e5953a852e9ce22b738f0c837a'
SPECS = [
    dict(name='wan22_5b', repo='Comfy-Org/Wan_2.2_ComfyUI_Repackaged',
         revision='5df3a4a3ed0628002308022198249dbbbd045d09',
         model='wan2.2_ti2v_5B_fp16.safetensors', vae='wan2.2_vae.safetensors', fps=24, shift=5.0),
    dict(name='wan21_1_3b', repo='Comfy-Org/Wan_2.1_ComfyUI_repackaged',
         revision='d6258323e18f14c60d37899da97ca555f3118259',
         model='wan2.1_t2v_1.3B_fp16.safetensors', vae='wan_2.1_vae.safetensors', fps=16, shift=8.0)]
TEXT_ENCODER = 'umt5_xxl_fp8_e4m3fn_scaled.safetensors'
BASE = 'http://127.0.0.1:8188'


def workflow(spec, prompt, seed, prefix, frames=49, start_image=None, crop=None):
    if type(frames) is not int or frames < 49 or frames > 145 or (frames-1) % 4:
        raise ValueError('Wan shots require 4n+1 frames within the measured short-shot budget')
    if start_image and (spec['name'] != 'wan22_5b' or not re.fullmatch(r'[A-Za-z0-9_-]+\.png', start_image)):
        raise ValueError('Image-conditioned shots require a local PNG and Wan 2.2')
    graph = {
        '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': spec['model'], 'weight_dtype': 'default'}},
        '2': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': TEXT_ENCODER, 'type': 'wan', 'device': 'default'}},
        '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': spec['vae']}},
        '4': {'class_type': 'CLIPTextEncode', 'inputs': {'text': prompt + ', vertical composition, no text, no logo', 'clip': ['2', 0]}},
        '5': {'class_type': 'CLIPTextEncode', 'inputs': {'text': 'blurry, distorted face, deformed hands, extra fingers, flickering, watermark, text, logo, low quality', 'clip': ['2', 0]}},
        '6': {'class_type': 'ModelSamplingSD3', 'inputs': {'model': ['1', 0], 'shift': spec['shift']}},
        '7': {'class_type': 'Wan22ImageToVideoLatent' if spec['name'] == 'wan22_5b' else 'EmptyHunyuanLatentVideo',
              'inputs': {'width': 480, 'height': 832, 'length': frames, 'batch_size': 1}},
        '8': {'class_type': 'KSampler', 'inputs': {'model': ['6', 0], 'seed': seed, 'steps': 20, 'cfg': 5.0,
              'sampler_name': 'uni_pc', 'scheduler': 'simple', 'positive': ['4', 0], 'negative': ['5', 0],
              'latent_image': ['7', 0], 'denoise': 1.0}},
        '9': {'class_type': 'VAEDecodeTiled', 'inputs': {'samples': ['8', 0], 'vae': ['3', 0],
              'tile_size': 256, 'overlap': 64, 'temporal_size': 8, 'temporal_overlap': 4}},
        '10': {'class_type': 'SaveImage', 'inputs': {'images': ['9', 0], 'filename_prefix': prefix}}}
    if spec['name'] == 'wan22_5b':
        graph['7']['inputs']['vae'] = ['3', 0]
    if start_image:
        graph['11'] = {'class_type': 'LoadImage', 'inputs': {'image': start_image}}
        graph['7']['inputs']['start_image'] = ['11', 0]
        if crop:
            if len(crop) != 4 or any(type(n) is not int or n < 0 for n in crop) or min(crop[:2]) < 64:
                raise ValueError('Invalid keyframe crop')
            width, height, x, y = crop
            graph['12'] = {'class_type': 'ImageCrop', 'inputs': dict(image=['11', 0], width=width, height=height, x=x, y=y)}
            graph['7']['inputs']['start_image'] = ['12', 0]
    return graph


def native_frames(duration, fps=24):
    import math
    if not 2 <= duration <= 6:
        raise ValueError('Reference-style shots must last two to six seconds')
    return max(49, math.ceil(duration*fps/4)*4+1)


def download_models(comfy, spec):
    metadata = requests.get(f"https://huggingface.co/api/models/{spec['repo']}/revision/{spec['revision']}?blobs=true", timeout=60)
    metadata.raise_for_status()
    files = {f['rfilename']: f for f in metadata.json()['siblings']}
    for folder, name in [('diffusion_models', spec['model']), ('vae', spec['vae']), ('text_encoders', TEXT_ENCODER)]:
        target = comfy / 'models' / folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        info = files[f'split_files/{folder}/{name}']
        expected = info['lfs']['sha256']
        marker = target.with_suffix('.sha256')
        if target.exists() and target.stat().st_size == info['size'] and marker.exists() and marker.read_text() == expected:
            continue
        partial = target.with_suffix('.partial')
        url = f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/split_files/{folder}/{name}"
        digest = hashlib.sha256()
        with requests.get(url, stream=True, timeout=(30, 180)) as response:
            response.raise_for_status()
            with partial.open('wb') as out:
                for chunk in response.iter_content(8 * 1024 * 1024):
                    out.write(chunk)
                    digest.update(chunk)
        if partial.stat().st_size != info['size'] or digest.hexdigest() != expected:
            raise ValueError('Pinned checkpoint checksum mismatch')
        partial.replace(target)
        marker.write_text(expected)


def allowed_music(url):
    parsed = urlparse(url)
    return (parsed.scheme == 'https' and parsed.netloc == 'incompetech.com' and
            not parsed.query and not parsed.fragment and
            re.fullmatch(r'/music/royalty-free/mp3-royaltyfree/[A-Za-z0-9 _().-]+\.mp3', parsed.path))


def run(args, timeout=300, cwd=None):
    # No shell interpolation of generated text, file names or filters.
    try:
        subprocess.run(args, check=True, timeout=timeout, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b'').decode('utf-8', errors='replace')[-4000:]
        raise RuntimeError(f'{Path(args[0]).name} failed: {detail}') from None


def progress(stage, completed=0, total=12):
    record = dict(stage=stage, completed_scenes=completed, total_scenes=total,
                  updated_at=time.time())
    Path('/kaggle/working/progress.json').write_text(json.dumps(record))
    print(json.dumps(record), flush=True)


def timestamp(seconds):
    centiseconds = round(seconds * 100)
    return f'{centiseconds // 360000}:{centiseconds // 6000 % 60:02}:{centiseconds // 100 % 60:02}.{centiseconds % 100:02}'


def ass_header(emphasis=False):
    style = ('Style: Default,Noto Sans Devanagari,68,&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,'
             '1,0,0,0,100,100,0,0,1,3,1,8,90,90,220,1\n' if emphasis else
             'Style: Default,Noto Sans Devanagari,58,&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,'
             '0,0,0,0,100,100,0,0,1,3,1,2,80,80,320,1\n')
    return ('[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n'
        'WrapStyle: 0\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, '
        'OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, '
        'BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n'
        + style + '[Events]\n'
        'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n')


def subtitles(words, ratio):
    lines = []
    for i in range(0, len(words), 5):
        group = words[i:i + 5]
        # ASS control sequences must never be accepted from transcription output.
        text = ' '.join(w['word'] for w in group)
        text = text.replace('\\', '').replace('{', '').replace('}', '').replace('\n', ' ').replace('\r', ' ')
        start, end = max(0, group[0]['start'] / ratio), min(120, group[-1]['end'] / ratio)
        if end > start:
            lines.append(f'Dialogue: 0,{timestamp(start)},{timestamp(end)},Default,,0,0,0,,{text}')
    return ass_header() + '\n'.join(lines) + '\n'


def scene_durations(plan):
    timeline = plan.get('timeline')
    if not timeline:
        if plan.get('visual_direction') == 'reference_v2':
            raise ValueError('Reference-led shots require their narration-aligned timeline')
        return [10.0] * len(plan['scenes'])
    if len(timeline) != len(plan['scenes']):
        raise ValueError('Scene count and speech timeline disagree')
    previous, durations = 0.0, []
    lower, upper = (2, 6) if plan.get('visual_direction') == 'reference_v2' else (3, 20)
    for scene in timeline:
        start, end = scene['start'], scene['end']
        if abs(start-previous) > .001 or not lower <= end-start <= upper:
            raise ValueError('Invalid or discontinuous narration scene timeline')
        durations.append(end-start)
        previous = end
    if abs(previous-120) > .001:
        raise ValueError('Speech timeline must cover exactly 120 seconds')
    return durations


def emphasis_titles(timeline):
    lines = []
    for scene in timeline:
        phrases = scene['emphasis']
        if not isinstance(phrases, list) or len(phrases) != 2:
            raise ValueError('Each scene requires two short emphasis phrases')
        halfway = (scene['start']+scene['end']) / 2
        for start, end, title in [(scene['start'], halfway, phrases[0]), (halfway, scene['end'], phrases[1])]:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ,?!'\-]{0,37}", title):
                raise ValueError('Invalid emphasis title markup')
            parts = title.upper().split()
            # Only application-owned ASS tags enter the overlay. Never a music credit or model-drawn text.
            text = (' '.join(parts[:-1]) + ' ' if len(parts)>1 else '') + '{\\c&H0063DDF6&}' + parts[-1]
            lines.append(f'Dialogue: 0,{timestamp(start+.08)},{timestamp(min(end,start+3.5))},Default,,0,0,0,,{{\\fad(80,100)}}{text}')
    return ass_header(emphasis=True) + '\n'.join(lines) + '\n'


def assemble(temp, source, plan, clips, spec_names, destination):
    concat = temp / 'clips.txt'
    concat.write_text(''.join(f"file '{p}'\n" for p in clips))
    silent = temp / 'silent.mp4'
    run(['ffmpeg', '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', str(concat), '-c', 'copy', str(silent)])
    words = json.loads((source / 'words.json').read_text(encoding='utf-8'))
    ratio = plan['narration_seconds'] / 120
    captions = temp / 'subtitles.ass'
    mode = plan.get('overlay_mode', 'subtitles')
    if mode == 'emphasis':
        if not plan.get('timeline'):
            raise ValueError('Emphasis titles require a measured speech timeline')
        captions.write_text(emphasis_titles(plan.get('overlay_timeline') or plan['timeline']), encoding='utf-8')
    elif mode == 'subtitles':
        captions.write_text(subtitles(words, ratio), encoding='utf-8')
    elif mode != 'none':
        raise ValueError('Unknown on-screen text mode')
    font_dir = temp / 'fonts'
    font_dir.mkdir(exist_ok=True)
    # Supplied in the private input dataset; this avoids unpinned third-party font downloads.
    font = source / 'Hindi.ttf'
    if not font.exists():
        raise ValueError('Hindi subtitle font is missing')
    shutil.copyfile(font, font_dir / 'Hindi.ttf')
    command = ['ffmpeg', '-v', 'error', '-y', '-i', str(silent), '-i', str(source / 'narration.wav')]
    video_filter = '[0:v]null[v]' if mode == 'none' else '[0:v]ass=subtitles.ass:fontsdir=fonts[v]'
    filters = video_filter + f';[1:a]atempo={ratio:.8f},apad,atrim=0:120,volume=1.0[voice]'
    if plan.get('music_url'):
        if not allowed_music(plan['music_url']):
            raise ValueError('Soundtrack URL is not approved')
        music = temp / 'music.mp3'
        with requests.get(plan['music_url'], stream=True, allow_redirects=False, timeout=(10, 60)) as response:
            if response.status_code != 200:
                raise ValueError('Approved soundtrack download failed')
            size = 0
            with music.open('wb') as out:
                for chunk in response.iter_content(65536):
                    size += len(chunk)
                    if size > 32 * 1024 * 1024:
                        raise ValueError('Soundtrack exceeds the size limit')
                    out.write(chunk)
        command += ['-stream_loop', '-1', '-i', str(music)]
        filters += (';[2:a]atrim=0:120,asetpts=PTS-STARTPTS,volume=0.10,afade=t=in:d=2,'
                    'afade=t=out:st=116:d=4[bg];[voice]asplit=2[vocal][control];'
                    '[bg][control]sidechaincompress=threshold=0.03:ratio=8:attack=30:release=400[ducked];'
                    '[vocal][ducked]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11[a]')
    else:
        filters += ';[voice]loudnorm=I=-16:TP=-1.5:LRA=11[a]'
    command += ['-filter_complex', filters, '-map', '[v]', '-map', '[a]', '-t', '120', '-r', '24',
                '-c:v', 'libx264', '-preset', 'fast', '-b:v', '2000k', '-maxrate', '2400k', '-bufsize', '4800k',
                '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-ar', '48000', '-b:a', '128k', '-movflags', '+faststart', str(destination)]
    run(command, timeout=600, cwd=temp)
    probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_format', '-show_streams',
                                                '-of', 'json', str(destination)], timeout=30))
    video = next(s for s in probe['streams'] if s['codec_type'] == 'video')
    audio = next(s for s in probe['streams'] if s['codec_type'] == 'audio')
    manifest = dict(version=1, file='reel.mp4', bytes=destination.stat().st_size,
        sha256=hashlib.sha256(destination.read_bytes()).hexdigest(), width=video['width'], height=video['height'],
        duration=float(probe['format']['duration']), video_codec=video['codec_name'], audio_codec=audio['codec_name'],
        models=spec_names, generated_shots=len(clips),
        visual_method='native image-conditioned AI shots' if plan.get('visual_direction') == 'reference_v2' else 'short AI shots looped and retimed',
        keyframe_conditioned=plan.get('visual_direction') == 'reference_v2',
        looped=plan.get('visual_direction') != 'reference_v2',
        content_profile=plan.get('content_profile', 'documentary'), voice=plan.get('voice'),
        overlay_mode=mode, scene_durations=scene_durations(plan) if 'scenes' in plan else [10.0]*len(clips))
    if (manifest['bytes'] > 48 * 1024 * 1024 or not 119.5 <= manifest['duration'] <= 120.5
            or video['width'] != 1080 or video['height'] != 1920 or video['codec_name'] != 'h264'
            or audio['codec_name'] != 'aac'):
        raise ValueError('Rendered Reel failed its output contract')
    (destination.parent / 'manifest.json').write_text(json.dumps(manifest))


def generate_scene(comfy, spec, prompt, index, temp, process, duration=10, start_image=None, crop=None, native_motion=False):
    native = bool(start_image) or native_motion
    frames = native_frames(duration, spec['fps']) if native else 49
    graph = workflow(spec, prompt, 7602026 + index * 997, f'scene{index:02}', frames, start_image, crop)
    response = requests.post(BASE + '/prompt', json={'prompt': graph}, timeout=60)
    response.raise_for_status()
    job_id = response.json()['prompt_id']
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        response = requests.get(BASE + '/history/' + job_id, timeout=30)
        response.raise_for_status()
        status = response.json().get(job_id)
        if status:
            if status.get('status', {}).get('status_str') == 'error':
                raise RuntimeError('Native ComfyUI scene failed')
            images = status.get('outputs', {}).get('10', {}).get('images', [])
            if len(images) != frames:
                raise ValueError('Scene did not contain all requested native frames')
            listing = temp / f'frames{index}.txt'
            paths = []
            for image in images:
                path = (comfy / 'output' / image['subfolder'] / image['filename']).resolve()
                if not path.is_relative_to((comfy / 'output').resolve()):
                    raise ValueError('Frame path escaped ComfyUI output')
                paths.append(path)
            listing.write_text(''.join(f"file '{p}'\nduration {1/spec['fps']}\n" for p in paths) + f"file '{paths[-1]}'\n")
            raw = temp / f'raw{index}.mp4'
            run(['ffmpeg', '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', str(listing),
                 '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-r', str(spec['fps']), str(raw)])
            clip = temp / f'clip{index:02}.mp4'
            source_args = ['-i', str(raw)] if native else ['-stream_loop', '-1', '-i', str(raw)]
            pace = '' if native else 'setpts=1.5*PTS,'
            run(['ffmpeg', '-v', 'error', '-y'] + source_args + ['-t', f'{duration:.8f}',
                 '-vf', pace+'scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1',
                 '-r', '24', '-an', '-c:v', 'libx264', '-preset', 'fast', '-crf', '23', '-pix_fmt', 'yuv420p', str(clip)])
            for path in paths:
                path.unlink()
            raw.unlink()
            return clip
        if process.poll() is not None:
            raise RuntimeError('ComfyUI stopped during generation')
        time.sleep(5)
    raise TimeoutError('Scene exceeded its 30-minute GPU budget')


def find_inputs(directory):
    # Kaggle supports both legacy /input/<slug> and /input/datasets/<owner>/<slug> mounts.
    sources = list(Path(directory).rglob('render.json'))
    if len(sources) != 1:
        raise ValueError('Expected exactly one private input dataset')
    return sources[0].parent


def main():
    if not Path('/kaggle/input').is_dir() or not Path('/kaggle/working').is_dir():
        raise RuntimeError('This worker runs only inside Kaggle, never on the VM')
    source = find_inputs('/kaggle/input')
    plan = json.loads((source / 'render.json').read_text(encoding='utf-8'))
    native = plan.get('visual_direction') == 'reference_v2'
    count = len(plan.get('scenes', []))
    if (plan.get('version') != 1 or plan.get('duration') != 120 or not isinstance(plan.get('scenes'), list)
            or not (24 <= count <= 48 if native else count == 12)):
        raise ValueError('Invalid render plan')
    seeds = plan.get('seed_images', [])
    if native and (not isinstance(seeds, list) or len(seeds) != count
            or any(not isinstance(s, str) or not re.fullmatch(r'keyframe-[0-9]{2}\.png', s) for s in seeds)
            or len(set(seeds)) < 12):
        raise ValueError('Reference-led shots require at least twelve distinct designed keyframes')
    durations = scene_durations(plan)
    def deadline(signum, frame):
        raise TimeoutError('Total free GPU budget exhausted')
    signal.signal(signal.SIGALRM, deadline)
    signal.alarm(min(14400, int(plan['budget_seconds'])))
    temp = Path('/kaggle/temp/cm-reel')
    temp.mkdir(parents=True, exist_ok=True)
    comfy = temp / 'ComfyUI'
    process = None
    try:
        progress('installing', total=count)
        run(['git', 'clone', '--depth', '1', '--branch', 'v0.47.0', 'https://github.com/Comfy-Org/ComfyUI.git', str(comfy)])
        revision = subprocess.check_output(['git', '-C', str(comfy), 'rev-parse', 'HEAD'], text=True).strip()
        if revision != COMFY_COMMIT:
            raise ValueError('ComfyUI release no longer matches the tested revision')
        import importlib.metadata as md
        constraints = temp / 'constraints.txt'
        constraints.write_text('\n'.join(f'{n}=={md.version(n)}' for n in ['torch', 'torchvision', 'numpy']))
        run([sys.executable, '-m', 'pip', 'install', '--no-cache-dir', '-r', str(comfy / 'requirements.txt'),
             '-c', str(constraints)], timeout=900)
        spec = SPECS[0]
        progress('downloading_models', total=count)
        download_models(comfy, spec)
        if native:
            for seed in sorted(set(seeds)):
                if not (source/seed).is_file() or (source/seed).is_symlink():
                    raise ValueError('Designed keyframe is missing')
                shutil.copyfile(source/seed, comfy/'input'/seed)
        with (temp / 'comfy.log').open('w') as log:
            process = subprocess.Popen([sys.executable, str(comfy / 'main.py'), '--listen', '127.0.0.1',
                '--port', '8188', '--cuda-device', '0', '--force-fp16', '--fp16-text-enc', '--fp32-vae',
                '--disable-all-custom-nodes', '--disable-partner-nodes', '--disable-auto-launch',
                '--disable-dynamic-vram', '--disable-pinned-memory', '--use-pytorch-cross-attention', '--cache-none'],
                cwd=comfy, stdout=log, stderr=subprocess.STDOUT)
            deadline_at = time.monotonic() + 180
            while True:
                try:
                    response = requests.get(BASE + '/object_info', timeout=10)
                    response.raise_for_status()
                    break
                except requests.RequestException:
                    if process.poll() is not None or time.monotonic() > deadline_at:
                        raise RuntimeError('ComfyUI failed to start')
                    time.sleep(3)
            clips, used = [], []
            for index, prompt in enumerate(plan['scenes']):
                progress('rendering', index, count)
                print(f'Rendering scene {index+1}/{count} using {spec["name"]}', flush=True)
                try:
                    clip = generate_scene(comfy, spec, prompt, index, temp, process, durations[index], seeds[index] if native else None)
                except RuntimeError:
                    # Only one fallback, not an endless loop or a paid provider switch.
                    if native or spec != SPECS[0] or process.poll() is not None:
                        raise
                    requests.post(BASE + '/free', json={'unload_models': True, 'free_memory': True}, timeout=30)
                    spec = SPECS[1]
                    download_models(comfy, spec)
                    clip = generate_scene(comfy, spec, prompt, index, temp, process, durations[index])
                clips.append(clip)
                used.append(spec['name'])
                progress('rendering', index+1, count)
            process.terminate()
            process.wait(timeout=30)
            process = None
            progress('assembling', count, count)
            assemble(temp, source, plan, clips, used, Path('/kaggle/working/reel.mp4'))
        progress('complete', count, count)
        print('Reel complete. Kaggle batch exits now; GPU allocation ends with the job.', flush=True)
    except Exception as exc:
        Path('/kaggle/working/render-error.txt').write_text(str(exc)[-8000:])
        log = temp / 'comfy.log'
        if log.exists():
            Path('/kaggle/working/comfy-error.log').write_text(log.read_text(errors='replace')[-24000:])
        raise
    finally:
        if process is not None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        # Only our fixed temporary directory, never user inputs or unrelated notebooks.
        if temp.resolve() == Path('/kaggle/temp/cm-reel'):
            shutil.rmtree(temp, ignore_errors=True)


if __name__ == '__main__':
    main()
