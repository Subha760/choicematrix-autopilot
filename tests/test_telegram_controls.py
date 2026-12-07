"""Real Telegram payload shapes, owner authorization and revision-safe controls."""
import copy
import json
import unittest
from unittest.mock import patch

import test_music_video as music_fixtures
import telegram_bot_daemon as daemon
from autoposter import telegram_ui as ui, review

app, SETTINGS, NOW = music_fixtures.app, music_fixtures.SETTINGS, music_fixtures.NOW


class TelegramControlTests(unittest.TestCase):
    setUp = music_fixtures.MusicVideoTests.setUp
    example = music_fixtures.MusicVideoTests.example
    selection = music_fixtures.MusicVideoTests.selection
    movie = music_fixtures.MusicVideoTests.movie

    def message(self, text, reply=None, sender=1234):
        return {"message": {"text": text, "from": {"id": sender},
                            "chat": {"id": sender, "type": "private"},
                            "reply_to_message": {"message_id": reply}}}

    def callback(self, entry, action, sender=1234):
        return {"callback_query": {"id": "query", "data": review.callback(action, entry),
                 "from": {"id": sender}, "message": {"message_id": entry['review_message_id'],
                 "chat": {"id": sender, "type": "private"}}}}

    def test_post_preview_does_not_send_account_caption_duplicates_or_extra_photos(self):
        entry = self.movie("pending")
        with patch.object(app, "telegram", return_value={"message_id": 101}) as api:
            app.send_preview(entry, SETTINGS)
        self.assertEqual([c.args[0] for c in api.call_args_list], ['sendVideo','sendMessage'])
        text = api.call_args.args[1]['text']
        self.assertTrue(text.startswith(entry['captions']['ig']))
        self.assertEqual(text.count('Music:'), 1)
        for label in ('FB caption', 'IG caption', 'THREADS caption', 'revision', 'Publishing format'):
            self.assertNotIn(label, text)
        actions = {b['text'] for row in json.loads(api.call_args.args[1]['reply_markup'])['inline_keyboard'] for b in row}
        self.assertTrue({'Edit caption','Music','Switch theme','Recreate','Status'} <= actions)

    def test_command_menu_registers_for_owner_and_installs_bottom_controls_once(self):
        with patch.object(app, 'telegram', side_effect=[True, True, {'message_id': 88}]) as api:
            ui.install_menu(app)
            ui.install_menu(app)
        self.assertEqual([c.args[0] for c in api.call_args_list], ['setMyCommands','setChatMenuButton','sendMessage'])
        self.assertEqual(json.loads(api.call_args_list[0].args[1]['scope']), {'type':'chat','chat_id':'1234'})
        keyboard = json.loads(api.call_args.args[1]['reply_markup'])
        self.assertTrue(keyboard['is_persistent'])
        for row in keyboard['keyboard']:
            for label in row:
                self.assertNotEqual(ui.normalize_command(label), label)

    def test_unacknowledged_menu_is_not_cached(self):
        with patch.object(app, 'telegram', side_effect=[True, True, {}]):
            with self.assertRaises(RuntimeError):
                ui.install_menu(app)
        self.assertEqual(app.state_store().read('telegram_menu', {}), {})

    def test_reel_menu_upgrade_is_quiet_and_owner_command_is_authorized(self):
        app.state_store().write('telegram_menu', {'version': 1})
        with patch.object(app, 'telegram', side_effect=[True, True]) as api:
            ui.install_menu(app)
        self.assertEqual([c.args[0] for c in api.call_args_list], ['setMyCommands', 'setChatMenuButton'])
        with patch('autoposter.reels.commands.handle', return_value='Reels ready') as handler, \
             patch.object(daemon, 'tg_api') as api:
            daemon.dispatch_update(self.message('/reels', sender=777), {}, SETTINGS, NOW)
            handler.assert_not_called()
            api.assert_not_called()
            daemon.dispatch_update(self.message('🎬 Reels'), {}, SETTINGS, NOW)
        handler.assert_called_once_with('reels')
        self.assertEqual(api.call_args.args[1]['text'], 'Reels ready')

    def test_slash_and_bottom_preview_commands_use_correct_slot(self):
        entry = self.example('pending')
        entry.update(date='2026-10-15_afternoon', slot='afternoon')
        for command in ('/afternoon', '/preview afternoon', '/preview@TestBot afternoon', '☀️ Afternoon post'):
            posts = {entry['date']: copy.deepcopy(entry)}
            with patch.object(app,'send_preview') as preview, patch.object(daemon,'tg_api'):
                daemon.dispatch_update(self.message(command), posts, SETTINGS, NOW)
            preview.assert_called_once()
            self.assertEqual(preview.call_args.args[0]['date'], entry['date'])

    def test_bottom_recreate_and_slash_aliases_call_the_same_action(self):
        for command in ('/recreate_afternoon', '/recreate afternoon', '♻️ Recreate afternoon'):
            with patch.object(daemon,'recreate_and_send_post', return_value=(True,'Done')) as create, patch.object(daemon,'tg_api'):
                daemon.dispatch_update(self.message(command), {}, SETTINGS, NOW)
            self.assertEqual(create.call_args.kwargs['target_key'], '2026-10-15_afternoon')

    def test_caption_button_opens_reply_and_plain_reply_edits_same_revision(self):
        entry = self.movie('pending')
        posts = {entry['date']:entry}
        with patch.object(app,'telegram', return_value={'message_id':505}), patch.object(daemon,'tg_api'):
            daemon.dispatch_update(self.callback(entry,'caption'), posts, SETTINGS, NOW)
        with patch('autoposter.drafts.edit_caption', return_value=(True,'Updated')) as edit, patch.object(daemon,'tg_api'):
            daemon.dispatch_update(self.message('A new caption\nWith another line', 505), posts, SETTINGS, NOW)
        self.assertEqual(edit.call_args.args[2:5], (entry['date'],'post','A new caption\nWith another line'))
        self.assertEqual(app.state_store().read('telegram_prompts',{}), {})

    def test_old_caption_prompt_cannot_edit_a_new_revision(self):
        entry = self.movie('pending')
        with patch.object(app,'telegram', return_value={'message_id':505}):
            ui.edit_prompt(app,entry,SETTINGS,NOW)
        entry['revision'] += 1
        with patch('autoposter.drafts.edit_caption') as edit, patch.object(daemon,'tg_api'):
            daemon.dispatch_update(self.message('Stale edit',505), {entry['date']:entry}, SETTINGS, NOW)
        edit.assert_not_called()

    def test_non_owner_cannot_use_bottom_actions_or_edit_prompt(self):
        entry = self.movie('pending')
        with patch.object(app,'telegram', return_value={'message_id':505}):
            ui.edit_prompt(app,entry,SETTINGS,NOW)
        with patch('autoposter.drafts.edit_caption') as edit, patch.object(daemon,'recreate_and_send_post') as create:
            for update in (self.message('Steal edit',505,777), self.message('♻️ Recreate afternoon',sender=777)):
                daemon.dispatch_update(update,{entry['date']:entry},SETTINGS,NOW)
        edit.assert_not_called()
        create.assert_not_called()

    def test_music_picker_and_ai_choice_use_current_post_without_typing_commands(self):
        entry = self.movie('pending')
        with patch.object(app,'telegram', return_value=True) as api, patch.object(daemon,'tg_api'):
            daemon.dispatch_update(self.callback(entry,'music'),{entry['date']:entry},SETTINGS,NOW)
        self.assertEqual(api.call_args.args[0], 'editMessageReplyMarkup')
        keyboard = json.loads(api.call_args.args[1]['reply_markup'])
        self.assertEqual(keyboard['inline_keyboard'][0][0]['callback_data'], review.callback('musicauto',entry))
        with patch('autoposter.music.change_music',return_value=(True,'Updated')) as change, patch.object(daemon,'tg_api'):
            daemon.dispatch_update(self.callback(entry,'musicauto'),{entry['date']:entry},SETTINGS,NOW)
        self.assertEqual(change.call_args.args[2:4], (entry['date'],'auto'))

    def test_repeated_music_menu_clicks_do_not_send_identical_telegram_edits(self):
        entry = self.movie('pending')
        with patch.object(app,'telegram',return_value=True) as api:
            ui.music_controls(app,entry)
            ui.music_controls(app,entry)
            ui.set_post_controls(app,entry,ui.post_controls(entry,SETTINGS),'main')
            ui.set_post_controls(app,entry,ui.post_controls(entry,SETTINGS),'main')
        self.assertEqual(api.call_count,2)

    def test_health_button_checks_accounts(self):
        with patch.object(daemon,'check_meta_token_health',return_value=(True,'Facebook ready')) as meta, \
             patch('autoposter.health.threads_health',return_value=(True,'Threads paused')) as threads, \
             patch.object(daemon,'tg_api') as api:
            daemon.dispatch_update(self.message('🩺 Health'),{},SETTINGS,NOW)
        meta.assert_called_once_with(force=True)
        threads.assert_called_once_with(app,force=True)
        self.assertIn('Facebook ready',api.call_args.args[1]['text'])

    def test_caption_button_accepts_long_post_caption_and_shortens_threads_only(self):
        from autoposter.drafts import edit_caption
        settings = dict(SETTINGS,platforms=['fb','ig','threads'],paused_platforms=['threads'])
        entry = self.example('pending')
        entry.pop('captions')
        app.prepare_review(entry,settings)
        posts = {entry['date']:entry}
        text = 'A useful long caption. ' * 35
        with patch.object(app,'send_preview'):
            ok,_ = edit_caption(app,posts,entry['date'],'post',text,settings,NOW)
        self.assertTrue(ok)
        self.assertEqual(posts[entry['date']]['captions']['ig'],text.strip())
        self.assertLessEqual(len(posts[entry['date']]['captions']['threads']),500)


if __name__ == '__main__':
    unittest.main()
