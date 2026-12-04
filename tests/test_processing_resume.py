import unittest
from unittest.mock import patch
import test_music_video as fixtures

app,SETTINGS,NOW=fixtures.app,fixtures.SETTINGS,fixtures.NOW

class ProcessingResumeTests(unittest.TestCase):
    setUp=fixtures.MusicVideoTests.setUp
    example=fixtures.MusicVideoTests.example
    selection=fixtures.MusicVideoTests.selection
    movie=fixtures.MusicVideoTests.movie

    def test_paused_threads_cannot_stop_instagram_processing_or_duplicate_upload(self):
        entry=self.movie()
        settings=dict(SETTINGS,platforms=['fb','ig','threads'],paused_platforms=['threads'])
        entry['captions']['threads']=entry['caption'][:500]
        app.prepare_review(entry,settings)
        entry['approval_hash']=app.approval_digest(entry)
        posts={entry['date']:entry}
        app.write_json(app.STATE,posts)
        replies=[{'id':'container'},{'status_code':'IN_PROGRESS'},{'status_code':'FINISHED'},{'id':'published-reel'}]
        with patch.object(app,'check_image_ready',return_value=True),patch.object(app,'check_video_ready',return_value=True), \
             patch.object(app,'fb_publish',side_effect=lambda e:e['fb'].update(status='published',id='fb1')), \
             patch.object(app,'meta_request',side_effect=replies) as request,patch.object(app,'threads_publish') as threads,patch.object(app,'safe_notify'):
            app.process_publications(posts,settings,NOW)
            self.assertEqual(entry['status'],'publishing')
            self.assertEqual(entry['ig']['status'],'awaiting_media')
            entry['status']='needs_attention'  # Recover drafts stranded by the old worker.
            app.write_json(app.STATE,posts)
            app.process_publications(posts,settings,NOW)
            app.process_publications(posts,settings,NOW)
        self.assertEqual(entry['ig']['id'],'published-reel')
        self.assertEqual(sum(c.args[0]=='POST' and c.args[1].endswith('/media') for c in request.call_args_list),1)
        self.assertEqual(sum(c.args[0]=='POST' and c.args[1].endswith('/media_publish') for c in request.call_args_list),1)
        threads.assert_not_called()

if __name__=='__main__':unittest.main()
