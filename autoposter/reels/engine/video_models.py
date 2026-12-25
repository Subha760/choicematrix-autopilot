"""Pinned Wan 2.2 A14B GGUF + four-step I2V acceleration; no paid nodes."""
import hashlib
import json
import subprocess
import sys
import re
from pathlib import Path
import requests
from . import comfy

GGUF_COMMIT='6ea2651e7df66d7585f6ffee804b20e92fb38b8a'
HIGH='Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf'
LOW='Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf'
LORA='wan2.2_i2v_A14b_{}_noise_lora_rank64_lightx2v_4step_1022.safetensors'
SPEC=dict(name='wan22_i2v_a14b_q4_lightx2v',fps=16)


def install(directory):
    custom=directory/'custom_nodes/ComfyUI-GGUF'
    comfy.run(['git','clone','https://github.com/city96/ComfyUI-GGUF.git',str(custom)])
    comfy.run(['git','-C',str(custom),'checkout',GGUF_COMMIT])
    if subprocess.check_output(['git','-C',str(custom),'rev-parse','HEAD'],text=True).strip()!=GGUF_COMMIT:
        raise ValueError('GGUF node revision mismatch')
    comfy.run([sys.executable,'-m','pip','install','gguf==0.17.1'],timeout=180)
    for item in json.loads(Path(__file__).with_name('video-models.json').read_text()):
        target=directory/'models'/item['directory']/item['name'];target.parent.mkdir(parents=True,exist_ok=True)
        partial=target.with_suffix('.partial');digest=hashlib.sha256()
        with requests.get(f"https://huggingface.co/{item['repo']}/resolve/{item['revision']}/{item['path']}",stream=True,timeout=(30,180)) as response:
            response.raise_for_status()
            with partial.open('wb') as out:
                for chunk in response.iter_content(8*1024*1024):out.write(chunk);digest.update(chunk)
        if partial.stat().st_size!=item['bytes'] or digest.hexdigest()!=item['sha256']:
            raise ValueError('Pinned video model checksum mismatch')
        partial.replace(target)


def graph(spec,prompt,seed,prefix,frames=65,start_image=None,crop=None):
    if not isinstance(start_image,str) or not re.fullmatch(r'keyframe-[0-9]{2}\.png',start_image) or crop is not None:
        raise ValueError('Native video requires its automatically generated full keyframe')
    from .assets import safe_id
    safe_id(prefix)
    if not 49<=frames<=145 or (frames-1)%4:raise ValueError('Invalid native frame count')
    g={
      '1':dict(class_type='UnetLoaderGGUFAdvanced',inputs=dict(unet_name=HIGH,dequant_dtype='float16',patch_dtype='float16',patch_on_device=True)),
      '2':dict(class_type='UnetLoaderGGUFAdvanced',inputs=dict(unet_name=LOW,dequant_dtype='float16',patch_dtype='float16',patch_on_device=True)),
      '3':dict(class_type='CLIPLoader',inputs=dict(clip_name='umt5_xxl_fp8_e4m3fn_scaled.safetensors',type='wan',device='default')),
      '4':dict(class_type='CLIPTextEncode',inputs=dict(clip=['3',0],text=prompt)),
      '5':dict(class_type='CLIPTextEncode',inputs=dict(clip=['3',0],text='identity drift, altered costume, wrong anatomy, deformed face, extra fingers, flicker, floating objects, photorealism, 3D, letters, logo, watermark, frozen image')),
      '6':dict(class_type='VAELoader',inputs=dict(vae_name='wan_2.1_vae.safetensors')),
      '7':dict(class_type='LoadImage',inputs=dict(image=start_image)),
      '8':dict(class_type='WanImageToVideo',inputs=dict(positive=['4',0],negative=['5',0],vae=['6',0],start_image=['7',0],width=480,height=832,length=frames,batch_size=1)),
      '11':dict(class_type='LoraLoaderModelOnly',inputs=dict(model=['1',0],lora_name=LORA.format('high'),strength_model=1.)),
      '12':dict(class_type='LoraLoaderModelOnly',inputs=dict(model=['2',0],lora_name=LORA.format('low'),strength_model=1.)),
      '13':dict(class_type='ModelSamplingSD3',inputs=dict(model=['11',0],shift=5.)),
      '14':dict(class_type='ModelSamplingSD3',inputs=dict(model=['12',0],shift=5.)),
      '15':dict(class_type='KSamplerAdvanced',inputs=dict(model=['13',0],add_noise='enable',noise_seed=seed,steps=4,cfg=1.,sampler_name='euler',scheduler='simple',positive=['8',0],negative=['8',1],latent_image=['8',2],start_at_step=0,end_at_step=2,return_with_leftover_noise='enable')),
      '16':dict(class_type='KSamplerAdvanced',inputs=dict(model=['14',0],add_noise='disable',noise_seed=seed,steps=4,cfg=1.,sampler_name='euler',scheduler='simple',positive=['8',0],negative=['8',1],latent_image=['15',0],start_at_step=2,end_at_step=4,return_with_leftover_noise='disable')),
      '9':dict(class_type='VAEDecodeTiled',inputs=dict(samples=['16',0],vae=['6',0],tile_size=256,overlap=64,temporal_size=8,temporal_overlap=4)),
      '10':dict(class_type='SaveImage',inputs=dict(images=['9',0],filename_prefix=prefix))}
    return g
