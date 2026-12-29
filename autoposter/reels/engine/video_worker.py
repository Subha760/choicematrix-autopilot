"""Kaggle-only, automatic reference design followed by real AI video generation."""
import hashlib,json,shutil,signal,time
from pathlib import Path
from . import assets,comfy,video_models,video_director
from .worker import write


def main():
    from autoposter.reels import kaggle_worker as legacy
    if not Path('/kaggle/input').is_dir() or not Path('/kaggle/working').is_dir():
        raise RuntimeError('Native video models run only on Kaggle')
    source=legacy.find_inputs('/kaggle/input');output=Path('/kaggle/working')
    render=json.loads((source/'render.json').read_text(encoding='utf-8'))
    saved=json.loads((source/'engine-stage.json').read_text(encoding='utf-8'))
    if render.get('visual_direction')!='ai_video_v1' or render['script_sha256']!=saved['script_sha256']:
        raise ValueError('Invalid native video inputs')
    board=video_director.validate(saved['board'],saved['plan'],[dict(start=render['timeline'][i*3]['start'],end=render['timeline'][i*3+2]['end']) for i in range(12)])
    if video_director.fingerprint(board)!=render['stage_sha256']:
        raise ValueError('Native storyboard changed')
    budget=render['budget_seconds']
    if type(budget) is not int or not 600<=budget<=14400:raise ValueError('Invalid free GPU time budget')
    signal.signal(signal.SIGALRM,lambda *args:(_ for _ in ()).throw(TimeoutError('Native video GPU budget exhausted')))
    signal.alarm(budget)
    temp=Path('/kaggle/temp/cm-ai-video');temp.mkdir(exist_ok=True)
    art=output/'native-references';art.mkdir(exist_ok=True)
    def progress(stage,**kwargs):write(output/'engine-progress.json',dict(stage=stage,updated_at=time.time(),**kwargs))
    try:
        style=source/'Style.png'
        if hashlib.sha256(style.read_bytes()).hexdigest()!=render['style_reference_sha256']:
            raise ValueError('Shared visual-style reference changed')
        directory=comfy.install(temp/'ComfyUI')
        shutil.copyfile(style,directory/'input/style-reference.png')
        from PIL import Image,ImageDraw
        records={}
        with comfy.Runtime(directory,temp/'image-runtime.log') as runtime:
            for index,character in enumerate(saved['plan']['characters']):
                cid=assets.safe_id(character['id']);target=art/(cid+'-anchor.png')
                progress('designing_consistent_video_characters',character=cid)
                prompt=assets.STYLE+'Draw only this newly described complete character, preserving correct identity, anatomy and iconography: '+character['description']+'. Use the reference only for drawn style, never copy its person, background, text or logo. Plain dark indigo background.'
                runtime.generate(assets.graph(prompt,7602026+index,768,1344,cid+'-anchor','style-reference.png'),target)
                records[cid]=hashlib.sha256(target.read_bytes()).hexdigest()
            # A labeled private reference sheet binds the identities in each generated scene.
            for index,shot in enumerate(board['shots']):
                progress('generating_video_start_frame',shot=index+1,total=36)
                refs=shot['character_ids'];sheet=Image.new('RGB',(768*max(1,len(refs)),1344),'#272341')
                draw=ImageDraw.Draw(sheet)
                for column,cid in enumerate(refs):
                    with Image.open(art/(cid+'-anchor.png')) as image:sheet.paste(image.convert('RGB'),(column*768,0))
                    draw.text((column*768+12,12),cid,fill='white')
                if not refs:
                    with Image.open(style) as image:
                        image.thumbnail((768,1344));sheet.paste(image,(0,0))
                sheet.save(directory/'input/shot-reference.png')
                prompt=(assets.STYLE+'Create the first frame of one moving illustrated story shot. '+shot['frame']+
                    ' Preserve the exact identities, faces, skin, costume, body forms and attributes of the supplied character sheet: '
                    +', '.join(refs)+'. The reference labels are identifiers only; never draw labels, text, logos or credits. '
                    'Do not make a collage or duplicate the reference layout. One coherent vertical scene.')
                target=art/f'keyframe-{index:02}.png'
                runtime.generate(assets.graph(prompt,8702026+index,768,1344,f'keyframe-{index:02}','shot-reference.png'),target)
        # Release image model weights before loading video experts; no simultaneous image/video VRAM demand.
        for item in json.loads(Path(__file__).with_name('models.json').read_text()):
            target=directory/'models'/item['directory']/item['name']
            if target.is_file():target.unlink()
        progress('loading_native_video_model')
        video_models.install(directory)
        grid=Image.new('RGB',(1200,500*len(records)),'#272341')
        for i,cid in enumerate(records):
            with Image.open(art/(cid+'-anchor.png')) as image:
                image.thumbnail((400,480));grid.paste(image,(0,i*500))
        grid.save(output/'asset-review.jpg',quality=88)
        with Image.open(style) as image:image.convert('RGB').save(output/'style-review.jpg',quality=88)
        clips=[];measurements=[];frames_grid=Image.new('RGB',(1080,1920*3),'#272341')
        legacy.workflow=video_models.graph
        with comfy.Runtime(directory,temp/'video-runtime.log',video=True) as runtime:
            for index,shot in enumerate(board['shots']):
                progress('generating_actual_video_motion',shot=index+1,total=36)
                name=f'keyframe-{index:02}.png';shutil.copyfile(art/name,directory/'input'/name)
                timing=render['timeline'][index];duration=timing['end']-timing['start'];started=time.monotonic()
                clip=legacy.generate_scene(directory,video_models.SPEC,assets.STYLE+shot['motion']+
                    ' Preserve this exact scene and cast. Natural restrained movement, no face/costume changes, no extra objects, no text.',
                    index,temp,runtime.process,duration,name)
                clips.append(clip);measurements.append(dict(shot=index,seconds=round(time.monotonic()-started,2),duration=duration,looped=False))
                samples=[]
                for phase,second in enumerate((.1,duration/2,duration-.1)):
                    sample=temp/f'sample-{index}-{phase}.jpg';position=index*3+phase
                    comfy.run(['ffmpeg','-v','error','-y','-ss',str(second),'-i',str(clip),'-frames:v','1',str(sample)],timeout=30)
                    with Image.open(sample) as image:
                        small=image.convert('RGB');small.thumbnail((160,280));samples.append(small.copy())
                        image.thumbnail((180,320));frames_grid.paste(image,((position%6)*180,(position//6)*320))
                from PIL import ImageChops,ImageStat
                change=sum(ImageStat.Stat(ImageChops.difference(samples[0],samples[-1])).mean)/3
                if change<.75:raise ValueError('AI shot is nearly frozen; publishing blocked')
                if any(max(ImageStat.Stat(im).mean)<4 for im in samples):raise ValueError('AI shot has a black/empty frame')
                measurements[-1]['motion_difference']=round(change,4)
                write(output/'shot-measurements.json',measurements)
        frames_grid.save(output/'frame-review.jpg',quality=90)
        progress('assembling_two_minute_reel')
        assembled=dict(render,visual_direction='reference_v2',overlay_timeline=json.loads((source/'timing_qc.json').read_text())['scenes'])
        legacy.assemble(temp,source,assembled,clips,[video_models.SPEC['name']]*len(clips),output/'reel.mp4')
        manifest=json.loads((output/'manifest.json').read_text())
        manifest.update(engine='ai-video-v1',automatic_assets=True,jointed_animation=False,native_ai_video=True,
            stage_sha256=render['stage_sha256'],script_sha256=render['script_sha256'],style_sha256=render['style_sha256'],
            style_reference_sha256=render['style_reference_sha256'],voice_sha256=hashlib.sha256((source/'narration.wav').read_bytes()).hexdigest(),
            asset_manifest_sha256=video_director.fingerprint(records),visual_review_required=True)
        manifest['motion_qc']=dict(passed=True,shots_checked=36,minimum_difference=min(m['motion_difference'] for m in measurements))
        write(output/'manifest.json',manifest);progress('complete',shots=36)
    except Exception as exc:
        write(output/'engine-error.json',dict(error_type=type(exc).__name__,needs_review=True));progress('failed')
        raise RuntimeError('Native AI video stopped; no puppet, image-loop or paid fallback') from None
    finally:
        signal.alarm(0)
        import re
        logs=[]
        for name in ('image-runtime.log','video-runtime.log'):
            path=temp/name
            if path.exists():logs.append(name+'\n'+re.sub(r'https?://\S+','[URL]',path.read_text(errors='replace')[-12000:]))
        (output/'engine-runtime.log').write_text('\n'.join(logs))
        if temp.resolve()==Path('/kaggle/temp/cm-ai-video'):shutil.rmtree(temp,ignore_errors=True)
