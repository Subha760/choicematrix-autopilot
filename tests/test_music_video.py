import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import unittest
from unittest.mock import Mock, patch
import wave

import test_autopilot as fixtures
import telegram_bot_daemon as daemon
from autoposter import music, video, platforms, review
from PIL import Image

app, SETTINGS, NOW = fixtures.app, fixtures.SETTINGS, fixtures.NOW
SOURCE_ROOT = Path(__file__).resolve().parents[1]
VIDEO_SETTINGS = dict(SETTINGS, music={"enabled": True, "mode": "video", "slide_seconds": 7})


class MusicVideoTests(unittest.TestCase):
    example = fixtures.WorkflowTests.example

    def setUp(self):
        fixtures.WorkflowTests.setUp(self)
        shutil.copyfile(SOURCE_ROOT / "music_catalog.json", app.ROOT / "music_catalog.json")

    def selection(self, category="Technology", posts=None):
        entry = self.example("pending")
        entry.update(category=category, title="A useful idea", caption="Useful context")
        return music.select_music(app.ROOT, entry, posts or {}, VIDEO_SETTINGS)

    def movie(self, status="approved"):
        entry = self.example(status)
        entry["music"] = self.selection()
        entry["music"]["attachment_status"] = "embedded"
        path = app.ROOT / "docs/posts/clip.mp4"
        path.write_bytes(b"\x00\x00\x00\x18ftypisom" + b"test video bytes")
        entry["media_format"] = "video"
        entry["video"] = {"path": "posts/clip.mp4", "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                          "attribution_embedded": True, "duration_seconds": 48}
        app.prepare_review(entry, SETTINGS)
        entry["preview_hash"] = app.approval_digest(entry)
        if status == "approved":
            entry["approval_hash"] = app.approval_digest(entry)
        app.write_json(app.STATE, {entry["date"]: entry})
        return entry

    def test_disabled_music_leaves_legacy_posts_unchanged(self):
        entry = self.example()
        before = app.approval_digest(entry)
        self.assertIsNone(music.select_music(app.ROOT, entry, {}, SETTINGS))
        music.prepare_media(app, entry, {}, SETTINGS)
        self.assertEqual(before, app.approval_digest(entry))

    def test_music_matches_the_primary_category(self):
        cases = {"Technology": "shiny-tech", "Science & Nature": "dreams-become-real",
                 "Productivity": "dreams-become-real", "Health": "dreams-become-real"}
        for category, expected in cases.items():
            self.assertEqual(self.selection(category)["track"]["id"], expected)

    def test_regional_instrumental_requires_matching_post_context(self):
        entry = self.example("pending")
        entry.update(category="Culture", title="Hanoi celebrates local crafts", caption="A craft festival")
        self.assertNotEqual(music.select_music(app.ROOT, entry, {}, VIDEO_SETTINGS)["track"]["id"], "dhaka")
        entry["title"] = "Kolkata celebrates Bengal crafts"
        self.assertEqual(music.select_music(app.ROOT, entry, {}, VIDEO_SETTINGS)["track"]["id"], "dhaka")

    def test_encoded_download_paths_cannot_escape_the_music_endpoint(self):
        for url in ("https://incompetech.com/music/royalty-free/mp3-royaltyfree/%2e%2e/other.mp3",
                    "https://incompetech.com:9999/music/royalty-free/mp3-royaltyfree/Carefree.mp3"):
            self.assertFalse(video.allowed_audio_url(url))

    def test_creative_music_avoids_recent_repeat_when_an_alternative_exists(self):
        previous = self.selection("Creativity")
        posts = {"2026-10-14": {"music": previous}}
        current = self.selection("Creativity", posts)
        self.assertNotEqual(previous["track"]["id"], current["track"]["id"])

    def test_selection_is_deterministic_and_instrumental_metadata_is_known(self):
        self.assertEqual(self.selection(), self.selection())
        for track in music.load_catalog(app.ROOT):
            self.assertEqual(track["artist"], "Kevin MacLeod")
            self.assertEqual(track["license"], "CC BY 4.0")
            self.assertTrue(track["audio_url"].startswith("https://incompetech.com/"))

    def test_sensitive_topics_choose_silence(self):
        for title in ("A memorial after a tragedy", "শোক ও স্মৃতি", "निधन पर श्रद्धांजलि"):
            entry = self.example("pending")
            entry["title"] = title
            self.assertEqual(music.select_music(app.ROOT, entry, {}, VIDEO_SETTINGS)["mode"], "none")

    def test_invalid_catalog_fails_without_selecting_random_music(self):
        path = app.ROOT / "music_catalog.json"
        data = json.loads(path.read_text())
        data["tracks"].append(copy.deepcopy(data["tracks"][0]))
        path.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            self.selection()

    def test_music_download_cannot_use_an_unapproved_host(self):
        track = self.selection()["track"]
        track["audio_url"] = "https://example.com/music.mp3"
        with patch.object(app.requests, "get") as request:
            with self.assertRaises(ValueError):
                video.audio_file(app, track)
        request.assert_not_called()

    def test_download_redirect_is_not_followed(self):
        response = Mock(status_code=302)
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        with patch.object(app.requests, "get", return_value=response) as request:
            with self.assertRaises(RuntimeError):
                video.audio_file(app, self.selection()["track"])
        self.assertFalse(request.call_args.kwargs["allow_redirects"])

    def test_video_tampering_blocks_publication(self):
        entry = self.movie()
        self.assertTrue(app.eligible_for_publication(entry, SETTINGS, NOW))
        (app.ROOT / "docs/posts/clip.mp4").write_bytes(b"changed")
        self.assertFalse(app.eligible_for_publication(entry, SETTINGS, NOW))

    def test_music_change_invalidates_existing_approval(self):
        entry = self.movie()
        entry["music"]["track"]["id"] = "carefree"
        self.assertFalse(app.eligible_for_publication(entry, SETTINGS, NOW))

    def test_missing_video_or_description_credit_cannot_be_approved(self):
        entry = self.movie("pending")
        entry["captions"]["ig"] = "Missing attribution"
        with self.assertRaises(ValueError):
            review.verify_video(app.ROOT, entry)
        app.prepare_review(entry, SETTINGS)
        (app.ROOT / "docs/posts/clip.mp4").unlink()
        with self.assertRaises(FileNotFoundError):
            app.prepare_review(entry, SETTINGS)

    def test_failed_video_delivery_never_sends_approval_buttons(self):
        entry = self.movie("pending")
        with patch.object(app, "telegram", return_value={}) as api:
            with self.assertRaises(RuntimeError):
                app.send_preview(entry, SETTINGS)
        self.assertEqual([c.args[0] for c in api.call_args_list], ["sendVideo"])
        self.assertFalse(entry["preview_delivered"])

    def test_complete_video_is_reviewed_before_images_and_buttons(self):
        entry = self.movie("pending")
        with patch.object(app, "telegram", return_value={"message_id": 3}) as api:
            app.send_preview(entry, SETTINGS)
        self.assertEqual([c.args[0] for c in api.call_args_list], ["sendVideo", "sendPhoto", "sendMessage", "sendMessage", "sendMessage"])
        text = api.call_args.args[1]["text"]
        self.assertIn("soundtrack", text)
        self.assertIn("Shiny Tech", text)
        self.assertIn("Instagram Reel", text)
        self.assertTrue(entry["preview_delivered"])

    def test_unavailable_public_video_prevents_any_reservation(self):
        entry = self.movie()
        with patch.object(app, "check_image_ready", return_value=True), patch.object(app, "check_video_ready", return_value=False), \
             patch.object(app, "durable_reserve") as reserve:
            app.process_publications({entry["date"]: entry}, SETTINGS, NOW)
        reserve.assert_not_called()

    def test_instagram_video_uses_reels_endpoint_without_carousel_children(self):
        entry = self.movie()
        with patch.object(app, "publication_checkpoint"), patch.object(app, "public_url", return_value="https://example.com/video.mp4"), \
             patch.object(app, "meta_request", side_effect=[{"id": "container"}, {"status_code": "FINISHED"}, {"id": "reel"}]) as request:
            platforms.instagram(app, entry)
        payload = request.call_args_list[0].args[3]
        self.assertEqual(payload["media_type"], "REELS")
        self.assertIn("video_url", payload)
        self.assertNotIn("children", payload)
        self.assertEqual(entry["ig"]["id"], "reel")

    def test_facebook_video_wait_resumes_without_duplicate_upload(self):
        entry = self.movie()
        replies = [{"id": "fb-video"}, {"status": {"video_status": "processing"}}, {"status": {"video_status": "ready"}}]
        with patch.object(app, "publication_checkpoint"), patch.object(app, "public_url", return_value="https://example.com/video.mp4"), \
             patch.object(app, "meta_request", side_effect=replies) as request:
            platforms.facebook(app, entry)
            self.assertEqual(entry["fb"]["status"], "awaiting_media")
            platforms.facebook(app, entry)
        self.assertEqual(sum(c.args[0] == "POST" for c in request.call_args_list), 1)
        self.assertEqual(request.call_args_list[0].args[1], "page/videos")
        self.assertEqual(entry["fb"]["id"], "fb-video")

    def test_threads_video_payload(self):
        entry = self.movie()
        entry["captions"]["threads"] = entry["caption"][:500]
        with patch.object(app, "getenv", return_value="fake"), patch.object(app, "publication_checkpoint"), \
             patch.object(app, "public_url", return_value="https://example.com/video.mp4"), \
             patch.object(app, "threads_request", side_effect=[{"id": "container"}, {"status": "FINISHED"}, {"id": "video"}]) as request:
            platforms.threads(app, entry)
        self.assertEqual(request.call_args_list[0].args[3]["media_type"], "VIDEO")
        self.assertEqual(entry["threads"]["id"], "video")

    def test_paused_threads_stays_blocked_for_a_music_video(self):
        entry = self.movie()
        settings = dict(SETTINGS, platforms=["fb", "ig", "threads"], paused_platforms=["threads"])
        entry["captions"]["threads"] = entry["caption"][:500]
        app.prepare_review(entry, settings)
        entry["approval_hash"] = app.approval_digest(entry)
        posts = {entry["date"]: entry}
        app.write_json(app.STATE, posts)
        def publish(name, identifier):
            return lambda e: e[name].update(status="published", id=identifier)
        with patch.object(app, "check_image_ready", return_value=True), patch.object(app, "check_video_ready", return_value=True), \
             patch.object(app, "fb_publish", side_effect=publish("fb", "fb-video")), \
             patch.object(app, "ig_publish", side_effect=publish("ig", "ig-video")), \
             patch.object(app, "threads_publish") as threads, patch.object(app, "safe_notify"):
            app.process_publications(posts, settings, NOW)
        threads.assert_not_called()
        self.assertEqual(entry["threads"]["status"], "blocked")
        self.assertEqual(entry["fb"]["id"], "fb-video")
        with app.state_store().connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM attempts WHERE platform='threads'").fetchone()[0], 0)

    def test_stale_or_unauthorized_music_reply_cannot_change_a_post(self):
        entry = self.movie("pending")
        for sender, reply in ((777, 91), (1234, 1), (1234, None)):
            update = {"message": {"from": {"id": sender}, "chat": {"id": sender, "type": "private"},
                "text": "/music none", "reply_to_message": {"message_id": reply}}}
            with patch.object(daemon, "tg_api"), patch("autoposter.music.change_music") as change:
                daemon.dispatch_update(update, {entry["date"]: entry}, SETTINGS, NOW)
            change.assert_not_called()

    def test_music_cannot_erase_started_publication(self):
        entry = self.movie()
        entry["fb"]["status"] = "ambiguous"
        before = copy.deepcopy(entry)
        ok, _ = music.change_music(app, {entry["date"]: entry}, entry["date"], "none", VIDEO_SETTINGS, NOW)
        self.assertFalse(ok)
        self.assertEqual(entry, before)

    def test_renderer_failure_revokes_previous_approval(self):
        entry = self.movie()
        posts = {entry["date"]: entry}
        with patch("autoposter.video.render", side_effect=RuntimeError("encoder failed")):
            with self.assertRaises(RuntimeError):
                music.change_music(app, posts, entry["date"], "carefree", VIDEO_SETTINGS, NOW)
        saved = app.read_json(app.STATE, {})[entry["date"]]
        self.assertIsNone(saved["approval_hash"])
        self.assertEqual(saved["status"], "needs_review")

    def test_real_ffmpeg_render_contains_audio_without_credit_frames_or_artwork_changes(self):
        self.assertTrue(video.tools_available(), "FFmpeg/FFprobe are required for video tests")
        entry = self.example("pending")
        Image.new("RGB", (360, 450), (35, 100, 130)).save(app.ROOT / "docs" / entry["image"], "JPEG")
        entry["music"] = self.selection()
        original = (app.ROOT / "docs" / entry["image"]).read_bytes()
        audio = app.STATE.parent / "test.wav"
        audio.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(audio), "wb") as stream:
            stream.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            stream.writeframes(b"\0\0" * 48000)
        result = video.render(app, entry, VIDEO_SETTINGS, audio_path=audio, dimensions=(180, 320), slide_seconds=0.5)
        metadata = video.probe(app.ROOT / "docs" / result["path"])
        self.assertEqual(result["attribution_location"], "description")
        self.assertAlmostEqual(float(metadata["format"]["duration"]), 0.5, delta=0.15)
        self.assertEqual(original, (app.ROOT / "docs" / entry["image"]).read_bytes())
        self.assertEqual({s["codec_name"] for s in metadata["streams"]}, {"h264", "aac"})
        entry["video"] = result
        self.assertEqual(video.local_manifest(app.ROOT, entry)["sha256"], result["sha256"])

    def test_description_credits_survive_caption_edits_track_changes_and_removal(self):
        entry = self.movie("pending")
        credit = music.description_credit(entry)
        for platform in entry["captions"]:
            self.assertTrue(entry["captions"][platform].endswith(credit))
        app.prepare_review(entry, SETTINGS)
        self.assertEqual(entry["captions"]["ig"].count("Music: Shiny Tech"), 1)
        entry["captions"]["ig"] = "Owner edited this caption"
        app.prepare_review(entry, SETTINGS)
        self.assertTrue(entry["captions"]["ig"].startswith("Owner edited this caption\n\nMusic:"))
        entry["music"]["track"] = next(t for t in music.load_catalog(app.ROOT) if t["id"] == "carefree")
        app.prepare_review(entry, SETTINGS)
        self.assertNotIn("Shiny Tech", entry["captions"]["ig"])
        self.assertIn("Music: Carefree", entry["captions"]["ig"])
        entry["music"] = music.no_music()
        app.prepare_review(entry, SETTINGS)
        self.assertEqual(entry["captions"]["ig"], "Owner edited this caption")

    def test_threads_reserves_space_for_complete_license_and_source(self):
        entry = self.movie("pending")
        entry["captions"]["threads"] = "A" * 500
        app.prepare_review(entry, dict(SETTINGS, platforms=["fb", "ig", "threads"]))
        text = entry["captions"]["threads"]
        self.assertLessEqual(len(text), 500)
        self.assertIn("https://creativecommons.org/licenses/by/4.0/", text)
        self.assertIn(entry["music"]["track"]["source_url"], text)
        self.assertIn("Excerpt, volume adjusted and faded.", text)

    def test_ai_selection_uses_existing_provider_fallback_and_rejects_invented_tracks(self):
        entry = self.example("pending")
        entry["category"] = "Technology"
        settings = dict(VIDEO_SETTINGS, music=dict(VIDEO_SETTINGS["music"], selection="ai"))
        bad = Mock(status_code=200)
        bad.json.return_value = {"candidates": [{"content": {"parts": [{"text": json.dumps(
            {"track_id": "unlicensed-hit-song", "reason": "Trending"})}]}}]}
        good = Mock(status_code=200)
        good.json.return_value = {"choices": [{"message": {"content": json.dumps(
            {"track_id": "shiny-tech", "reason": "Electronic texture suits this technology topic."})}}], "usage": {"total_tokens": 45}}
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fake", "GROQ_API_KEY": "fake", "AI_PROVIDER_ORDER": "gemini,groq"}), \
             patch("autoposter.content.requests.post", side_effect=[bad, bad, good]) as request, \
             patch("autoposter.content.time.sleep"):
            selected = music.select_music(app.ROOT, entry, {}, settings, app=app)
        self.assertEqual(selected["track"]["id"], "shiny-tech")
        self.assertTrue(selected["reason"].startswith("AI selected:"))
        self.assertEqual(request.call_count, 3)
        self.assertIn("api.groq.com", request.call_args.args[0])
        with app.state_store().connect() as db:
            rows = db.execute("SELECT detail FROM events WHERE kind='ai_usage'").fetchall()
        self.assertTrue(any('music_selection' in row[0] for row in rows))

    def test_ai_cannot_invent_download_urls_or_override_catalog(self):
        tracks = music.load_catalog(app.ROOT)
        invalid = {"track_id": "shiny-tech", "reason": "Fits the post", "audio_url": "https://example.com/song.mp3"}
        def generate(prompt, slot, getenv, validator, record, **options):
            return validator(invalid)
        with patch("autoposter.content.generate", side_effect=generate):
            with self.assertRaises(ValueError):
                music.ai_choice(app, self.example("pending"), {}, tracks)

    def test_ai_failure_stops_draft_instead_of_silently_choosing_random_music(self):
        settings = dict(VIDEO_SETTINGS, music=dict(VIDEO_SETTINGS["music"], selection="ai"))
        with self.assertRaises(RuntimeError):
            music.select_music(app.ROOT, self.example("pending"), {}, settings, app=app)

    def test_automatic_mode_authorizes_complete_preview_without_owner_click(self):
        entry = self.movie("pending")
        settings = dict(SETTINGS, approval_required=False)
        clock = Mock(wraps=app.datetime)
        clock.now.return_value = NOW
        with patch.object(app, "datetime", clock), patch.object(app, "telegram", return_value={"message_id": 123}):
            app.send_preview(entry, settings)
        self.assertEqual(entry["status"], "approved")
        self.assertEqual(entry["approval_mode"], "automatic")
        self.assertTrue(app.eligible_for_publication(entry, settings, NOW))
        self.assertFalse(app.eligible_for_publication(entry, SETTINGS, NOW))
        entry["captions"]["ig"] += "changed"
        self.assertFalse(app.eligible_for_publication(entry, settings, NOW))

    def test_automatic_mode_still_requires_successful_media_delivery(self):
        entry = self.movie("pending")
        with patch.object(app, "telegram", return_value={}):
            with self.assertRaises(RuntimeError):
                app.send_preview(entry, dict(SETTINGS, approval_required=False))
        self.assertFalse(entry["preview_delivered"])
        self.assertFalse(entry["approval_hash"])

    def test_automatic_mode_cannot_skip_exact_description_delivery(self):
        entry = self.movie("pending")
        with patch.object(app, "telegram", side_effect=[{"message_id": 1}, {"message_id": 2}, {}]):
            with self.assertRaises(RuntimeError):
                app.send_preview(entry, dict(SETTINGS, approval_required=False))
        self.assertFalse(entry["preview_delivered"])
        self.assertFalse(entry["approval_hash"])

    def test_automatic_video_publishes_once_at_schedule_and_can_be_rejected(self):
        entry = self.movie("pending")
        settings = dict(SETTINGS, approval_required=False)
        clock = Mock(wraps=app.datetime)
        clock.now.return_value = NOW
        with patch.object(app, "datetime", clock), patch.object(app, "telegram", return_value={"message_id": 123}):
            app.send_preview(entry, settings)
        posts = {entry["date"]: entry}
        app.write_json(app.STATE, posts)
        def publish(name):
            return lambda e: e[name].update(status="published", id=name + "-video")
        with patch.object(app, "check_image_ready", return_value=True), patch.object(app, "check_video_ready", return_value=True), \
             patch.object(app, "fb_publish", side_effect=publish("fb")) as fb, \
             patch.object(app, "ig_publish", side_effect=publish("ig")) as ig, patch.object(app, "safe_notify"):
            app.process_publications(posts, settings, NOW.replace(hour=18))
            fb.assert_not_called()
            app.process_publications(posts, settings, NOW)
            app.process_publications(posts, settings, NOW)
            self.assertEqual(fb.call_count, 1)
            self.assertEqual(ig.call_count, 1)
        entry = self.movie("pending")
        with patch.object(app, "datetime", clock), patch.object(app, "telegram", return_value={"message_id": 125}):
            app.send_preview(entry, settings)
        posts = {entry["date"]: entry}
        ok, _ = daemon.reject_pending_post(posts, target_key=entry["date"])
        self.assertTrue(ok)
        self.assertFalse(app.eligible_for_publication(entry, settings, NOW))

    def test_render_retry_keeps_generated_copy_artwork_and_paid_ai_track_selection(self):
        entry = self.movie("pending")
        result = copy.deepcopy(entry["video"])
        chosen = self.selection()
        content = {key: entry.get(key) for key in ("title", "subtitle", "caption", "category", "content_type", "source")}
        posts = {}
        with patch.object(app, "generated_content", return_value=content) as generate, \
             patch.object(app, "image_art", return_value=entry["image"]) as artwork, \
             patch("autoposter.music.select_music", return_value=chosen) as select, \
             patch("autoposter.video.render", side_effect=[RuntimeError("download unavailable"), result]) as render, \
             patch.object(app, "persist_media"), patch.object(app, "send_preview"):
            with self.assertRaises(RuntimeError):
                app.create_post(entry["date"], VIDEO_SETTINGS, posts)
            saved = app.read_json(app.STATE, {})
            unfinished = saved[entry["date"]]
            self.assertEqual(unfinished["status"], "preparing_media")
            self.assertEqual(unfinished["music"], chosen)
            self.assertIsNone(unfinished["approval_hash"])
            app.resume_post(unfinished, saved, VIDEO_SETTINGS)
        self.assertEqual(generate.call_count, 1)
        self.assertEqual(artwork.call_count, 1)
        self.assertEqual(select.call_count, 1)
        self.assertEqual(render.call_count, 2)
        self.assertEqual(unfinished["revision"], 1)

    def test_failed_preview_retry_reuses_finished_video(self):
        entry = self.movie("preview_failed")
        with patch("autoposter.video.render") as render, patch("autoposter.music.select_music") as select, \
             patch.object(app, "persist_media"), patch.object(app, "send_preview"):
            app.resume_post(entry, {entry["date"]: entry}, VIDEO_SETTINGS)
        render.assert_not_called()
        select.assert_not_called()

    def test_resuming_cannot_replay_rejected_or_started_posts(self):
        entry = self.movie("rejected")
        with self.assertRaises(ValueError):
            app.resume_post(entry, {entry["date"]: entry}, VIDEO_SETTINGS)
        entry["status"] = "preparing_media"
        entry["fb"]["status"] = "ambiguous"
        with self.assertRaises(ValueError):
            app.resume_post(entry, {entry["date"]: entry}, VIDEO_SETTINGS)

    def test_resume_rejects_changed_saved_artwork(self):
        entry = self.movie("preparing_media")
        (app.ROOT / "docs" / entry["image"]).write_bytes(b"changed artwork")
        with patch("autoposter.video.render") as render:
            with self.assertRaises(ValueError):
                app.resume_post(entry, {entry["date"]: entry}, VIDEO_SETTINGS)
        render.assert_not_called()

    def test_automatic_preview_shows_stop_controls_without_an_approval_step(self):
        entry = self.movie("pending")
        clock = Mock(wraps=app.datetime)
        clock.now.return_value = NOW
        with patch.object(app, "datetime", clock), patch.object(app, "telegram", return_value={"message_id": 123}) as api:
            app.send_preview(entry, dict(SETTINGS, approval_required=False))
        keyboard = json.loads(api.call_args.args[1]["reply_markup"])
        buttons = [button["text"] for row in keyboard["inline_keyboard"] for button in row]
        self.assertNotIn("Approve", buttons)
        self.assertIn("Reject", buttons)


if __name__ == "__main__":
    unittest.main()
