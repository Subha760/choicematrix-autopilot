"""Queue reusable animation jobs through the existing durable Reel worker."""
import argparse
import json


def main():
    from autoposter.reels import controller,storytelling
    parser=argparse.ArgumentParser(description='Same-style two-minute Hindi mythology animation pipeline')
    parser.add_argument('action',choices=('status','configure','queue'))
    parser.add_argument('--story',help='Evidence-record story ID; no unrelated story will be substituted')
    parser.add_argument('--brief',help='Creative brief within the selected source evidence')
    parser.add_argument('--style-reference',help='Private PNG visual reference, reused for every future story')
    args=parser.parse_args()
    controller.load_env()
    store=controller.get_store()
    if args.action=='status':
        print(store.status_text());return
    changes=dict(content_profile='mythology_cutout',visual_direction='ai_video_v1',voice='Charon',overlay_mode='emphasis')
    if args.style_reference:
        from .style import install_reference
        changes['style_reference_sha256']=install_reference(store.root,args.style_reference)
    if args.story:
        catalog=storytelling.sources(store.root)
        if args.story not in catalog:
            parser.error('Unknown source record; add reviewed evidence before using this story')
        changes.update(story_id=args.story,brief='An original researched Hindi Hindu mythology story: '+catalog[args.story]['title'])
    if args.brief:
        changes['brief']=args.brief
    store.configure(**changes)
    if args.action=='configure':
        print(store.status_text());return
    job=store.enqueue()
    print(json.dumps({'job_id':job['id'],'status':job['status'],'style':'hindu-cutout-v1'}))


if __name__=='__main__':main()
