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

    def test_deity_and_vanara_templates_keep_anatomy_and_attributes(self):
        from autoposter.reels.engine import qualification
        stage,timing=qualification.fixture()
        director.validate(stage,{'characters':stage['characters']},timing)
        board=director.composition(stage,timing)
        self.assertEqual(set(board['beats'][0]['actors'][0]['held']),director.HANDS)
        self.assertFalse(board['beats'][0]['actors'][0]['flip'])
        self.assertEqual(board['beats'][6]['actors'][0]['archetype'],'vanara-2')
        self.assertIn('qa-hanuman',board['tails'])
        tasks=assets.tasks(stage,'style-reference')
        anchors=[t for t in tasks if t['kind']=='anchor']
        self.assertTrue(all(t['reference']=='style-reference' for t in anchors))
        self.assertTrue(any(t['part']=='tail' for t in tasks if t['kind']=='part'))
        self.assertTrue(any(t['part']=='grip' for t in tasks if t['kind']=='part'))
        self.assertEqual(sum(t['kind']=='prop' for t in tasks),4)

    def test_deity_attributes_cannot_be_missing_or_reversed_by_flipping(self):
        from autoposter.reels.engine import qualification
        stage,timing=qualification.fixture()
        stage['beats'][0]['actors'][0]['position']='right'
        actor=director.composition(stage,timing)['beats'][0]['actors'][0]
        self.assertFalse(actor['flip'])
        stage['characters'][0]['attributes'].pop('back-right')
        with self.assertRaisesRegex(ValueError,'all four hands'):
            director.validate(stage,{'characters':stage['characters']},timing)

    def test_reference_replacement_is_validated_before_overwriting(self):
        from autoposter.reels.engine import style
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'reference.png'
            im=Image.new('RGB',(300,400))
            # Enough image content to meet the bounded reference contract.
            import random
            rng=random.Random(123);im.putdata([(rng.randrange(256),rng.randrange(256),rng.randrange(256)) for _ in range(120000)])
            im.save(p)
            digest=style.install_reference(tmp,p)
            self.assertEqual(style.reference_bytes(tmp,digest),p.read_bytes())
            original=style.reference_path(tmp).read_bytes()
            bad=Path(tmp)/'invalid.png';bad.write_bytes(b'not an image')
            with self.assertRaises(ValueError):style.install_reference(tmp,bad)
            self.assertEqual(style.reference_path(tmp).read_bytes(),original)

    def test_script_repairs_are_bounded_cached_and_before_voice(self):
        from autoposter.reels.engine import script
        original={'narration':'original unsupported wording'}
        candidate={'narration':'corrected source-aligned Hindi wording'}
        rejected={'verdict':'needs_review','unsupported_claims':['unsupported wording']}
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);generate=Mock(return_value=candidate)
            result,decision=script.repair(original,rejected,{'text':'approved'},'prompt',folder,generate,
                lambda value:value,Mock(return_value={'verdict':'pass','unsupported_claims':[]}))
            self.assertEqual(result,candidate)
            self.assertEqual(decision['verdict'],'pass')
            self.assertTrue((folder/'script-selection.json').is_file())
            self.assertFalse((folder/'narration.wav').exists())
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);generate=Mock(return_value=candidate);reviewer=Mock(return_value=dict(rejected))
            for _ in range(2):
                with self.assertRaisesRegex(ValueError,'two bounded repairs'):
                    script.repair(original,rejected,{},'prompt',folder,generate,lambda value:value,reviewer)
            self.assertEqual(generate.call_count,2)
            (folder/'narration.wav').write_bytes(b'approved voice')
            with self.assertRaisesRegex(ValueError,'existing approved narration'):
                script.repair(original,rejected,{},'prompt',folder,generate,lambda value:value,reviewer)

    def test_stage_source_failures_are_corrected_before_asset_generation(self):
        stage,plan,timing=story()
        plan['beats']=[{}]*12
        decision=Mock(side_effect=[{'verdict':'needs_review','issues':['Wrong witness']},
                                   {'verdict':'pass','issues':[]}])
        with tempfile.TemporaryDirectory() as tmp:
            generate=Mock(return_value=stage)
            director.prepare(plan,timing,{},tmp,generate,source_review=decision)
            self.assertEqual(generate.call_count,2)
            self.assertIn('Wrong witness',generate.call_args.args[0])

    def test_multiheaded_figure_cannot_enter_the_human_cast(self):
        stage,plan,timing=story()
        plan['characters'].append(dict(id='ravana',description='A ten-headed demon king with twenty arms and ten golden crowns.'))
        permitted=director.schema(plan)['properties']['characters']['items']['properties']['id']['enum']
        self.assertNotIn('ravana',permitted)
        bad=copy.deepcopy(stage)
        bad['characters'][0].update(id='ravana',description=plan['characters'][1]['description'])
        bad['beats'][0]['actors'][0]['id']='ravana'
        with self.assertRaisesRegex(ValueError,'Unsupported multiheaded anatomy'):
            director.validate(bad,plan,timing)

    def test_queued_test_cannot_enable_weekly_automation(self):
        from autoposter.reels import commands
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(tmp,ROOT)
            store.configure(kaggle_owner='owner',brief='Researched Hindu mythology',free_api_projects_confirmed=True,
                content_profile='mythology_cutout',visual_direction='cutout_v1',voice='Charon')
            store.enqueue()
            with self.assertRaisesRegex(ValueError,'stays paused until validation passes'):
                commands.handle('reel schedule on',store)
            self.assertFalse(store.config()['enabled'])
            self.assertFalse(store.config()['auto_publish'])

    def test_pacing_correction_keeps_script_and_invalidates_old_asr(self):
        import wave
        from autoposter.reels.engine import voice
        def audio(seconds):
            stream=io.BytesIO()
            with wave.open(stream,'wb') as wav:
                wav.setparams((1,2,24000,0,'NONE','not compressed'));wav.writeframes(b'\x00\x00'*int(24000*seconds))
            return stream.getvalue()
        plan={'narration':'An unchanged Hindi narration'}
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);(folder/'narration.wav').write_bytes(audio(97))
            (folder/'voice_metadata.json').write_text(json.dumps(dict(voice='Charon',script_sha256=hashlib.sha256(plan['narration'].encode()).hexdigest())))
            (folder/'words.json').write_text('old ASR')
            synth=Mock(return_value=audio(124))
            self.assertTrue(voice.ensure_pacing(plan,folder,synth))
            self.assertEqual(voice.duration((folder/'narration.wav').read_bytes()),124)
            self.assertTrue((folder/'previous-voice-words.json').is_file())
            self.assertFalse((folder/'words.json').exists())
            self.assertFalse(voice.ensure_pacing(plan,folder,synth))
            self.assertEqual(synth.call_count,1)

    def test_keying_removes_enclosed_screen_holes_without_erasing_pink_props(self):
        try:import scipy
        except ImportError:self.skipTest('Kaggle image-QC dependencies are unavailable locally')
        from PIL import Image,ImageDraw
        from autoposter.reels.engine import rig
        image=Image.new('RGB',(768,768),'#ff00ff');draw=ImageDraw.Draw(image)
        draw.rectangle((200,180,540,620),fill='#e070aa')
        draw.rectangle((300,280,400,400),fill='#ff00ff')
        cut,_=rig.keyed(image)
        self.assertEqual(cut.getpixel((150,150))[3],0)
        self.assertEqual(cut.getpixel((30,30))[3],255)

    def test_native_video_has_thirty_six_continuous_unretimed_shots(self):
        from autoposter.reels.engine import video_director
        _,plan,timing=story()
        board={'shots':[dict(character_ids=['traveller'],frame='An expressive adult traveller in an ornate indigo and ochre forest scene, attentive and standing beside the river.',
            motion='The traveller turns the head, raises one hand slowly and blinks while leaves drift past the camera.') for _ in range(36)]}
        video_director.validate(board,plan,timing)
        cuts=video_director.timeline(board,timing)
        self.assertEqual(len(cuts),36);self.assertEqual(cuts[0]['start'],0);self.assertEqual(cuts[-1]['end'],120)
        self.assertTrue(all(2<=c['end']-c['start']<=6 for c in cuts))
        self.assertTrue(all(a['end']==b['start'] for a,b in zip(cuts,cuts[1:])))
        board['shots'][0]['character_ids']=['invented']
        with self.assertRaises(ValueError):video_director.validate(board,plan,timing)

    def test_video_model_uses_image_conditioning_and_both_noise_experts(self):
        from autoposter.reels.engine import video_models
        graph=video_models.graph(video_models.SPEC,'The character slowly turns and raises a hand.',123,'scene00',65,'keyframe-00.png')
        self.assertEqual(graph['8']['class_type'],'WanImageToVideo')
        self.assertEqual(graph['1']['class_type'],'UnetLoaderGGUFAdvanced')
        self.assertEqual(graph['15']['inputs']['end_at_step'],2)
        self.assertEqual(graph['16']['inputs']['start_at_step'],2)
        self.assertEqual(graph['16']['inputs']['latent_image'],['15',0])
        self.assertEqual(graph['10']['class_type'],'SaveImage')
        with self.assertRaises(ValueError):video_models.graph({},'x',1,'scene00',65,'../secret.png')

    def test_native_worker_bundle_cannot_invoke_the_cutout_renderer(self):
        source=bundle.source_code(ROOT,native=True)
        self.assertIn('engine.video_worker import main',source)
        self.assertNotIn('engine.worker import main',source)


if __name__=='__main__':unittest.main()
