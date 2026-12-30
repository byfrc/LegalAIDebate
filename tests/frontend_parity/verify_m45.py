"""Read-only comparison against the installed v1.5.1 UI and synthetic M4.5 evidence."""
from argparse import ArgumentParser
from html.parser import HTMLParser
import json
from pathlib import Path
from PIL import Image
from verify_m3_windows import passes

ROOT = Path(__file__).resolve().parents[2]


class Controls(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.examples = set(), []
        self.starters = []
        self.in_starters = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {'button', 'textarea', 'input', 'select', 'a', 'form'} and attrs.get('id'):
            self.ids.add(attrs['id'])
        if 'data-prompt' in attrs:
            self.examples.append(attrs['data-prompt'])
        if 'studio-starters' in attrs.get('class', '').split():
            self.in_starters = True

    def handle_data(self, data):
        if self.in_starters and data.strip():
            self.starters.append(data.strip())

    def handle_endtag(self, tag):
        if tag == 'div':
            self.in_starters = False


def audit(frontend):
    legacy = Controls()
    legacy.feed((frontend / 'index.html').read_text(encoding='utf-8'))
    mapping = (ROOT / 'docs/handoff/FLUTTER_M45_CONTROLS.md').read_text(encoding='utf-8')
    gaps = sorted(key for key in legacy.ids if f'`{key}`' not in mapping)
    if gaps or not legacy.ids:
        raise ValueError(f'unmapped legacy controls {gaps}')
    print(f'PASS {len(legacy.ids)} legacy form/control IDs mapped (inventory only)')
    studio = (ROOT / 'app/client/lib/studio_dialogue.dart').read_text(encoding='utf-8')
    if len(legacy.examples) != 8 or len(legacy.starters) != 3:
        raise ValueError('unexpected number of example prompts or starters')
    for line in legacy.examples + legacy.starters:
        if line not in studio:
            raise ValueError(f'missing starter or example {line[:10]}')
    example = Path('examples/debate-compare.json')
    if json.loads((frontend / example).read_bytes()) != json.loads((ROOT / 'app/frontend' / example).read_bytes()):
        raise ValueError('different example workspace')
    print('PASS 3 starters, 8 prompts and complete comparison workspace')


def verify(folder):
    log = passes(folder / 'interface.log')
    milestones = ['English controls', 'Chinese restored, unsent text intact',
                  'guided first question', 'numbered answers', 'reference drop', 'reference removed',
                  'direct generation', 'judge from an empty studio', 'local example',
                  'convert example to a debate judge', 'failed patch keeps user input',
                  'rebuild consent', 'rebuild candidate', 'cancelled rebuild retains judge',
                  'isolated version preview', 'edit opened',
                  'published as new version', 'cancel kept original', 'accepted selected fields',
                  'saved independently', 'live workspace opened', 'layout 1.0', 'layout 0.0',
                  'layout 0.4', 'layout 0.6', 'layout 0.5', 'layout 1.0', 'cancel exit',
                  'layout 1.0', 'confirm leaving workspace', 'leave tutor']
    start = 0
    for name in milestones:
        start = log.index('PASS ' + name, start) + 1
    if start != len(log):
        raise ValueError('unexpected final checkpoint')
    print('PASS', len(log), 'M4.5 checkpoints')
    frames = set()
    screens = ['english', 'dialogue', 'guidance', 'selection', 'judge', 'failed', 'fresh-judge']
    for name in screens:
        path = folder / (name + '.png')
        with Image.open(path) as image:
            dark, light = image.convert('L').getextrema()
            if light - dark < 40 or min(image.size) < 300:
                raise ValueError(f'invalid screenshot {path}')
        frames.add(path.read_bytes())
    if len(frames) != len(screens):
        raise ValueError('duplicate screenshots')
    print('PASS', len(frames), 'distinct screenshots')


if __name__ == '__main__':
    parser = ArgumentParser()
    parser.add_argument('--legacy', type=Path)
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    if args.legacy:
        audit(args.legacy)
    verify(args.folder)
