"""Credential-free Kaggle asset generation, jointed animation and media validation."""
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import requests

from . import assets, comfy, director, rig
from .style import STYLE_SHA256


def write(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def node_runtime(temp):
    node, npm = shutil.which('node'), shutil.which('npm')
    if not node or not npm:
        # Official bounded Node binary, checked against its release checksum manifest.
        import tarfile
        name = 'node-v24.12.0-linux-x64'
        base = 'https://nodejs.org/dist/v24.12.0/'
        response = requests.get(base+'SHASUMS256.txt', timeout=30)
        response.raise_for_status()
        expected = next(line.split()[0] for line in response.text.splitlines() if line.endswith(name+'.tar.xz'))
        archive = temp/(name+'.tar.xz')
        with requests.get(base+archive.name, stream=True, timeout=(15,90)) as response:
            response.raise_for_status()
            with archive.open('wb') as out:
                for chunk in response.iter_content(1024*1024):
                    out.write(chunk)
                    if out.tell()>60*1024*1024:
                        raise ValueError('Node runtime exceeds the download bound')
        if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
            raise ValueError('Node runtime checksum mismatch')
        with tarfile.open(archive) as tar:
            tar.extractall(temp, filter='data')
        node, npm = str(temp/name/'bin/node'), str(temp/name/'bin/npm')
        os.environ['PATH'] = str(temp/name/'bin')+os.pathsep+os.environ['PATH']
    dependencies = temp/'node'
    dependencies.mkdir(exist_ok=True)
    comfy.run([npm,'install','--prefix',str(dependencies),'--ignore-scripts','--no-audit','--no-fund',
               '@napi-rs/canvas@0.1.80'], timeout=180)
    os.environ['NODE_PATH'] = str(dependencies/'node_modules')
    return node


def generate_assets(stage, directory, runtime, budget_deadline, progress, style_reference=None):
    """Successful hash-bound assets survive restarts. Each failed part has two repairs."""
    from PIL import Image
    task_list = assets.tasks(stage,style_reference)
    records = {}
    record_file = directory/'asset-manifest.json'
    if record_file.exists():
        records = json.loads(record_file.read_text())
    for i, task in enumerate(task_list):
        target = directory/(task['id']+'.png')
        reference = task['reference']
        ref_hash = hashlib.sha256((directory/(reference+'.png')).read_bytes()).hexdigest() if reference else None
        checksum = director.fingerprint(dict(task=task, reference_sha256=ref_hash, model='klein-4b-fp8',
                                            engine='cutout-v1',style_sha256=STYLE_SHA256))
        saved = records.get(task['id'], {})
        if (target.exists() and saved.get('input_sha256')==checksum
                and saved.get('sha256')==hashlib.sha256(target.read_bytes()).hexdigest()):
            continue
        if reference:
            shutil.copyfile(directory/(reference+'.png'),runtime.directory/'input'/(reference+'.png'))
        error = None
        for attempt in range(3):
            if time.monotonic()+90 > budget_deadline:
                raise TimeoutError('Insufficient free GPU budget for another bounded asset attempt')
            progress('generating_assets', completed=i, total=len(task_list), asset=task['id'], attempt=attempt+1)
            seed = int(hashlib.sha256((checksum+str(attempt)).encode()).hexdigest()[:12],16)
            prompt = task['prompt'] + (' Fully isolated, leave a wide empty magenta margin. Exactly one requested object.' if attempt else '')
            started = time.monotonic()
            runtime.generate(assets.graph(prompt,seed,task['width'],task['height'],task['id'],
                             reference+'.png' if reference else None),target,timeout=min(600,int(budget_deadline-time.monotonic())))
            try:
                with Image.open(target) as image:
                    if image.size != (task['width'],task['height']):
                        raise ValueError('Generated asset resolution changed')
                    if task['kind']=='part':
                        qc=rig.validate_part(image,task['part'])[1]
                    else:
                        qc = rig.keyed(image)[1] if task['kind'] in ('anchor','prop') else {'size':list(image.size)}
                error = None
                records[task['id']] = dict(input_sha256=checksum,sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
                    reference=reference,reference_sha256=ref_hash,attempts=attempt+1,seconds=round(time.monotonic()-started,2),qc=qc)
                write(record_file,records)
                break
            except ValueError as exc:
                error = exc
        if error:
            raise ValueError('Generated part failed structural QC after two repairs: '+task['id']) from None
    for character in stage['characters']:
        rig.assemble(character['id'],directory)
    for task in task_list:
        if task['kind']=='prop' or task.get('part') in ('tail','grip'):
            with Image.open(directory/(task['id']+'.png')) as image:
                cut,_=rig.keyed(image)
                cut.save(directory/(task['id']+'-cut.png'))
    rig.review_grid(directory,stage['characters'])
    return records


def frame_grid(node, board, directory):
    from PIL import Image, ImageDraw
    grid = Image.new('RGB',(960,4*440),'#171527')
    draw = ImageDraw.Draw(grid)
    renderer = Path(__file__).with_name('renderer.cjs')
    for i,b in enumerate(board['beats']):
        sample = directory/f'frame-{i:02}.png'
        comfy.run([node,str(renderer),str(directory/'composition.json'),'--preview',
                   str((b['start']+b['end'])/2),str(sample)],timeout=30)
        with Image.open(sample) as image:
            image.thumbnail((310,415));grid.paste(image,((i%3)*320,(i//3)*440))
        draw.text(((i%3)*320+5,(i//3)*440+417),f'Beat {i+1}',fill='white')
        sample.unlink()
    grid.save(directory/'frame-review.jpg',quality=90)


def mix(source, temp, silent, render, destination):
    from autoposter.reels import kaggle_worker as legacy
    ratio = render['narration_seconds']/120
    command = ['ffmpeg','-v','error','-y','-i',str(silent),'-i',str(source/'narration.wav')]
    filters = f'[1:a]atempo={ratio:.10f},apad,atrim=0:120,volume=1[voice]'
    if render.get('music_url'):
        if not legacy.allowed_music(render['music_url']):
            raise ValueError('Unapproved music source')
        music = temp/'music.mp3'
        with requests.get(render['music_url'],stream=True,allow_redirects=False,timeout=(10,60)) as response:
            if response.status_code!=200:
                raise ValueError('Approved soundtrack is unavailable')
            with music.open('wb') as out:
                for chunk in response.iter_content(65536):
                    out.write(chunk)
                    if out.tell()>32*1024*1024:
                        raise ValueError('Approved soundtrack is too large')
        command += ['-stream_loop','-1','-i',str(music)]
        filters += (';[2:a]atrim=0:120,asetpts=PTS-STARTPTS,volume=.09,afade=t=in:d=2,afade=t=out:st=116:d=4[bg];'
            '[voice]asplit=2[vocal][control];[bg][control]sidechaincompress=threshold=.03:ratio=8:attack=30:release=400[ducked];'
            '[vocal][ducked]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11[a]')
    else:
        filters += ';[voice]loudnorm=I=-16:TP=-1.5:LRA=11[a]'
    command += ['-filter_complex',filters,'-map','0:v:0','-map','[a]','-t','120','-c:v','copy',
                '-c:a','aac','-ar','48000','-b:a','128k','-movflags','+faststart',str(destination)]
    comfy.run(command,timeout=300)


def main(input_directory=None, output_directory='/kaggle/working'):
    if not Path('/kaggle/input').is_dir() or not Path('/kaggle/working').is_dir():
        raise RuntimeError('Heavy animation engine runs only inside Kaggle')
    from autoposter.reels.kaggle_worker import find_inputs
    source = Path(input_directory) if input_directory else find_inputs('/kaggle/input')
    output = Path(output_directory)
    render = json.loads((source/'render.json').read_text(encoding='utf-8'))
    saved = json.loads((source/'engine-stage.json').read_text(encoding='utf-8'))
    if (render.get('visual_direction')!='cutout_v1' or saved['script_sha256']!=render['script_sha256']
            or saved.get('style_sha256')!=STYLE_SHA256):
        raise ValueError('Engine inputs do not match the approved narration')
    stage = director.validate(saved['stage'],saved['plan'],render['timeline'])
    source_screen=saved.get('stage_source_review',{})
    if source_screen.get('verdict')!='pass' or source_screen.get('issues'):
        raise ValueError('Animation stage has not passed its source-alignment screen')
    if saved.get('stage_sha256')!=director.fingerprint(stage):
        raise ValueError('Engine stage changed after approval')
    budget = render['budget_seconds']
    if type(budget) is not int or not 600<=budget<=14400:
        raise ValueError('Invalid bounded Kaggle budget')
    signal.signal(signal.SIGALRM,lambda *args:(_ for _ in ()).throw(TimeoutError('Kaggle engine time limit')))
    signal.alarm(budget)
    deadline = time.monotonic()+budget
    temp = Path('/kaggle/temp/cm-cutout-engine');temp.mkdir(exist_ok=True)
    art = output/'engine-assets';art.mkdir(exist_ok=True)
    def progress(stage,**kwargs):
        write(output/'engine-progress.json',dict(stage=stage,updated_at=time.time(),**kwargs))
        print(stage,flush=True)
    try:
        progress('installing_pinned_asset_model')
        style_reference=None
        if render.get('style_reference_sha256'):
            reference=source/'Style.png'
            if hashlib.sha256(reference.read_bytes()).hexdigest()!=render['style_reference_sha256']:
                raise ValueError('Shared visual reference changed after preparation')
            shutil.copyfile(reference,art/'style-reference.png')
            style_reference='style-reference'
            from PIL import Image
            with Image.open(reference) as image:
                image.convert('RGB').save(output/'style-review.jpg',quality=90)
        directory = comfy.install(temp/'ComfyUI')
        with comfy.Runtime(directory,temp/'comfy.log') as runtime:
            records = generate_assets(stage,art,runtime,deadline,progress,style_reference)
            if render.get('qualify_templates'):
                from . import qualification
                if not style_reference:
                    raise ValueError('Template qualification requires the shared visual reference')
                qa=art/'qualification';qa.mkdir(exist_ok=True)
                shutil.copyfile(art/'style-reference.png',qa/'style-reference.png')
                qa_stage,_=qualification.fixture()
                qa_records=generate_assets(qa_stage,qa,runtime,deadline,progress,style_reference)
                shutil.copyfile(qa/'asset-review.jpg',output/'rig-asset-review.jpg')
        progress('building_jointed_animation')
        node = node_runtime(temp)
        shutil.copyfile(source/'Title.ttf',art/'Title.ttf')
        board = director.composition(stage,render['timeline'])
        write(art/'composition.json',board)
        frame_grid(node,board,art)
        if render.get('qualify_templates'):
            progress('qualifying_deity_and_vanara_templates')
            qualification_result=qualification.render(qa,output,temp,node,source/'Title.ttf')
            qualification_result['generated_assets']=len(qa_records)
            write(output/'rig-validation.json',qualification_result)
        for name in ('asset-review.jpg','frame-review.jpg','asset-manifest.json'):
            shutil.copyfile(art/name,output/name)
        silent = temp/'silent.mp4'
        comfy.run([node,str(Path(__file__).with_name('renderer.cjs')),str(art/'composition.json'),str(silent)],timeout=900)
        progress('mixing_charon_and_music')
        destination = output/'reel.mp4'
        mix(source,temp,silent,render,destination)
        probe = json.loads(subprocess.check_output(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(destination)],timeout=30))
        video = next(s for s in probe['streams'] if s['codec_type']=='video')
        audio = next(s for s in probe['streams'] if s['codec_type']=='audio')
        if (video['width']!=1080 or video['height']!=1920 or video['codec_name']!='h264'
                or audio['codec_name']!='aac' or audio['sample_rate']!='48000'
                or not 119.9<=float(probe['format']['duration'])<=120.1 or destination.stat().st_size>48*1024*1024):
            raise ValueError('Engine output failed the Reel media contract')
        manifest = dict(version=1,file='reel.mp4',bytes=destination.stat().st_size,sha256=hashlib.sha256(destination.read_bytes()).hexdigest(),
            width=1080,height=1920,duration=float(probe['format']['duration']),video_codec='h264',audio_codec='aac',
            engine='cutout-v1',generated_shots=36,looped=False,jointed_animation=True,automatic_assets=True,
            asset_count=len(records),stage_sha256=saved['stage_sha256'],script_sha256=render['script_sha256'],
            voice='Charon',voice_sha256=hashlib.sha256((source/'narration.wav').read_bytes()).hexdigest(),
            asset_manifest_sha256=director.fingerprint(records),visual_review_required=True)
        manifest['style_sha256']=STYLE_SHA256
        manifest['style_reference_sha256']=render.get('style_reference_sha256')
        write(output/'manifest.json',manifest)
        progress('complete',generated_assets=len(records),cuts=36)
    except Exception as exc:
        progress('failed',error_type=type(exc).__name__)
        # Provider exception messages can include signed URLs; retain only a type.
        diagnostic=dict(error_type=type(exc).__name__,needs_review=True)
        if isinstance(exc,ValueError) and 'http' not in str(exc).lower():
            diagnostic['reason']=str(exc)[:700]
        write(output/'engine-error.json',diagnostic)
        raise RuntimeError('Cutout engine stopped; inspect the stage and asset checkpoints') from None
    finally:
        signal.alarm(0)
        log=temp/'comfy.log'
        if log.exists():
            import re
            safe=re.sub(r'https?://\S+','[URL]',log.read_text(errors='replace')[-16000:])
            (output/'engine-runtime.log').write_text(safe)
        if temp.resolve()==Path('/kaggle/temp/cm-cutout-engine'):
            shutil.rmtree(temp,ignore_errors=True)
