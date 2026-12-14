"""Story independence, reusable identity, bounded rendering and publication gates."""
import copy
import io
import json
import tempfile
import unittest
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock,MagicMock
from unittest.mock import patch
from types import SimpleNamespace

from autoposter.reels import kaggle,controller
from autoposter.reels import ai
from autoposter.reels.state import Store
from autoposter.reels.engine import assets,director,review,bundle

ROOT=Path(__file__).resolve().parents[1]


def story(name='traveller'):
    character=dict(id=name,archetype='humanoid-2',description='Adult Indian traveller with a distinctive oval face, black braid, maroon dhoti and ornate ochre shawl.')
    stage=dict(characters=[character],backgrounds=[dict(id='riverside',description='Layered riverbank with indigo trees, gold evening light, a quiet central stage and a distant hermitage.')],
        beats=[dict(plate='riverside',visual_event='The traveller listens and raises a hand in wonder.',
                    actors=[dict(id=name,position='center',action='explain',halo=False)],snake=False) for _ in range(12)])
    plan=dict(characters=[dict(id=name)],narration='approved source-reviewed Hindi story')
    timeline=[dict(start=i*10,end=(i+1)*10,emphasis=['A Hidden Story','A Lasting Lesson']) for i in range(12)]
    return stage,plan,timeline


