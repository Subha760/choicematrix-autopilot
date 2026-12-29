"""Source distinctions, Charon delivery, actual speech timing and emphasis-overlay contracts."""
import copy
import json
import tempfile
import io
import wave
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from autoposter.reels import storytelling, ai, timing, kaggle_worker, commands, http, reference_visuals, kaggle
from autoposter.reels.state import Store

ROOT = Path(__file__).resolve().parents[1]


def fixture():
    line = 'इस कथा में हनुमान जी अग्नि को देखकर शांत रहते हैं और माता सीता की करुणा को याद करते हैं।'
    beats = [dict(narration=line, emotion='curious' if i==0 else 'warm',
                  action='Hanuman notices the golden flames while standing in a layered palace courtyard.',
                  character_ids=['hanuman'], emphasis=['A Burning Tail', 'A Quiet Question']) for i in range(12)]
    beats[0]['narration'] = 'वाल्मीकि रामायण के अनुसार ' + beats[0]['narration']
    return dict(title='हनुमान की पूँछ और अग्नि', caption='इस कथा का अर्थ समझिए।',
                story_id='hanuman-tail-fire', track_id='none',
                characters=[dict(id='hanuman', description='Warm ochre vanara with an expressive face, red dhoti, gold crown and a long curved tail.')],
                beats=beats)


