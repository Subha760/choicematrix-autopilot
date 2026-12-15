"""Free-only setup, job crash recovery, remote media, publication and cleanup boundaries."""
import copy
import json
import tempfile
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

from autoposter.reels.state import Store, validate
from autoposter.reels import ai, controller, commands, kaggle, kaggle_worker

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = dict(version=1, file='reel.mp4', bytes=4000000, sha256='a'*64,
                width=1080, height=1920, duration=120.0, video_codec='h264', audio_codec='aac')


class FakeKaggle:
    def __init__(self, owner):
        self.owner = owner
    def upload_inputs(self, *args):
        pass
    def inputs_ready(self, *args):
        return True
    def submit(self, *args):
        return 1
    def status(self, *args):
        return 'complete'
    def result(self, *args):
        return copy.deepcopy(MANIFEST), 'https://storage.googleapis.com/private/reel.mp4?signed=value'
    def cleanup(self, job, save):
        assert all(job[p]['status'] == 'published' for p in job['config']['platforms'])
        job['cleanup'] = {'kernel': True, 'dataset': True}
        save(job)


class ReelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name, ROOT)

    def configured(self, **changes):
        return self.store.configure(kaggle_owner='owner', brief='Hindi science explainer',
            free_api_projects_confirmed=True, **changes)

    def prepared(self, *args):
        folder = args[-1]
        folder.mkdir(parents=True)
        (folder/'narration.wav').write_bytes(b'fixture')
        return dict(media_format='video', captions={'ig': 'एक पोस्ट', 'fb': 'एक पोस्ट'})

    def job(self, status='ready', **changes):
        self.configured()
        job = self.store.enqueue()
        job.update(status=status, entry=self.prepared(None, None, None, self.store.directory/'jobs'/job['id']),
                   manifest=copy.deepcopy(MANIFEST), gpu_reserved_at=datetime.now(timezone.utc).isoformat())
        for p in job['config']['platforms']:
            job[p] = {'status': 'not_started'}
        job.update(changes)
        self.store.save(job)
        return job

    def test_disabled_default_never_schedules_or_calls_kaggle(self):
        with patch.object(controller, 'Client') as client:
            controller.tick(self.store)
        client.assert_not_called()
        self.assertEqual(self.store.jobs(), [])
        self.assertFalse(self.store.config()['auto_publish'])

    def test_enable_requires_brief_identity_and_free_project(self):
        for changes in ({'enabled': True}, {'enabled': True, 'brief': 'topic'},
                        {'enabled': True, 'brief': 'topic', 'kaggle_owner': 'owner'}):
            with self.assertRaises(ValueError):
                self.store.configure(**changes)

    def test_online_preflight_checks_platform_access_for_native_and_cutout_video(self):
        for direction in ('ai_video_v1', 'cutout_v1'):
            with self.subTest(direction=direction):
                config = self.configured(visual_direction=direction, content_profile='mythology_cutout',
                                         tts_model='gemini-3.8-flash-lite-tts', voice='Charon')
                models = Mock(ok=True)
                models.json.return_value = {'models': [
                    {'name': 'models/'+config['gemini_model']},
                    {'name': 'models/'+config['tts_model']}]}
                instagram = Mock(ok=True)
                instagram.json.return_value = {'id': 'ig-fixture'}
                facebook = Mock(ok=False)
                with patch.dict('os.environ', {'GEMINI_API_KEY': 'fixture-key',
                        'GROQ_API_KEY': 'fixture-key', 'META_PAGE_TOKEN': 'fixture-token',
                        'IG_USER_ID': 'ig-fixture', 'FB_PAGE_ID': 'fb-fixture'}), \
                     patch.object(controller.requests, 'get', side_effect=[models, instagram, facebook]) as get:
                    checks = controller.preflight(config, online=True, client_factory=FakeKaggle)
                self.assertTrue(checks['ig_account_access'])
                self.assertFalse(checks['fb_account_access'])
                self.assertFalse(all(checks.values()))
                self.assertEqual(get.call_count, 3)

    def test_schedule_one_job_per_week_and_no_catchup_on_wrong_day(self):
        config = self.configured(enabled=True)
        now = datetime(2026, 12, 13, 18, 1, tzinfo=controller.IST)
        slot = controller.weekly_slot(config, now)
        self.assertEqual(slot, '2026-12-13')
        self.assertIsNone(controller.weekly_slot(config, now-timedelta(minutes=2)))
        self.assertIsNone(controller.weekly_slot(config, now+timedelta(days=1)))
        self.assertIsNotNone(self.store.enqueue(slot=slot))
        self.assertIsNone(self.store.enqueue(slot=slot))

    def test_job_freezes_brief_and_track_config(self):
        self.configured()
        job = self.store.enqueue()
        self.store.configure(brief='Changed future topic')
        self.assertEqual(job['config']['brief'], 'Hindi science explainer')

    def test_complete_lifecycle_waits_for_explicit_publish_and_cleans_after_all_confirmations(self):
        self.configured()
        job = self.store.enqueue()
        with patch.object(controller, 'preflight', return_value={'ready': True}):
            controller.advance(self.store, job, FakeKaggle, self.prepared)
        self.assertEqual(job['status'], 'inputs_processing')
        controller.advance(self.store, job, FakeKaggle)
        self.assertEqual(job['status'], 'rendering')
        controller.advance(self.store, job, FakeKaggle)
        self.assertEqual(job['status'], 'ready')
        controller.advance(self.store, job, FakeKaggle)
        self.assertEqual(job['status'], 'ready')
        commands.handle('reel publish '+job['id'], self.store)
        controller.advance(self.store, job, FakeKaggle)
        self.assertEqual(job['status'], 'publishing')
        def confirmed(adapter, entry):
            platform = 'ig' if entry['ig']['status'] != 'published' else 'fb'
            entry[platform].update(status='published', id='12345')
            adapter.publication_checkpoint(entry, platform)
        with patch.object(controller.platforms, 'instagram', side_effect=confirmed), \
             patch.object(controller.platforms, 'facebook', side_effect=confirmed):
            controller.advance(self.store, job, FakeKaggle)
        self.assertEqual(job['status'], 'cleaning')
        controller.advance(self.store, job, FakeKaggle)
        self.assertEqual(job['status'], 'complete')
        self.assertFalse((self.store.directory/'jobs'/job['id']).exists())
        self.assertNotIn('signed=', json.dumps(job))

    def test_ambiguous_publication_is_not_repeated_after_restart(self):
        job = self.job(status='publishing')
        job['ig'] = {'status': 'attempting', 'phase': 'publish_started', 'container': '123'}
        with patch.object(controller.platforms, 'instagram') as publish:
            controller.publish(job, self.store, FakeKaggle('owner'))
        publish.assert_not_called()
        self.assertEqual(job['status'], 'needs_reconciliation')

    def test_interrupted_submission_only_checks_existing_job(self):
        job = self.job(status='submitting')
        client = FakeKaggle('owner')
        client.submit = Mock(side_effect=AssertionError('must not submit again'))
        controller.advance(self.store, job, lambda _: client)
        client.submit.assert_not_called()
        self.assertEqual(job['status'], 'ready')

    def test_candidate_completion_only_requests_review_even_with_auto_publish_enabled(self):
        job=self.job(status='benchmark_rendering',qualification='wan_t2v',review_preview=True,publishable=False)
        job['config']['auto_publish']=True
        client=FakeKaggle('owner');client.result=Mock(side_effect=AssertionError('preview is not a public Reel'))
        with patch.object(controller.platforms,'instagram') as publish:
            controller.advance(self.store,job,lambda _:client)
        self.assertEqual(job['status'],'needs_visual_review')
        client.result.assert_not_called();publish.assert_not_called()

    def test_queued_candidate_is_monitored_without_preparation_or_resubmission(self):
        job=self.job(status='benchmark_rendering',qualification='wan_t2v',review_preview=True,publishable=False)
        client=FakeKaggle('owner');client.status=Mock(return_value='queued');client.submit=Mock()
        prepare=Mock()
        controller.advance(self.store,job,lambda _:client,prepare)
        self.assertEqual(job['status'],'benchmark_rendering')
        self.assertEqual(job['kaggle_status'],'queued')
        client.submit.assert_not_called();prepare.assert_not_called()

    def test_long_kaggle_queue_keeps_polling_existing_job_without_resubmitting(self):
        job = self.job(status='rendering')
        job['gpu_reserved_at'] = (datetime.now(timezone.utc)-timedelta(days=2)).isoformat()
        client = FakeKaggle('owner')
        client.status = Mock(return_value='queued')
        client.submit = Mock(side_effect=AssertionError('must not submit again'))
        controller.advance(self.store, job, lambda _: client)
        self.assertEqual(job['status'], 'rendering')
        self.assertEqual(job['kaggle_status'], 'queued')
        self.assertIn('Waiting for a free Kaggle GPU', job['error'])
        self.assertNotIn('kaggle_started_at', job)
        client.submit.assert_not_called()

    def test_first_running_poll_after_long_queue_starts_its_own_render_clock(self):
        job = self.job(status='rendering', error='Waiting for a free Kaggle GPU; video generation has not started')
        job['gpu_reserved_at'] = (datetime.now(timezone.utc)-timedelta(days=2)).isoformat()
        client = FakeKaggle('owner')
        client.status = Mock(return_value='running')
        controller.advance(self.store, job, lambda _: client)
        self.assertEqual(job['status'], 'rendering')
        self.assertIsNone(job['error'])
        self.assertLess(datetime.now(timezone.utc)-datetime.fromisoformat(job['kaggle_started_at']), timedelta(seconds=5))

    def test_running_job_timeout_still_stops_for_inspection(self):
        job = self.job(status='rendering')
        job['kaggle_started_at'] = (datetime.now(timezone.utc)-timedelta(days=2)).isoformat()
        client = FakeKaggle('owner')
        client.status = Mock(return_value='running')
        controller.advance(self.store, job, lambda _: client)
        self.assertEqual(job['status'], 'needs_attention')

    def test_interrupted_ai_preparation_never_automatically_repeats_generation(self):
        job = self.job(status='preparing')
        prepare = Mock(side_effect=AssertionError('must not generate again'))
        controller.advance(self.store, job, FakeKaggle, prepare)
        prepare.assert_not_called()
        self.assertEqual(job['status'], 'needs_attention')

    def test_schedule_off_stops_unstarted_automatic_publication(self):
        job = self.job(status='publishing')
        job['config']['auto_publish'] = True
        controller.advance(self.store, job, Mock(side_effect=AssertionError('must not connect')))
        self.assertEqual(job['status'], 'ready')

    def test_changed_output_never_publishes(self):
        job = self.job(status='publishing')
        job['manifest']['sha256'] = 'b'*64
        with patch.object(controller.platforms, 'instagram') as publish:
            with self.assertRaises(ValueError):
                controller.publish(job, self.store, FakeKaggle('owner'))
        publish.assert_not_called()

    def test_cleanup_refuses_partial_publication_or_other_notebooks(self):
        job = self.job(status='cleaning')
        client = kaggle.Client.__new__(kaggle.Client)
        client.owner = 'owner'
        client.api = Mock()
        with self.assertRaises(ValueError):
            client.cleanup(job, self.store.save)
        for p in job['config']['platforms']:
            job[p]['status'] = 'published'
        job['kernel'] = 'owner/hindi-reel-free-model-benchmark'
        with self.assertRaises(ValueError):
            client.cleanup(job, self.store.save)
        client.api.kernels_delete.assert_not_called()

    def test_cleanup_deletes_only_exact_app_owned_job_and_is_resumable(self):
        job = self.job(status='cleaning')
        for p in job['config']['platforms']:
            job[p]['status'] = 'published'
        client = kaggle.Client.__new__(kaggle.Client)
        client.owner = 'owner'
        client.api = Mock()
        client.cleanup(job, self.store.save)
        client.cleanup(job, self.store.save)
        client.api.kernels_delete.assert_called_once_with(job['kernel'], no_confirm=True)
        client.api.dataset_delete.assert_called_once_with('owner', 'cm-reel-input-'+job['id'], no_confirm=True)

    def test_remote_manifest_and_url_contracts(self):
        kaggle.check_manifest(MANIFEST)
        for change in ({'duration': 12}, {'bytes': 80*1024*1024}, {'file':'../oops.mp4'}, {'video_codec': 'hevc'}):
            with self.assertRaises(ValueError):
                kaggle.check_manifest(dict(MANIFEST, **change))
        self.assertTrue(kaggle.safe_output_url('https://storage.googleapis.com/bucket/video?signature=123'))
        self.assertTrue(kaggle.safe_output_url('https://www.kaggleusercontent.com/private-output/reel.mp4'))
        for url in ('http://storage.googleapis.com/file', 'https://storage.googleapis.com.attacker.test/a',
                    'https://user:pass@storage.googleapis.com/a', 'https://127.0.0.1/a'):
            self.assertFalse(kaggle.safe_output_url(url))

    def test_output_redirects_stay_on_official_hosts(self):
        first = Mock(status_code=302, headers={'Location':'https://storage.googleapis.com/bucket/reel.mp4'})
        final = Mock(status_code=206)
        with patch.object(kaggle.requests, 'get', side_effect=[first, final]) as get:
            self.assertIs(kaggle.fetch_output('https://www.kaggleusercontent.com/output', {'Range':'bytes=0-0'}), final)
        first.close.assert_called_once()
        self.assertEqual(get.call_args.kwargs['headers'], {'Range':'bytes=0-0'})
        first = Mock(status_code=302, headers={'Location':'https://127.0.0.1/private'})
        with patch.object(kaggle.requests, 'get', return_value=first) as get:
            with self.assertRaises(ValueError):
                kaggle.fetch_output('https://www.kaggleusercontent.com/output')
        self.assertEqual(get.call_count, 1)

    def test_free_gate_prevents_api_call_and_unknown_model_prevents_paid_fallback(self):
        config = self.store.config()
        with patch.object(ai.requests, 'post') as post:
            with self.assertRaises(ValueError):
                ai.generate(config, lambda *a: 'key', 'script')
            config.update(free_api_projects_confirmed=True, gemini_model='expensive-unknown-model')
            with self.assertRaises(ValueError):
                ai.generate(config, lambda *a: 'key', 'script')
        post.assert_not_called()

    def test_kaggle_login_checks_owner_and_converts_expired_auth_to_setup_error(self):
        api = Mock()
        api.get_config_value.return_value = 'different-account'
        fake = SimpleNamespace(KaggleApi=lambda: api)
        with patch.dict(sys.modules, {'kaggle.api.kaggle_api_extended':fake}), \
             patch.dict('os.environ', {'KAGGLE_API_TOKEN':'fixture-only'}):
            with self.assertRaisesRegex(ValueError, 'does not match'):
                kaggle.Client('owner')
            api.authenticate.side_effect = SystemExit(1)
            with self.assertRaisesRegex(ValueError, 'expired'):
                kaggle.Client('owner')

    def test_latest_tts_interactions_transcript_contains_no_spoken_stage_directions(self):
        config = self.configured()
        import base64
        response = Mock(ok=True)
        response.json.return_value = {'steps':[{'type':'model_output','content':[
            {'type':'audio','data':base64.b64encode(b'RIFFfixture').decode()}]}]}
        with patch.object(ai.requests, 'post', return_value=response) as post:
            self.assertEqual(ai.generate(config, lambda *a:'secret', 'हिन्दी कहानी', audio=True), b'RIFFfixture')
        payload = post.call_args.kwargs['json']
        self.assertEqual(payload['input'][0]['content'][0]['text'], 'हिन्दी कहानी')
        self.assertNotIn('secret', json.dumps(payload))
        self.assertFalse(payload['store'])

    def test_subtitles_escape_ass_controls_and_never_contain_music_credits(self):
        words = [{'word':'नमस्ते{\\pos(0,0)}', 'start':0,'end':1}]
        result = kaggle_worker.subtitles(words, 1)
        self.assertNotIn('{', result)
        self.assertNotIn('Music:', result)

    def test_native_workflow_matches_tested_models_and_bounded_decode(self):
        for spec in kaggle_worker.SPECS:
            graph = kaggle_worker.workflow(spec, 'Solar panel workshop', 123, 'scene01')
            self.assertEqual(graph['7']['inputs']['length'], 49)
            self.assertEqual(graph['9']['class_type'], 'VAEDecodeTiled')
            self.assertEqual(graph['8']['inputs']['steps'], 20)
            self.assertEqual(graph['2']['inputs']['device'], 'default')

    def test_worker_cannot_render_on_vm(self):
        with patch.object(kaggle_worker.Path, 'is_dir', return_value=False), \
             patch.object(kaggle_worker.subprocess, 'run') as run:
            with self.assertRaises(RuntimeError):
                kaggle_worker.main()
        run.assert_not_called()

    def test_worker_finds_modern_nested_kaggle_mounts_and_refuses_ambiguous_inputs(self):
        root = Path(self.temp.name)/'input'
        source = root/'datasets/owner/private-slug'
        source.mkdir(parents=True)
        (source/'render.json').write_text('{}')
        self.assertEqual(kaggle_worker.find_inputs(root), source)
        other = root/'legacy-slug'
        other.mkdir()
        (other/'render.json').write_text('{}')
        with self.assertRaises(ValueError):
            kaggle_worker.find_inputs(root)

    def test_private_inputs_whitelist_excludes_keys_and_plan_source(self):
        self.configured()
        job = self.store.enqueue()
        folder = self.store.directory/'fixture'
        folder.mkdir()
        for name in ('render.json','words.json','narration.wav','Hindi.ttf','.env','plan.json'):
            (folder/name).write_bytes(b'fixture')
        (folder/'render.json').write_text('{}')
        client = kaggle.Client.__new__(kaggle.Client)
        client.owner, client.api = 'owner', Mock()
        client.api.dataset_create_new.return_value = SimpleNamespace(error=None)
        client.upload_inputs(job, folder)
        uploaded = {p.name for p in (folder/'upload').iterdir()}
        self.assertEqual(uploaded, {'render.json','words.json','narration.wav','Hindi.ttf','dataset-metadata.json'})
        self.assertFalse(client.api.dataset_create_new.call_args.kwargs['public'])

    def test_vm_controller_has_no_render_subprocess(self):
        import ast
        tree = ast.parse(Path(controller.__file__).read_text())
        imports = [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.assertFalse(any('subprocess' in ast.unparse(n) or 'torch' in ast.unparse(n) for n in imports))

    def test_upload_refuses_unexpected_stale_files(self):
        self.configured()
        job = self.store.enqueue()
        folder = self.store.directory/'fixture'
        (folder/'upload').mkdir(parents=True)
        (folder/'upload/.env').write_text('do not upload')
        client = kaggle.Client.__new__(kaggle.Client)
        client.owner, client.api = 'owner', Mock()
        with self.assertRaises(ValueError):
            client.upload_inputs(job, folder)
        client.api.dataset_create_new.assert_not_called()


if __name__ == '__main__':
    unittest.main()
