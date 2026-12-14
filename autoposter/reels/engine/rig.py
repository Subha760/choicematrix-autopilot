"""Generated-part extraction and structural QC. Pillow/SciPy run only on Kaggle."""
import hashlib
from pathlib import Path


def keyed(image):
    import numpy as np
    from PIL import Image
    from scipy import ndimage
    rgb = np.asarray(image.convert('RGB')).astype('int16')
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    key = (r>135)&(b>110)&(g<150)&(r-g>65)&(b-g>55)
    border = np.zeros(key.shape, dtype=bool)
    border[0,:] = key[0,:]; border[-1,:] = key[-1,:]
    border[:,0] = key[:,0]; border[:,-1] = key[:,-1]
    background = ndimage.binary_propagation(border, mask=key)
    if background.mean() < .15:
        raise ValueError('Generated part does not have a clean keyed background')
    solid = ~background
    labels, count = ndimage.label(solid)
    sizes = np.bincount(labels.ravel()); sizes[0] = 0
    largest = sizes.argmax()
    if sizes[largest] < key.size*.015 or sizes[largest] > key.size*.82:
        raise ValueError('Generated part has invalid foreground occupancy')
    if sum(sizes[1:]>sizes[largest]*.04)>1:
        raise ValueError('Generated part has extra disconnected objects')
    alpha = (labels==largest).astype('uint8')*255
    # Despill only the narrow antialiased boundary; purple costume interiors stay intact.
    edge = ndimage.binary_dilation(background, iterations=2)&(alpha>0)
    rgb[edge,0] = np.minimum(rgb[edge,0], rgb[edge,1]+40)
    rgb[edge,2] = np.minimum(rgb[edge,2], rgb[edge,1]+45)
    out = Image.fromarray(np.dstack((rgb.clip(0,255).astype('uint8'), alpha)), 'RGBA')
    box = out.getbbox()
    if not box or min(box[2]-box[0],box[3]-box[1]) < 32:
        raise ValueError('Generated part is too small')
    if min(box[0],box[1],image.width-box[2],image.height-box[3]) < 3:
        raise ValueError('Generated part is clipped by the image boundary')
    return out.crop(box), {'foreground_ratio':round(float((alpha>0).mean()),4), 'box':list(box)}


def assemble(character_id, directory):
    from PIL import Image, ImageOps
    directory = Path(directory)
    names = ['head','torso','lower','upper','fore','upper','fore','concern','blink']
    atlas = Image.new('RGBA', (1536,1536))
    report = {}
    for i, name in enumerate(names):
        source = directory / f'{character_id}-{name}.png'
        with Image.open(source) as image:
            if image.size != (768,768):
                raise ValueError('Unexpected part resolution')
            part, qc = keyed(image)
        if i in (5,6):
            part = ImageOps.mirror(part)
        part.thumbnail((460,460), Image.Resampling.LANCZOS)
        atlas.alpha_composite(part, ((i%3)*512+(512-part.width)//2,(i//3)*512+(512-part.height)//2))
        report[name] = dict(qc, sha256=hashlib.sha256(source.read_bytes()).hexdigest())
    target = directory / f'{character_id}-atlas.png'
    atlas.save(target)
    return report


def review_grid(directory, characters):
    from PIL import Image, ImageDraw
    directory = Path(directory)
    grid = Image.new('RGB',(1200,max(1,len(characters))*500),'#e3ddcf')
    draw = ImageDraw.Draw(grid)
    for row, character in enumerate(characters):
        cid = character['id']
        for i, name in enumerate((cid+'-anchor.png',cid+'-atlas.png')):
            with Image.open(directory/name) as raw:
                image = raw.convert('RGBA');image.thumbnail((570,450))
                grid.paste(image,(i*600+(600-image.width)//2,row*500+30),image)
        draw.text((12,row*500+8),cid,fill='black')
    target = directory/'asset-review.jpg';grid.save(target,quality=88)
    return target
