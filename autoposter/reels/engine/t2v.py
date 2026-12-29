"""Bounded, unpublished Wan 1.3B text-to-video candidate qualification on Kaggle."""
import hashlib
import json
import re
import shutil
import signal
import time
from pathlib import Path
import requests
from autoposter.reels import kaggle_worker as wan
from autoposter.reels.kaggle_worker import workflow as wan_workflow
from . import comfy, video_director
from .assets import STYLE
from .worker import write

SPEC = dict(wan.SPECS[1])
MODEL = 'wan21-t2v-1.3b-fp16-30step'


def graph(spec, prompt, seed, prefix, frames=65, start_image=None, crop=None):
    if spec != SPEC or start_image is not None or crop is not None:
        raise ValueError('This candidate uses only text-to-video conditioning')
    if not re.fullmatch(r'scene[0-9]{2}', prefix):
        raise ValueError('Invalid generated shot prefix')
    value = wan_workflow(spec, prompt, seed, prefix, frames)
    value['8']['inputs'].update(steps=30, cfg=6.0)
    return value


def shot_prompt(plan, shot):
    cast = {c['id']: c['description'] for c in plan['characters']}
    ids = shot['character_ids']
    if not isinstance(ids, list) or any(cid not in cast for cid in ids):
        raise ValueError('Text-to-video shot has an unknown character')
    identities = ' '.join(cid+': '+cast[cid]+'.' for cid in ids)
    result = (STYLE+' Canonical cast, preserve these exact faces, age, skin, costume and attributes: '
              +identities+' Scene: '+shot['frame']+' Action: '+shot['motion']
              +' One coherent moving scene. Elegant adult proportions, correct attached limbs, stable faces. '
              'No captions, logos, credits or watermarks. No photorealism or 3D rendering.')
    if len(result)>8000:
        raise ValueError('Text-to-video direction exceeds the reviewed prompt budget')
    return result


def install(directory):
    records = json.loads(Path(__file__).with_name('t2v-models.json').read_text())
    for item in records:
        target = directory/'models'/item['directory']/item['name']
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix('.partial'); digest = hashlib.sha256(); size = 0
        url = f"https://huggingface.co/{item['repo']}/resolve/{item['revision']}/{item['path']}"
        with requests.get(url, stream=True, timeout=(30, 180)) as response:
            response.raise_for_status()
            with partial.open('wb') as output:
                for chunk in response.iter_content(8*1024*1024):
                    size += len(chunk)
                    if size>item['bytes']:
                        raise ValueError('Model exceeds its pinned size')
                    output.write(chunk); digest.update(chunk)
        if size!=item['bytes'] or digest.hexdigest()!=item['sha256']:
            raise ValueError('Pinned T2V model checksum mismatch')
        partial.replace(target)
    return records


