"""Native free-model Comfy graphs and generated rig-part specifications.

No pre-made story artwork, provider credentials, paid nodes or arbitrary URLs.
"""
import re
from .style import PROFILE

STYLE = PROFILE['prompt']+' '
KEY = 'Pure perfectly uniform bright magenta #FF00FF background, no shadows or objects on the background. '
PARTS = {
    'head': 'Only the complete HEAD, including all hair, crown if present, ears and short neck. No shoulders or torso. Preserve the exact face, hair and head ornaments from the reference. Attentive neutral expression.',
    'torso': 'Only the TORSO from shoulder caps to waist, with the exact clothing, drape, necklace and sacred thread of the reference. No head, arms or hands. Modest complete clothing. The shoulder and waist edges must be clean attachment surfaces.',
    'lower': 'Only the LOWER BODY from waist to both feet, with the exact lower garment, pleats, borders and drape continuation of the reference. No torso or arms. Both feet complete and clearly visible.',
    'upper': 'Only ONE UPPER ARM from shoulder to elbow, in a straight vertical orientation with shoulder at top and elbow at bottom. Exact skin, sleeve and armband from the reference. No forearm, hand, body or face. Rounded overlapping attachment ends.',
    'fore': 'Only ONE FOREARM WITH OPEN HAND, elbow at top and fingers at bottom, vertical. Exact skin, wrist ornament and elegant adult hand from reference. No upper arm, body, face or other object. Rounded elbow attachment.',
    'concern': 'Preserve this exact isolated head, its shape, hairstyle, ornaments and angle. Change ONLY eyebrows and mouth to restrained concern or grief. No new character, expression exaggeration or other body part.',
    'blink': 'Preserve this exact isolated head, its face shape, hairstyle, ornaments and angle. Change ONLY the eyes to gently closed for a natural blink; mouth and eyebrows remain unchanged. No new character or body part.'
}


def safe_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,46}', value):
        raise ValueError('Invalid animation asset ID')
    return value


def tasks(stage, style_reference=None):
    """A deterministic asset graph created from any validated story's characters."""
    result = []
    for character in stage['characters']:
        cid = safe_id(character['id'])
        identity = character['description']
        result.append(dict(id=cid+'-anchor', kind='anchor', character_id=cid, reference=style_reference,
            width=768, height=1344, prompt=STYLE+KEY+'One complete full-body character only, from head to feet, '
            'three-quarter neutral standing pose, hands clear of the torso, consistent scale and readable silhouette. '
            'Use the reference ONLY for its flat illustration style, proportions, outlines and decorative treatment. '
            'Create the newly described person; do not copy the reference identity, face, gender, costume, weapons, text, logo or background. '
            +('Exactly FOUR distinct complete arms. ' if character['archetype']=='deity-4' else 'Exactly TWO complete arms. ')
            +('Correct vanara monkey face, fur and a long attached curved tail, never a human face. ' if character['archetype']=='vanara-2' else '')+identity))
        for part, direction in PARTS.items():
            reference = cid+'-head' if part in ('concern', 'blink') else cid+'-anchor'
            result.append(dict(id=cid+'-'+part, kind='part', part=part, character_id=cid,
                reference=reference, width=768, height=768,
                prompt=STYLE+KEY+'Character identity: '+identity+' Extract or redraw a single isolated animation rig part from the supplied character reference. '
                +'Keep identity, lighting and color unchanged. '+direction+' Exactly one requested isolated part, no complete character.'))
        held=list(character.get('attributes',{}).values())+[v for b in stage.get('beats',[]) for a in b['actors']
              if a['id']==cid for v in a.get('held',{}).values()]
        if any(v!='empty' for v in held):
            result.append(dict(id=cid+'-grip',kind='part',part='grip',character_id=cid,reference=cid+'-fore',
                width=768,height=768,prompt=STYLE+KEY+'Keep this exact isolated forearm, skin, wrist ornament, orientation and dimensions. '
                'Change only the fingers into a gently closed natural gripping hand suitable for holding a slim handle. '
                'Do not draw the object, other limb, face or body. Elbow at top, hand at bottom.'))
        if character['archetype']=='vanara-2':
            result.append(dict(id=cid+'-tail',kind='part',part='tail',character_id=cid,reference=cid+'-anchor',
                width=768,height=768,prompt=STYLE+KEY+'Only the single complete long curved vanara TAIL from the supplied character. '
                'Preserve its exact fur color and outline. The attachment root is at bottom left, the tail curves upward to the right. '
                'No body, hands, face, text or other object. Leave a wide empty margin. '+identity))
    for prop in stage.get('props',[]):
        pid=safe_id(prop['id'])
        result.append(dict(id='prop-'+pid,kind='prop',reference=style_reference,width=768,height=768,
            prompt=STYLE+KEY+'Exactly one complete isolated object, vertical upright orientation with a wide empty margin. '
            'No hand, person, body part, text or logo. Use the reference only for flat drawn visual style, never copy its person or background. '
            +prop['description']))
    for background in stage['backgrounds']:
        bid = safe_id(background['id'])
        result.append(dict(id='bg-'+bid, kind='background', reference=None, width=768, height=1344,
            prompt=STYLE+'Vertical 9:16 clean layered background plate for animation, no people, animals, body parts or '
            'foreground obstruction across the lower central stage. Quiet upper fifteen percent for editor titles. '
            +background['description']))
    return result


