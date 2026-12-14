"""Fast owner-command handlers. Telegram only queues work; it never renders or polls Kaggle."""
import re
from .controller import get_store


HELP = ('Reel controls\n/reels — status\n/reel brief <topic and style> — save your brief\n'
        '/reel stories — approved mythology topics\n/reel story <id> — select a mythology story\n'
        '/reel create — queue one Reel\n/reel publish <job-id> — publish a ready Reel\n'
        '/reel engine — select the reusable illustrated animation pipeline\n'
        '/reel schedule on — enable one weekly Reel and automatic publishing\n'
        '/reel schedule off — pause weekly generation and automatic publishing\n'
        'The default schedule is Sunday at 18:00 IST. Music credits appear only in the caption.')


def handle(text, store=None):
    store = store or get_store()
    if text in ('reels', 'reel', 'reel status'):
        return store.status_text() + '\n\n' + HELP
    if text == 'reel engine':
        store.configure(content_profile='mythology_cutout',visual_direction='ai_video_v1',
                        voice='Charon',overlay_mode='emphasis')
        return ('Native AI-video engine selected. Character references guide real moving clips on Kaggle, '
                'assembled into a two-minute Charon Reel. Visual and motion QC are required before publishing.\n'+store.status_text())
    if text == 'reel stories' or text.startswith('reel story '):
        from .storytelling import sources
        catalog = sources(store.root)
        if text == 'reel stories':
            return 'Available evidence records:\n' + '\n'.join(f"{s['id']} — {s['title']}" for s in catalog.values())
        selected = text[len('reel story '):].strip()
        if selected not in catalog:
            raise ValueError('Choose an approved story ID from /reel stories')
        store.configure(content_profile='mythology_cutout', voice='Charon', overlay_mode='emphasis',
                        story_id=selected, brief='An original Hindi mythology explainer: ' + catalog[selected]['title'])
        return 'Story selected. Charon will narrate with per-beat emotion. Use /reel create to prepare it.'
    if text.startswith('reel brief '):
        brief = text[len('reel brief '):].strip()
        if not brief:
            raise ValueError('Provide your topic and video style')
        store.configure(brief=brief, story_id='')
        return 'Reel brief saved. Use /reel create for one video, or /reel schedule on for weekly automatic posting.'
    if text == 'reel create':
        job = store.enqueue()
        return 'Reel queued: ' + job['id'] + '. Use /reels to check progress.'
    match = re.fullmatch(r'reel publish ([a-f0-9]{20})', text)
    if match:
        jobs = [j for j in store.jobs() if j['id'] == match[1]]
        if len(jobs) != 1 or jobs[0]['status'] != 'ready':
            raise ValueError('Choose a ready Reel from /reels')
        store.db.write('publish:' + match[1], {'requested': True})
        return 'Publication queued for Reel ' + match[1] + '.'
    if text in ('reel schedule on', 'reel schedule off'):
        enabled = text.endswith(' on')
        if enabled and store.config().get('visual_direction') in ('cutout_v1','ai_video_v1'):
            from .engine.review import automation_readiness
            readiness=automation_readiness(store)
            if not readiness['ready']:
                raise ValueError('Animation automation stays paused until validation passes: '+', '.join(readiness['missing']))
        store.configure(enabled=enabled, auto_publish=enabled)
        return ('Weekly Reel generation and automatic publishing enabled.' if enabled else
                'Weekly generation and automatic publishing paused. Current Kaggle jobs may finish rendering.')
    return HELP