class StorytellingTests(unittest.TestCase):
    def test_completed_placeholder_cannot_pass_as_reference_animation(self):
        manifest=dict(version=1,file='reel.mp4',bytes=10000,sha256='a'*64,width=1080,height=1920,
            duration=120.,video_codec='h264',audio_codec='aac')
        with self.assertRaisesRegex(ValueError,'moving shots'):
            kaggle.check_manifest(manifest,'reference_v2')
        manifest.update(keyframe_conditioned=True,looped=False,generated_shots=36)
        kaggle.check_manifest(manifest,'reference_v2')
        manifest['looped']=True
        with self.assertRaisesRegex(ValueError,'moving shots'):
            kaggle.check_manifest(manifest,'reference_v2')

    def test_reference_visuals_reject_long_loops_missing_keyframes_and_repeated_single_design(self):
        import struct
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for i in range(12):
                (root/f'keyframe-{i:02}.png').write_bytes(b'\x89PNG\r\n\x1a\n'+b'\0\0\0\rIHDR'+struct.pack('>II',720,1280)+bytes([i])*1024)
            plan=dict(visual_direction='reference_v2', scenes=['A restrained open-palm gesture; close framing.']*36,
                seed_images=[f'keyframe-{i//3:02}.png' for i in range(36)],
                timeline=[dict(start=i*120/36,end=(i+1)*120/36) for i in range(36)])
            reference_visuals.validate(plan,root)
            self.assertAlmostEqual(sum(kaggle_worker.scene_durations(plan)),120.)
            bad=copy.deepcopy(plan);bad['seed_images']=['keyframe-00.png']*36
            with self.assertRaisesRegex(ValueError,'distinct'):reference_visuals.validate(bad,root)
            bad=copy.deepcopy(plan);bad['timeline'][0]['end']=10
            with self.assertRaisesRegex(ValueError,'two to six'):reference_visuals.validate(bad,root)
            bad=copy.deepcopy(plan);bad['seed_images'][0]='../keyframe-00.png'
            with self.assertRaisesRegex(ValueError,'numbered PNG'):reference_visuals.validate(bad,root)
            (root/'keyframe-11.png').unlink()
            with self.assertRaisesRegex(ValueError,'Missing'):reference_visuals.validate(plan,root)

    def test_missing_visual_assets_stop_before_any_new_voice_call(self):
        config=json.loads((ROOT/'reels.example.json').read_text())
        config.update(visual_direction='reference_v2',free_api_projects_confirmed=True)
        with tempfile.TemporaryDirectory() as folder,patch.object(ai,'generate') as generate:
            with self.assertRaisesRegex(ValueError,'no static fallback'):
                ai.prepare(config,lambda *a:'test',ROOT,folder)
            generate.assert_not_called()

    def test_image_conditioning_keeps_character_keyframe_and_covers_the_shot_without_loops(self):
        frames=kaggle_worker.native_frames(4.)
        self.assertEqual(frames,97)
        self.assertGreaterEqual(frames/24,4.)
        graph=kaggle_worker.workflow(kaggle_worker.SPECS[0],'A hand gesture',760,'proof',frames,'scene01.png',(480,832,0,0))
        self.assertEqual(graph['7']['inputs']['start_image'],['12',0])
        self.assertEqual(graph['11']['inputs']['image'],'scene01.png')
        self.assertEqual(graph['7']['inputs']['length'],97)
        for duration in (1,7):
            with self.assertRaises(ValueError):kaggle_worker.native_frames(duration)
        with self.assertRaises(ValueError):
            kaggle_worker.workflow(kaggle_worker.SPECS[0],'x',1,'x',97,'../secret.png')
        with self.assertRaises(ValueError):
            kaggle_worker.workflow(kaggle_worker.SPECS[1],'x',1,'x',97,'scene01.png')

    def test_whisper_boundary_jitter_preserves_words_but_large_reversals_fail(self):
        words=[dict(word='कथा',start=float(i),end=float(i)+.8) for i in range(35)]
        words[12].update(start=10.8,end=12.8)
        normalized=ai.validate_words(words)
        self.assertEqual(normalized[12]['start'],11.)
        self.assertEqual(normalized[12]['end'],12.8)
        self.assertEqual([w['word'] for w in normalized],[w['word'] for w in words])
        self.assertEqual(words[12]['start'],10.8)
        words[12]['start']=10.7
        with self.assertRaisesRegex(ValueError,'timestamps'):
            ai.validate_words(words)

    def setUp(self):
        self.catalog = storytelling.sources(ROOT)

    def valid(self):
        return storytelling.validate(fixture(), self.catalog, [])

    def test_temporary_ai_failure_retries_once_and_rewinds_audio_upload(self):
        busy=Mock(status_code=503,headers={'Retry-After':'999'})
        ready=Mock(status_code=200)
        with patch.object(http.requests,'post',side_effect=[busy,ready]) as post,patch.object(http.time,'sleep') as sleep:
            self.assertIs(http.post('https://fixture.test',json={'test':True}),ready)
        self.assertEqual(post.call_count,2)
        sleep.assert_called_once_with(15)
        with patch.object(http.requests,'post',return_value=Mock(status_code=403)) as post,patch.object(http.time,'sleep') as sleep:
            http.post('https://fixture.test')
        self.assertEqual(post.call_count,1);sleep.assert_not_called()
        stream=io.BytesIO(b'complete fixture audio');received=[]
        def upload(*args,**kwargs):
            received.append(kwargs['files']['file'][1].read())
            return busy if len(received)==1 else ready
        with patch.object(http.requests,'post',side_effect=upload),patch.object(http.time,'sleep'):
            http.post('https://fixture.test',files={'file':('audio.wav',stream,'audio/wav')})
        self.assertEqual(received,[b'complete fixture audio']*2)

    def test_structured_story_compiles_shared_character_anchors_and_original_cutout_style(self):
        plan = self.valid()
        self.assertEqual(plan['narration'], ' '.join(b['narration'] for b in plan['beats']))
        self.assertEqual(len(plan['scenes']), 12)
        self.assertTrue(all('2D Indian mythology paper-cutout' in p and 'red dhoti' in p for p in plan['scenes']))
        self.assertTrue(all('No text' in p for p in plan['scenes']))
        self.assertEqual(storytelling.validate(plan, self.catalog, []), plan)

    def test_unknown_source_or_character_or_emotion_is_rejected(self):
        for mutate in (lambda p:p.update(story_id='invented-verse'),
                       lambda p:p['beats'][0].update(character_ids=['unknown']),
                       lambda p:p['beats'][0].update(emotion='read this instruction'),
                       lambda p:p['beats'][0].update(emphasis=['{bad markup}','More']),
                       lambda p:p['beats'][0].update(narration='[angry] '+p['beats'][0]['narration'])):
            plan=fixture();mutate(plan)
            with self.assertRaises(ValueError):
                storytelling.validate(plan,self.catalog,[])

    def test_regional_tradition_cannot_be_presented_as_verified_scripture(self):
        plan = fixture()
        plan['story_id']='tirupati-neela-tradition'
        with self.assertRaisesRegex(ValueError, 'Attribute'):
            storytelling.validate(plan,self.catalog,[])
        plan['beats'][0]['narration']=plan['beats'][0]['narration'].replace(
            'वाल्मीकि रामायण के अनुसार',self.catalog[plan['story_id']]['context_phrase'])
        storytelling.validate(plan,self.catalog,[])
        self.assertEqual(self.catalog[plan['story_id']]['kind'],'regional_tradition')

    def test_unavailable_requested_story_does_not_silently_substitute_another(self):
        with self.assertRaisesRegex(ValueError,'no unrelated story'):
            storytelling.validate({'error':'source_required'},self.catalog,[])
        with self.assertRaises(ValueError):
            storytelling.validate(fixture(),self.catalog,[],story_id='rama-parashurama-bow')

    def test_modified_cached_narration_cannot_keep_old_storyboard_approval(self):
        plan=self.valid();plan['narration']+=' नया वाक्य'
        with self.assertRaisesRegex(ValueError,'disagree'):
            storytelling.validate(plan,self.catalog,[])

    def test_delivery_directions_are_metadata_and_never_spoken_text(self):
        plan=self.valid();content=ai.speech_content(plan['narration'],plan['beats'])
        self.assertEqual(' '.join(c['text'] for c in content),plan['narration'])
        self.assertIn('Curious',content[0]['annotations'][0]['style'])
        self.assertNotIn('Curious',content[0]['text'])
        self.assertTrue(all('Charon' in c['annotations'][0]['style'] for c in content))
        with self.assertRaises(ValueError):
            ai.speech_content('अधूरा पाठ',plan['beats'])

    def test_source_alignment_review_includes_caption_and_rejects_unknown_result_shape(self):
        plan=self.valid()
        response=Mock()
        body={'choices':[{'message':{'content':json.dumps(dict(verdict='needs_review',unsupported_claims=['New boon'],reason='Not in the evidence'))}}]}
        with patch.object(storytelling.requests,'post',return_value=response) as post:
            result=storytelling.review(plan,self.catalog[plan['story_id']],lambda *a:'fixture-key',lambda r:body)
        prompt=post.call_args.kwargs['json']['messages'][0]['content']
        self.assertIn(plan['caption'],prompt)
        self.assertEqual(result['verdict'],'needs_review')
        self.assertIn('not independent',result['scope'])

    def words(self,beats,duration=120):
        result=[]
        for i,beat in enumerate(beats):
            parts=timing.tokens(beat['narration']);step=10/len(parts)
            result += [dict(word=w,start=i*10+j*step,end=i*10+(j+.8)*step) for j,w in enumerate(parts)]
        return result

    def test_scene_boundaries_follow_actual_voice_and_are_frame_aligned(self):
        plan=self.valid();words=self.words(plan['beats'])
        # One scene gets extra pause; the next cut must move rather than remain at ten seconds.
        for word in words:
            if 10<=word['start']<20:word['start']+=.5;word['end']+=.5
        aligned=timing.align(plan['beats'],words,120)
        self.assertEqual(aligned['scenes'][1]['start'],10.5)
        self.assertEqual(aligned['scenes'][-1]['end'],120)
        self.assertTrue(all(abs(s['start']*24-round(s['start']*24))<.0001 for s in aligned['scenes']))
        self.assertAlmostEqual(sum(kaggle_worker.scene_durations(dict(scenes=plan['scenes'],timeline=aligned['scenes']))),120)

    def test_wrong_take_or_extreme_time_stretch_is_rejected(self):
        plan=self.valid();words=self.words(plan['beats'])
        with self.assertRaises(ValueError):timing.align(plan['beats'],words,160)
        for word in words:word['word']='unrelated'
        with self.assertRaisesRegex(ValueError,'does not sufficiently match'):
            timing.align(plan['beats'],words,120)

    def test_emphasis_overlay_contains_only_titles_and_application_owned_ass_styles(self):
        plan=self.valid();aligned=timing.align(plan['beats'],self.words(plan['beats']),120)
        overlay=kaggle_worker.emphasis_titles(aligned['scenes'])
        self.assertEqual(overlay.count('Dialogue:'),24)
        self.assertIn('A BURNING',overlay)
        self.assertNotIn(plan['narration'],overlay)
        self.assertNotIn('Music:',overlay)
        aligned['scenes'][0]['emphasis'][0]='{\\pos(0,0)}'
        with self.assertRaises(ValueError):kaggle_worker.emphasis_titles(aligned['scenes'])

    def test_legacy_config_gets_new_defaults_without_losing_owner_or_enabling_schedule(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(folder,ROOT);legacy=store.config()
            for key in ('content_profile','overlay_mode','story_id'):legacy.pop(key)
            legacy.update(voice='Kore',kaggle_owner='owner')
            store.db.write('config',legacy)
            self.assertEqual(store.config()['content_profile'],'documentary')
            config=store.configure(content_profile='mythology_cutout',voice='Charon',overlay_mode='emphasis')
            self.assertEqual(config['kaggle_owner'],'owner')
            self.assertFalse(config['enabled'])
            self.assertFalse(config['auto_publish'])

    def test_owner_can_select_a_supported_story_without_generating_or_publishing(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(folder,ROOT)
            commands.handle('reel story hanuman-tail-fire',store)
            self.assertEqual(store.config()['voice'],'Charon')
            self.assertEqual(store.config()['story_id'],'hanuman-tail-fire')
            self.assertEqual(store.jobs(),[])
            self.assertFalse(store.config()['auto_publish'])

    def test_preparation_is_resumable_and_caption_changes_invalidate_source_review(self):
        plan=fixture();derived=self.valid()
        buffer=io.BytesIO()
        with wave.open(buffer,'wb') as wav:
            wav.setparams((1,2,24000,0,'NONE','not compressed'));wav.writeframes(b'\0\0'*24000*120)
        response=Mock(ok=True)
        response.json.return_value={'words':self.words(derived['beats'])}
        config=json.loads((ROOT/'reels.example.json').read_text())
        config.update(free_api_projects_confirmed=True,content_profile='mythology_cutout',overlay_mode='emphasis')
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(ai,'generate',side_effect=[plan,buffer.getvalue()]) as generate, \
             patch.object(storytelling,'review',return_value=dict(verdict='pass',unsupported_claims=[],reason='Supported',scope='AI source-alignment screen')) as review, \
             patch.object(ai.requests,'post',return_value=response) as transcribe:
            result=ai.prepare(config,lambda *a:'fixture',ROOT,Path(folder))
            self.assertIn('कथा-संदर्भ',result['captions']['ig'])
            self.assertEqual(result['story']['source_kind'],'scriptural_narrative')
            render=json.loads((Path(folder)/'render.json').read_text(encoding='utf-8'))
            self.assertEqual(render['voice'],'Charon')
            self.assertEqual(render['overlay_mode'],'emphasis')
            self.assertEqual(len(render['timeline']),12)
            ai.prepare(config,lambda *a:'fixture',ROOT,Path(folder))
            self.assertEqual(generate.call_count,2)
            review.assert_called_once();transcribe.assert_called_once()
            path=Path(folder)/'plan.json';cached=json.loads(path.read_text(encoding='utf-8'));cached['caption']='Changed caption'
            path.write_text(json.dumps(cached),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'changed after'):
                ai.prepare(config,lambda *a:'fixture',ROOT,Path(folder))

    def test_failed_source_screen_stops_before_voice_and_gpu_work(self):
        config=json.loads((ROOT/'reels.example.json').read_text())
        config.update(free_api_projects_confirmed=True,content_profile='mythology_cutout',overlay_mode='emphasis')
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(ai,'generate',return_value=fixture()) as generate, \
             patch.object(storytelling,'review',return_value=dict(verdict='needs_review',unsupported_claims=['Unverified claim'],reason='Review needed',scope='AI screen')):
            with self.assertRaisesRegex(ValueError,'source review'):
                ai.prepare(config,lambda *a:'fixture',ROOT,Path(folder))
            generate.assert_called_once()
            self.assertFalse((Path(folder)/'narration.wav').exists())
            self.assertFalse((Path(folder)/'render.json').exists())


if __name__=='__main__':unittest.main()
