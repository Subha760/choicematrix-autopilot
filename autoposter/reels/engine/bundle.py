"""Bundle only reviewed worker source, never environment files or credentials."""
import base64
import io
import zipfile
from pathlib import Path


def source_code(root,native=False,benchmark=False):
    root = Path(root)
    memory = io.BytesIO()
    with zipfile.ZipFile(memory,'w',zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('autoposter/__init__.py','')
        archive.writestr('autoposter/reels/__init__.py','')
        for name in ('__init__.py','assets.py','models.json','style.py','style.json','renderer.cjs','comfy.py','director.py','rig.py','worker.py','qualification.py'):
            archive.write(root/'autoposter/reels/engine'/name,'autoposter/reels/engine/'+name)
        if native:
            for name in ('video_director.py','video_worker.py','video_models.py','video-models.json'):
                archive.write(root/'autoposter/reels/engine'/name,'autoposter/reels/engine/'+name)
        if benchmark:
            if not native:raise ValueError('T2V qualification requires the native storyboard modules')
            for name in ('t2v.py','t2v-models.json'):
                archive.write(root/'autoposter/reels/engine'/name,'autoposter/reels/engine/'+name)
        archive.write(root/'autoposter/reels/kaggle_worker.py','autoposter/reels/kaggle_worker.py')
    encoded = base64.b64encode(memory.getvalue()).decode()
    return ("import base64,io,zipfile,sys\nfrom pathlib import Path\n"
            "root=Path('/kaggle/temp/cm-engine-code');root.mkdir(parents=True,exist_ok=True)\n"
            f"zipfile.ZipFile(io.BytesIO(base64.b64decode({encoded!r}))).extractall(root)\n"
            "sys.path.insert(0,str(root))\nfrom autoposter.reels.engine."+('t2v' if benchmark else 'video_worker' if native else 'worker')+" import main\nmain()\n")
