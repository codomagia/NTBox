"""Generate relocatable bindings and a full unresolved-dependency report."""
from collections import Counter
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if not (ROOT/'release.json').is_file():
    ROOT=ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ntbox.paths import adapt
from ntbox.registry import decode_reg, parse_reg
from tools.prepare_profile import digest, write_json
from ntbox.bundle import load


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    args = parser.parse_args()
    bundle = load(args.config)
    root = bundle['root']
    policy_path = bundle['paths']['path_rules']
    source = bundle['paths']['snapshot']
    policy = json.loads(policy_path.read_text(encoding='utf-8'))
    if policy['version'] != 1:
        raise ValueError('Unsupported policy version')
    text = decode_reg(source.read_bytes())
    meaningful = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith(';')]
    snapshot = ({'keys': []} if meaningful == ['Windows Registry Editor Version 5.00'] else parse_reg(text))
    overlay, findings = adapt(snapshot, policy, root, bundle['paths']['payload'])
    overlay['source_sha256'] = digest(source)
    overlay['policy_sha256'] = digest(policy_path)
    overlay['analysis_only'] = True
    counts = dict(Counter(f['status'] for f in findings))
    write_json(root / '.ntbox/generated/path-overlay.json', overlay)
    write_json(root / '.ntbox/reports/paths.json', {'counts': counts, 'findings': findings})
    lines = ['# Аудит путей NTBox', '',
             'Это анализ путей профиля; готовность запуска и работа приложения здесь не проверяются.', '',
             f'Статусы записей: {counts}',
             f'Изменений в overlay: {len(overlay["patches"])}', '',
             '## Требуют разбора', '']
    unique = sorted({(f['status'], f.get('original', ''), f['reason'])
                     for f in findings if f['status'] != 'mapped'})
    lines += [f'- **{status}** `{text}` — {reason}' for status, text, reason in unique]
    (root / '.ntbox/reports/paths.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps({'counts': counts, 'patches': len(overlay['patches']),
                      'unresolved_unique': len(unique)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