class AnimationEngineTests(unittest.TestCase):
    def test_unrelated_cast_needs_no_story_specific_art_or_positions(self):
        for cid in ('traveller','devayani'):
            stage,plan,timing=story(cid)
            director.validate(stage,plan,timing)
            board=director.composition(stage,timing)
            self.assertEqual(set(board['atlases']),{cid})
            self.assertEqual(sum(len(b['cameras']) for b in board['beats']),36)
            self.assertEqual(board['beats'][-1]['end'],120)
            self.assertEqual({a['rig'] for b in board['beats'] for a in b['actors']},{cid})
            self.assertNotIn('ruru',json.dumps(board))

    def test_every_generated_part_uses_its_own_character_reference(self):
        stage,_,_=story()
        stage['characters'].append(dict(stage['characters'][0],id='friend'))
        tasks=assets.tasks(stage)
        for task in tasks:
            if task['kind']=='part':
                cid=task['character_id']
                expected=cid+'-head' if task['part'] in ('concern','blink') else cid+'-anchor'
                self.assertEqual(task['reference'],expected)
        self.assertEqual(len(tasks),17)

    def test_no_unsupported_anatomy_or_invented_witnesses(self):
        for change in ('archetype','identity','overlap','timing'):
            stage,plan,timing=story()
            if change=='archetype':stage['characters'][0]['archetype']='deity-four-arm'
            if change=='identity':plan['characters']=[]
            if change=='overlap':stage['beats'][0]['actors']*=2
            if change=='timing':timing[2]['start']+=1
            with self.assertRaises(ValueError):director.validate(stage,plan,timing)

    def test_model_graph_is_native_local_and_reference_conditioned(self):
        graph=assets.graph('draw one head',12,768,768,'traveller-head','traveller-anchor.png')
        self.assertEqual(graph['6']['inputs']['positive'],['17',0])
        self.assertEqual(graph['17']['class_type'],'ReferenceLatent')
        self.assertEqual(graph['18']['class_type'],'ReferenceLatent')
        self.assertEqual(graph['9']['inputs']['steps'],4)
        self.assertNotIn('api_key',json.dumps(graph))
        with self.assertRaises(ValueError):assets.graph('x',1,768,768,'head','../secret.png')

    def test_cached_direction_cannot_change_the_story(self):
        stage,plan,timing=story()
        with tempfile.TemporaryDirectory() as tmp:
            generate=Mock(return_value=stage)
            director.prepare(plan,timing,{'source':'approved'},tmp,generate)
            director.prepare(plan,timing,{'source':'approved'},tmp,generate)
            self.assertEqual(generate.call_count,1)
            with self.assertRaisesRegex(ValueError,'different approved story'):
                director.prepare(dict(plan,narration='changed story'),timing,{'source':'approved'},tmp,generate)

    def test_invalid_model_direction_is_repaired_with_a_bound(self):
        stage,plan,timing=story()
        with tempfile.TemporaryDirectory() as tmp:
            generate=Mock(side_effect=[{'unexpected':'shape'},stage])
            self.assertEqual(director.prepare(plan,timing,{},tmp,generate),stage)
            self.assertEqual(generate.call_count,2)
            self.assertIn('Repair this candidate',generate.call_args.args[0])
            self.assertIn('schema',generate.call_args.kwargs)
        with tempfile.TemporaryDirectory() as tmp:
            generate=Mock(return_value={'unexpected':'shape'})
            for _ in range(2):
                with self.assertRaisesRegex(ValueError,'two bounded repairs'):
                    director.prepare(plan,timing,{},tmp,generate)
            self.assertEqual(generate.call_count,3)

    def test_partial_or_stale_quality_decision_cannot_publish(self):
        manifest={'sha256':'a'*64}
        decision=dict(verdict='pass',issues=[],checks={k:True for k in review.CHECKS},manifest_sha256=director.fingerprint(manifest))
        self.assertTrue(review.passed(decision,manifest))
        for failed in (dict(decision,issues=['Detached hand']),dict(decision,checks={'identity':True}),
                       dict(decision,manifest_sha256='b'*64)):
            self.assertFalse(review.passed(failed,manifest))
        job={'config':{'visual_direction':'cutout_v1'},'manifest':manifest}
        store=Mock();client=Mock()
        controller.publish(job,store,client)
        self.assertEqual(job['status'],'needs_visual_review')
        client.result.assert_not_called()

    def test_worker_bundle_is_allowlisted(self):
        source=bundle.source_code(ROOT)
        self.assertIn('engine.worker import main',source)
        # The archive must never discover arbitrary repo files, env files or controller modules.
        import ast,base64,re
        payload=re.search(r'b64decode\(([^)]+)\)',source).group(1)
        archive=zipfile.ZipFile(io.BytesIO(base64.b64decode(ast.literal_eval(payload))))
        self.assertNotIn('.env',archive.namelist())
        self.assertNotIn('autoposter/reels/controller.py',archive.namelist())
        self.assertIn('autoposter/reels/engine/renderer.cjs',archive.namelist())

    def test_legacy_manifest_cannot_masquerade_as_engine_output(self):
        manifest=dict(version=1,file='reel.mp4',bytes=10000,sha256='a'*64,width=1080,height=1920,
                      duration=120.,video_codec='h264',audio_codec='aac')
        with self.assertRaisesRegex(ValueError,'automatic illustrated'):
            kaggle.check_manifest(manifest,'cutout_v1')

    def test_free_quota_uses_whole_days_and_rejects_paid_scaling(self):
        client=object.__new__(kaggle.Client)
        client.api=Mock()
        api=Mock();context=MagicMock();context.__enter__.return_value=api
        client.api.build_kaggle_client.return_value=context
        quota=SimpleNamespace(total_time_allowed=timedelta(hours=30),time_used=timedelta(minutes=25),
                              time_reserved=timedelta(),is_pay_to_scale_enabled=False)
        api.kernels.kernels_api_client.get_accelerator_quota_statistics.return_value=SimpleNamespace(gpu_quota=quota)
        self.assertEqual(client.require_free_gpu(10800),30*3600-25*60)
        quota.is_pay_to_scale_enabled=True
        with self.assertRaisesRegex(ValueError,'paid scaling'):client.require_free_gpu(600)
        quota.is_pay_to_scale_enabled=False
        quota.time_reserved=timedelta(hours=29)
        with self.assertRaisesRegex(ValueError,'free GPU quota'):client.require_free_gpu(10800)

    def test_cutout_worker_cannot_render_on_the_vm(self):
        from autoposter.reels.engine import worker
        with self.assertRaisesRegex(RuntimeError,'only inside Kaggle'):worker.main()

    def test_generated_part_qc_rejects_clipping_and_extra_objects(self):
        try:
            import scipy
        except ImportError:
            self.skipTest('Image QC dependencies are installed by the Kaggle Comfy runtime')
        from PIL import Image,ImageDraw
        from autoposter.reels.engine import rig
        base=Image.new('RGB',(768,768),'#ff00ff')
        draw=ImageDraw.Draw(base);draw.rounded_rectangle((280,180,480,640),radius=40,fill='#b88b58')
        part,qc=rig.keyed(base)
        self.assertLess(part.width,768)
        self.assertEqual(part.mode,'RGBA')
        draw.rectangle((50,100,150,250),fill='#b88b58')
        with self.assertRaisesRegex(ValueError,'extra disconnected'):rig.keyed(base)
        clipped=Image.new('RGB',(768,768),'#ff00ff');ImageDraw.Draw(clipped).rectangle((0,200,250,650),fill='#b88b58')
        with self.assertRaisesRegex(ValueError,'clipped'):rig.keyed(clipped)

    def test_explicit_temporary_ai_failure_resumes_saved_preparation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(tmp,ROOT)
            store.configure(kaggle_owner='owner',brief='Researched Hindi mythology',free_api_projects_confirmed=True,
                content_profile='mythology_cutout',visual_direction='cutout_v1',voice='Charon')
            job=store.enqueue();job['status']='preparing';store.save(job)
            with patch.object(controller,'advance',side_effect=ai.TemporaryAIError('HTTP 503')):
                controller.tick(store)
            saved=store.jobs()[0]
            self.assertEqual(saved['status'],'queued')
            self.assertEqual(saved['temporary_ai_failures'],1)
            self.assertNotIn('gpu_reserved_at',saved)

    def test_ambiguous_ai_interruption_does_not_replay_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(tmp,ROOT)
            store.configure(kaggle_owner='owner',brief='Researched Hindi mythology',free_api_projects_confirmed=True,
                content_profile='mythology_cutout',visual_direction='cutout_v1',voice='Charon')
            job=store.enqueue();job['status']='preparing';store.save(job)
            with patch.object(controller,'advance',side_effect=TimeoutError('ambiguous response')):
                controller.tick(store)
            self.assertEqual(store.jobs()[0]['status'],'needs_attention')

    def test_weekly_generator_rotates_stories_without_changing_style(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(tmp,ROOT)
            store.configure(kaggle_owner='owner',brief='Researched Hindu mythology',free_api_projects_confirmed=True,
                content_profile='mythology_cutout',visual_direction='cutout_v1',voice='Charon',story_id='ruru-pramadvara-half-life')
            first=store.enqueue(slot='week-one')
            first.update(status='complete');store.save(first)
            second=store.enqueue(slot='week-two')
            self.assertNotEqual(first['config']['story_id'],second['config']['story_id'])
            self.assertEqual(second['config']['visual_direction'],'cutout_v1')

    def test_unused_prop_character_does_not_generate_a_human_rig(self):
        stage,plan,timing=story()
        stage['characters'].append(dict(id='serpent',archetype='humanoid-2',description='A snake represented by an animated prop; this unused human fallback must never be rendered.'))
        normalized=director.trim_unused(stage)
        director.validate(normalized,plan,timing)
        self.assertEqual([c['id'] for c in normalized['characters']],['traveller'])
        self.assertFalse(any(t['id'].startswith('serpent-') for t in assets.tasks(normalized)))

    def test_actual_serpent_cannot_be_downgraded_to_a_human(self):
        stage,plan,timing=story('serpent')
        plan['characters'][0]['description']='Small elderly brown snake with subtle tan bands and no cobra hood.'
        with self.assertRaisesRegex(ValueError,'nonhuman or multiarmed'):
            director.validate(stage,plan,timing)


if __name__=='__main__':unittest.main()
