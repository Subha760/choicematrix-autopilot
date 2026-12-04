from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from io import BytesIO
import json
import unittest
from unittest.mock import patch
from xml.sax.saxutils import escape
import test_autopilot as fixtures
from autoposter.errors import FreshFeedUnavailable
from autoposter.runtime import cycle

app, SETTINGS, NOW = fixtures.app, fixtures.SETTINGS, fixtures.NOW

class LatestFeedTests(unittest.TestCase):
    setUp=fixtures.WorkflowTests.setUp

    def rss(self, rows):
        now=datetime.now(timezone.utc)
        return ('<rss><channel>'+''.join('<item><title>'+escape(title)+' - Source</title><link>https://example.com/'+str(index)+'</link><pubDate>'+format_datetime(now-timedelta(hours=age))+'</pubDate></item>' for index,(title,age) in enumerate(rows))+'</channel></rss>').encode()

    def test_newest_story_wins_across_unsorted_channels_and_revisions(self):
        first=self.rss([('An older eligible technology story',5),('Another older technology headline',3)])
        second=self.rss([('The newest eligible story in another channel',0.2),('Much older eligible topic headline',10)])
        for revision in (1,2,5):
            with patch('urllib.request.urlopen',side_effect=[BytesIO(first),BytesIO(second)]) as request:
                selected=app.fetch_web_feed_topic('2026-12-04',revision=revision,weekday_idx=0)
            self.assertEqual(selected['headline'],'The newest eligible story in another channel')
            self.assertEqual(request.call_count,2)

    def test_future_old_and_repeated_headlines_are_excluded(self):
        rss=self.rss([('Tomorrow headline cannot count as fresh',-1),('Outdated article must never be selected',25),
                      ('Previously used science source headline',0.1),('A fresh different eligible story about art',1)])
        with patch('urllib.request.urlopen',side_effect=lambda *args,**kw:BytesIO(rss)):
            selected=app.fetch_web_feed_topic('2026-12-04',recent_titles=['Previously used science source headline'],weekday_idx=0)
        self.assertEqual(selected['headline'],'A fresh different eligible story about art')

    def test_no_live_story_does_not_silently_fall_back_to_old_calendar(self):
        with patch.object(app,'fetch_web_feed_topic',return_value=None),patch.object(app,'read_json') as calendar:
            with self.assertRaises(FreshFeedUnavailable):app.choose_topic('2026-12-04',use_web=True)
        calendar.assert_not_called()

    def test_recreate_refreshes_the_current_day_instead_of_shifting_to_old_theme(self):
        with patch.object(app,'fetch_web_feed_topic',return_value=None) as fetch:
            with self.assertRaises(FreshFeedUnavailable):app.choose_topic('2026-12-04',revision=4,use_web=True)
        self.assertEqual(fetch.call_args.kwargs['weekday_idx'],4)

    def settings(self):
        settings=dict(SETTINGS,use_live_web_feed=True,feed_generation_lead_minutes=30,
                      slots={'afternoon':{'publish_time_ist':'14:00'},'evening':{'publish_time_ist':'20:00'}})
        (app.ROOT/'settings.json').write_text(json.dumps(settings))
        return settings

    def test_each_slot_fetches_close_to_its_own_publish_time(self):
        self.settings()
        with patch.object(app,'create_post') as create,patch.object(app,'process_publications'):
            cycle(app,'auto',NOW.replace(hour=9,minute=0));create.assert_not_called()
            cycle(app,'auto',NOW.replace(hour=13,minute=30))
            self.assertEqual([call.kwargs['slot'] for call in create.call_args_list],['afternoon'])

    def test_no_fresh_story_keeps_retrying_after_six_checks_with_backoff(self):
        self.settings()
        key='2026-10-15_afternoon'
        app.write_json(app.GEN_ERRORS,{key:{'count':6,'kind':'fresh_feed','next_after':NOW.replace(hour=19).isoformat()}})
        with patch.object(app,'create_post',side_effect=FreshFeedUnavailable('Wait for feed')) as create,patch.object(app,'safe_notify'):
            cycle(app,'draft_now',NOW)
            cycle(app,'draft_now',NOW)
        self.assertEqual(create.call_count,2) # One attempt per slot, no immediate repeat.
        self.assertEqual(app.read_json(app.GEN_ERRORS,{})[key]['count'],6)

if __name__=='__main__':unittest.main()
