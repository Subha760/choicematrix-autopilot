"""Recovery and read-only rollout checks for the automated music worker."""
import copy
import json
import unittest
from unittest.mock import patch

import test_autopilot as fixtures
from autoposter.runtime import cycle, preflight

app, SETTINGS, NOW = fixtures.app, fixtures.SETTINGS, fixtures.NOW


class DeploymentReliabilityTests(unittest.TestCase):
    setUp = fixtures.WorkflowTests.setUp
    example = fixtures.WorkflowTests.example

    def settings(self, **overrides):
        settings = dict(SETTINGS, slots={"afternoon": {"publish_time_ist": "19:00"}})
        settings.update(overrides)
        (app.ROOT / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        return settings

    def test_worker_resumes_prepared_post_instead_of_regenerating_it(self):
        self.settings()
        entry = self.example("pending")
        entry.update(date="2026-10-15_afternoon", slot="afternoon", status="preparing_media")
        app.write_json(app.STATE, {entry["date"]: entry})
        with patch.object(app, "create_post") as create, patch.object(app, "persist_media"), \
             patch.object(app, "send_preview") as preview, patch.object(app, "process_publications") as publish:
            posts = cycle(app, "draft_now", NOW)
        create.assert_not_called()
        publish.assert_not_called()
        preview.assert_called_once()
        self.assertEqual(posts[entry["date"]]["revision"], 1)

    def test_backoff_prevents_repeated_media_work(self):
        self.settings()
        entry = self.example("preparing_media")
        entry.update(date="2026-10-15_afternoon", slot="afternoon")
        app.write_json(app.STATE, {entry["date"]: entry})
        with patch.object(app, "resume_post", side_effect=RuntimeError("audio unavailable")) as resume, \
             patch.object(app, "safe_notify"):
            cycle(app, "draft_now", NOW)
            cycle(app, "draft_now", NOW)
        self.assertEqual(resume.call_count, 1)

    def test_paused_threads_does_not_require_credentials_for_deployment(self):
        self.settings(platforms=["fb", "ig", "threads"], paused_platforms=["threads"])
        with patch.object(app, "get_browser_executable", return_value="chromium"):
            checks = preflight(app)
        self.assertTrue(checks["threads_paused"])
        self.assertNotIn("threads_credentials", checks)

    def test_online_preflight_checks_exact_accounts_without_publishing(self):
        self.settings()
        with patch.object(app, "get_browser_executable", return_value="chromium"), \
             patch.object(app, "meta_request", side_effect=[{"id": "page"}, {"id": "wrong-account"}]) as request:
            checks = preflight(app, online=True)
        self.assertTrue(checks["fb_account"])
        self.assertFalse(checks["ig_account"])
        self.assertEqual([call.args[0] for call in request.call_args_list], ["GET", "GET"])


if __name__ == "__main__":
    unittest.main()
