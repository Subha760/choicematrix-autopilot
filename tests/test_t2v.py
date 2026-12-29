"""Candidate T2V generates native-length motion and cannot qualify as a public Reel."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from autoposter.reels import kaggle, kaggle_worker as wan
from autoposter.reels.engine import bundle, comfy, t2v

ROOT=Path(__file__).resolve().parents[1]


class TextVideoTests(unittest.TestCase):
    def test_candidate_is_text_only_with_complete_character_identity_each_shot(self):
        plan={'characters':[{'id':'ruru','description':'Adult sage with tied black hair, ochre robe and amber eyes'}]}
        shot={'character_ids':['ruru'],'frame':'A sage stands beside a forest river.',
              'motion':'He slowly turns his head and raises one hand.'}
        prompt=t2v.shot_prompt(plan,shot)
        self.assertIn(plan['characters'][0]['description'],prompt)
        graph=t2v.graph(t2v.SPEC,prompt,12,'scene00',65)
        self.assertFalse(any(n['class_type']=='LoadImage' for n in graph.values()))
        self.assertEqual(graph['7']['inputs']['length'],65)
        self.assertEqual(graph['8']['inputs']['steps'],30)
        with self.assertRaises(ValueError):t2v.graph(t2v.SPEC,prompt,12,'scene00',65,'keyframe-00.png')
        with self.assertRaises(ValueError):t2v.shot_prompt(plan,dict(shot,character_ids=['invented']))

    def test_native_text_to_video_never_loops_or_slows_short_generated_footage(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); directory=root/'ComfyUI'; output=directory/'output';output.mkdir(parents=True)
            temp=root/'temp';temp.mkdir()
            images=[]
            for i in range(65):
                name=f'frame{i}.png';(output/name).write_bytes(b'fixture')
                images.append(dict(subfolder='',filename=name))
            posted=Mock();posted.json.return_value={'prompt_id':'fixture'}
            history=Mock();history.json.return_value={'fixture':{'outputs':{'10':{'images':images}}}}
            def generated(command,**kw):Path(command[-1]).write_bytes(b'fixture')
            with patch.object(wan,'workflow',side_effect=t2v.graph), \
                 patch.object(wan.requests,'post',return_value=posted) as post, \
                 patch.object(wan.requests,'get',return_value=history), \
                 patch.object(wan,'run',side_effect=generated) as run:
                clip=wan.generate_scene(directory,t2v.SPEC,'Sage turns and raises a hand.',0,temp,
                    Mock(),duration=4,native_motion=True)
            self.assertTrue(clip.exists())
            self.assertEqual(post.call_args.kwargs['json']['prompt']['7']['inputs']['length'],65)
            for call in run.call_args_list:
                command=call.args[0]
                self.assertNotIn('-stream_loop',command)
                self.assertFalse(any('setpts' in str(x) for x in command))

    def test_text_candidate_bundle_and_media_cannot_be_mistaken_for_full_production(self):
        source=bundle.source_code(ROOT,native=True,benchmark=True)
        self.assertIn('engine.t2v import main',source)
        self.assertNotIn('engine.video_worker import main',source)
        with self.assertRaises(ValueError):bundle.source_code(ROOT,benchmark=True)
        with self.assertRaises(ValueError):
            kaggle.check_manifest(dict(version=1,file='t2v-preview.mp4',review_preview=True,publishable=False))

    def test_models_have_immutable_hashes_and_qualification_cannot_run_on_vm(self):
        records=json.loads((ROOT/'autoposter/reels/engine/t2v-models.json').read_text())
        self.assertEqual(len(records),3)
        for item in records:
            self.assertRegex(item['revision'],r'^[a-f0-9]{40}$')
            self.assertRegex(item['sha256'],r'^[a-f0-9]{64}$')
        with patch.object(t2v.Path,'is_dir',return_value=False),patch.object(t2v,'install') as install:
            with self.assertRaises(RuntimeError):t2v.main()
        install.assert_not_called()

    def test_qualification_status_uses_exact_owner_and_kaggle_title_slug(self):
        client=kaggle.Client.__new__(kaggle.Client);client.owner='owner'
        ident='a'*20
        job=dict(id=ident,kernel='owner/cm-wan-t2v-qualification-'+ident,
                 qualification='wan_t2v',review_preview=True,publishable=False)
        self.assertEqual(client.owned(job,'kernel'),job['kernel'])
        for changed in (dict(job,kernel='other/cm-wan-t2v-qualification-'+ident),
                        dict(job,kernel='owner/unrelated'),dict(job,publishable=True),
                        dict(job,qualification=None)):
            with self.assertRaises(ValueError):client.owned(changed,'kernel')


if __name__=='__main__':unittest.main()
