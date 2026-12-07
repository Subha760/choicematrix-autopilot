"""Small VM controller. Video generation/assembly runs only in the private Kaggle batch."""
import argparse
import json
import os
import time
from autoposter.reels.controller import load_env, get_store, preflight, tick
from autoposter.reels.commands import handle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--daemon', action='store_true')
    parser.add_argument('--tick', action='store_true')
    parser.add_argument('--preflight', action='store_true')
    parser.add_argument('--online', action='store_true')
    parser.add_argument('--configure', help='JSON object with configuration changes (never credentials)')
    parser.add_argument('--command', help='Owner command, e.g. "reels" or "reel create"')
    parser.add_argument('--list-stories', action='store_true', help='List available mythology evidence records')
    args = parser.parse_args()
    os.umask(0o077)
    load_env()
    store = get_store()
    if args.configure:
        store.configure(**json.loads(args.configure))
    if args.list_stories:
        print(handle('reel stories', store))
    elif args.command:
        print(handle(args.command, store))
    elif args.preflight:
        results = preflight(store.config(), online=args.online)
        print(json.dumps(results, indent=2))
        return 0 if all(results.values()) else 2
    elif args.daemon:
        while True:
            try:
                tick(store)
            except Exception as exc:
                print('Reel controller check failed: ' + type(exc).__name__, flush=True)
            time.sleep(30)
    elif args.tick:
        tick(store)
    else:
        print(store.status_text())
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
