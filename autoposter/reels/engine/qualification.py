"""Reusable template regression scene, never published as a mythology story."""
import hashlib
import json
import shutil
from pathlib import Path

from . import director,comfy


def fixture():
    characters=[
        dict(id='qa-vishnu',archetype='deity-4',description='Lord Vishnu as a serene adult four-armed deity with deep blue skin, large almond eyes, a tall ornate gold crown, yellow dhoti with red-gold borders, necklaces and armlets. Exactly four distinct arms. Correct human face; no extra heads.',
             attributes={'back-right':'qa-chakra','back-left':'qa-conch','right':'qa-lotus','left':'qa-mace'}),
        dict(id='qa-hanuman',archetype='vanara-2',description='Hanuman with a proper noble vanara monkey face and muzzle, warm pale ochre fur, dark almond eyes, gold crown and earrings, red dhoti with narrow gold border, sacred thread, gold armbands, complete furry hands and feet, exactly two arms and one long curved tail.',
             attributes={'right':'qa-mace'})]
    descriptions={
        'qa-chakra':('A single ornate golden Sudarshana chakra disc with a circular ring and evenly spaced pointed rays, flat Indian mythology cutout drawing.','small','bottom'),
        'qa-conch':('A single complete ivory shankha conch shell, traditional spiral form with subtle pale gold detail, flat Indian mythology cutout drawing.','small','bottom'),
        'qa-lotus':('A single pink lotus blossom with a slender connected green stem, simple layered petals, flat Indian mythology cutout drawing.','small','bottom'),
        'qa-mace':('A single complete upright golden gada mace, ornate rounded head at the top and a long slender decorated handle, flat Indian mythology cutout drawing.','tall','bottom')}
    props=[dict(id=pid,description=value[0],shape=value[1],grip=value[2]) for pid,value in descriptions.items()]
    background=dict(id='qa-stage',description='A clean layered indigo and maroon celestial courtyard with a warm gold glow, ornate distant columns, flat shaded decorative illustration and a clear central stage. No people, objects, letters or logos.')
    timeline=[dict(start=i*10,end=(i+1)*10,emphasis=['Character Rig Check','Consistent Visual Style']) for i in range(12)]
    beats=[]
    for i in range(12):
        cid='qa-vishnu' if i<6 else 'qa-hanuman'
        beats.append(dict(plate='qa-stage',visual_event='A non-narrative animation template inspection of the reference character.',
            actors=[dict(id=cid,position='center',action='explain' if i%2 else 'neutral',halo=cid=='qa-vishnu',
                         effect='tail-fire' if i==10 else 'none')],snake=False))
    stage=dict(characters=characters,backgrounds=[background],props=props,beats=beats)
    plan={'characters':characters}
    director.validate(stage,plan,timeline)
    return stage,timeline


def render(directory,output,temp,node,style_file):
    from PIL import Image,ImageDraw
    stage,timeline=fixture()
    board=director.composition(stage,timeline)
    # Four eight-second scenes establish each silhouette and demonstrate motion.
    selected=[board['beats'][0],board['beats'][1],board['beats'][6],board['beats'][10]]
    for i,b in enumerate(selected):b.update(start=i*8,end=(i+1)*8)
    board.update(duration=32,beats=selected)
    shutil.copyfile(style_file,directory/'Title.ttf')
    config=directory/'composition.json';config.write_text(json.dumps(board))
    renderer=Path(__file__).with_name('renderer.cjs')
    grid=Image.new('RGB',(1200,1280),'#221e35')
    draw=ImageDraw.Draw(grid)
    for i,second in enumerate((.8,5.2,9.3,13.2,16.8,21.2,25.2,29.2)):
        target=temp/f'qa-frame-{i}.png'
        comfy.run([node,str(renderer),str(config),'--preview',str(second),str(target)],timeout=30)
        with Image.open(target) as image:
            image.thumbnail((300,600));grid.paste(image,((i%4)*300,(i//4)*640))
        draw.text(((i%4)*300+8,(i//4)*640+605),f'{second:.1f}s',fill='white')
    grid.save(output/'rig-review.jpg',quality=90)
    destination=output/'rig-validation.mp4'
    comfy.run([node,str(renderer),str(config),str(destination)],timeout=400)
    return dict(file=destination.name,sha256=hashlib.sha256(destination.read_bytes()).hexdigest(),duration=32,
                archetypes=['deity-4','vanara-2'],style_reference_sha256=hashlib.sha256((directory/'style-reference.png').read_bytes()).hexdigest(),
                fixture_sha256=director.fingerprint(stage),public_story=False)