def graph(prompt, seed, width, height, prefix, reference=None):
    if not 256 <= width <= 1536 or not 256 <= height <= 1536 or width%16 or height%16:
        raise ValueError('Invalid bounded asset dimensions')
    safe_id(prefix)
    g = {
      '1': {'class_type':'UNETLoader','inputs':{'unet_name':'flux-2-klein-4b-fp8.safetensors','weight_dtype':'default'}},
      '2': {'class_type':'CLIPLoader','inputs':{'clip_name':'qwen_3_4b.safetensors','type':'flux2','device':'default'}},
      '3': {'class_type':'VAELoader','inputs':{'vae_name':'flux2-vae.safetensors'}},
      '4': {'class_type':'CLIPTextEncode','inputs':{'clip':['2',0],'text':prompt}},
      '5': {'class_type':'ConditioningZeroOut','inputs':{'conditioning':['4',0]}},
      '6': {'class_type':'CFGGuider','inputs':{'model':['1',0],'positive':['4',0],'negative':['5',0],'cfg':1.}},
      '7': {'class_type':'RandomNoise','inputs':{'noise_seed':seed}},
      '8': {'class_type':'KSamplerSelect','inputs':{'sampler_name':'euler'}},
      '9': {'class_type':'Flux2Scheduler','inputs':{'steps':4,'width':width,'height':height}},
      '10': {'class_type':'EmptyFlux2LatentImage','inputs':{'width':width,'height':height,'batch_size':1}},
      '11': {'class_type':'SamplerCustomAdvanced','inputs':{'noise':['7',0],'guider':['6',0],'sampler':['8',0],'sigmas':['9',0],'latent_image':['10',0]}},
      '12': {'class_type':'VAEDecode','inputs':{'samples':['11',0],'vae':['3',0]}},
      '13': {'class_type':'SaveImage','inputs':{'images':['12',0],'filename_prefix':prefix}}
    }
    if reference:
        if not re.fullmatch(r'[a-z0-9-]+\.png', reference):
            raise ValueError('References must be generated local PNG assets')
        g.update({
          '14': {'class_type':'LoadImage','inputs':{'image':reference}},
          '15': {'class_type':'ImageScaleToTotalPixels','inputs':{'image':['14',0],'upscale_method':'lanczos','megapixels':.75}},
          '16': {'class_type':'VAEEncode','inputs':{'pixels':['15',0],'vae':['3',0]}},
          '17': {'class_type':'ReferenceLatent','inputs':{'conditioning':['4',0],'latent':['16',0]}},
          '18': {'class_type':'ReferenceLatent','inputs':{'conditioning':['5',0],'latent':['16',0]}}
        })
        g['6']['inputs'].update(positive=['17',0],negative=['18',0])
    return g