def main():
    if not Path('/kaggle/input').is_dir() or not Path('/kaggle/working').is_dir():
        raise RuntimeError('Text-to-video qualification runs only on Kaggle')
    source = wan.find_inputs('/kaggle/input'); output = Path('/kaggle/working')
    render = json.loads((source/'render.json').read_text())
    saved = json.loads((source/'engine-stage.json').read_text())
    timeline = [dict(start=render['timeline'][i*3]['start'], end=render['timeline'][i*3+2]['end']) for i in range(12)]
    board = video_director.validate(saved['board'], saved['plan'], timeline)
    if (render['stage_sha256']!=video_director.fingerprint(board)
            or render['script_sha256']!=saved['script_sha256']):
        raise ValueError('Qualification inputs differ from the approved story')
    signal.signal(signal.SIGALRM, lambda *a: (_ for _ in ()).throw(TimeoutError('Qualification GPU budget exhausted')))
    signal.alarm(3600)
    temp = Path('/kaggle/temp/cm-t2v-test'); temp.mkdir(exist_ok=True)
    def progress(stage, **kw):
        write(output/'engine-progress.json', dict(stage=stage, updated_at=time.time(), model=MODEL, **kw))
    try:
        progress('installing_text_to_video_runtime')
        directory = comfy.install(temp/'ComfyUI', image_models=False)
        records = install(directory)
        clips=[]; measurements=[]
        from PIL import Image, ImageChops, ImageStat
        sheet = Image.new('RGB', (1080, 1920), '#272341')
        wan.workflow = graph
        with comfy.Runtime(directory, temp/'runtime.log', video='wan_t2v') as runtime:
            for index, shot in enumerate(board['shots'][:3]):
                progress('generating_native_text_to_video', shot=index+1, total=3)
                duration = render['timeline'][index]['end']-render['timeline'][index]['start']
                started=time.monotonic()
                clip = wan.generate_scene(directory, SPEC, shot_prompt(saved['plan'], shot), index,
                    temp, runtime.process, duration, native_motion=True)
                clips.append(clip); samples=[]
                for phase, second in enumerate((.1, duration/2, duration-.1)):
                    sample=temp/f'sample-{index}-{phase}.jpg'
                    comfy.run(['ffmpeg','-v','error','-y','-ss',str(second),'-i',str(clip),'-frames:v','1',str(sample)],timeout=30)
                    with Image.open(sample) as image:
                        image=image.convert('RGB'); image.thumbnail((180,320)); samples.append(image.copy())
                        sheet.paste(image,(phase*360,index*640))
                difference=sum(ImageStat.Stat(ImageChops.difference(samples[0],samples[-1])).mean)/3
                measurements.append(dict(shot=index, duration=duration, native_frames=wan.native_frames(duration,16),
                    render_seconds=round(time.monotonic()-started,2), motion_difference=round(difference,4),
                    black_frame=any(max(ImageStat.Stat(im).mean)<4 for im in samples)))
        progress('assembling_unpublished_t2v_preview')
        duration=render['timeline'][2]['end']
        listing=temp/'clips.txt'; listing.write_text(''.join(f"file '{p}'\n" for p in clips))
        target=output/'t2v-preview.mp4'; ratio=render['narration_seconds']/120
        comfy.run(['ffmpeg','-v','error','-y','-f','concat','-safe','0','-i',str(listing),
            '-i',str(source/'narration.wav'),'-t',str(duration),'-map','0:v:0','-map','1:a:0',
            '-c:v','copy','-af',f'atempo={ratio:.8f},apad,atrim=0:{duration}',
            '-c:a','aac','-ar','48000','-b:a','128k','-movflags','+faststart',str(target)],timeout=180)
        sheet.save(output/'t2v-review.jpg',quality=90)
        write(output/'benchmark-manifest.json', dict(version=1, file=target.name, review_preview=True,
            publishable=False, model=MODEL, mode='text_to_video', keyframe_conditioned=False,
            native_ai_video=True, looped=False, retimed=False, generated_shots=3, duration=duration,
            width=1080,height=1920,sha256=hashlib.sha256(target.read_bytes()).hexdigest(),bytes=target.stat().st_size,
            model_pins_sha256=video_director.fingerprint(records), script_sha256=render['script_sha256'],
            style_reference_sha256=render['style_reference_sha256'],
            voice_sha256=hashlib.sha256((source/'narration.wav').read_bytes()).hexdigest(),
            motion_qc=all(m['motion_difference']>=.75 and not m['black_frame'] for m in measurements),
            measurements=measurements, actual_visual_review_required=True))
        progress('complete',shots=3)
    except Exception as exc:
        write(output/'engine-error.json',dict(error_type=type(exc).__name__,needs_review=True))
        progress('failed')
        raise RuntimeError('Wan text-to-video qualification stopped; no paid fallback') from None
    finally:
        signal.alarm(0)
        path=temp/'runtime.log'
        if path.exists():
            (output/'engine-runtime.log').write_text(re.sub(r'https?://\S+','[URL]',path.read_text(errors='replace')[-18000:]))
        if temp.resolve()==Path('/kaggle/temp/cm-t2v-test'):shutil.rmtree(temp,ignore_errors=True)
