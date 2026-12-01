"""Capture one public posting with robots enforcement; never sync serving DB."""
import argparse
import json
import re
from pathlib import Path
from ..collect_jobkorea import Client, collect_detail


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r'https://www\.jobkorea\.co\.kr/Recruit/GI_Read/\d+', args.url):
        parser.error('Expected one official posting URL')
    if args.output.exists():
        parser.error('Choose a new output path to preserve existing evidence')
    result = collect_detail(Client(interval=3), {'original_url': args.url})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(dict(original_url=args.url, **result), ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(dict(status=result['detail_status'], sources=len(result.get('detail_sources', [])))))


if __name__ == '__main__':
    main()
