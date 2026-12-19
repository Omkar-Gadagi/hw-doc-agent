"""Phase 0 measurement only; does not initialize application database services."""
import hashlib
import importlib.metadata
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'backend'))
from app.eval.score import load_dir, score
from app.profile.builder import build_profile

OUT = Path(__file__).parent
paths = subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard'], cwd=ROOT, text=True).splitlines()
excluded = {'.env'}
files = {}
for name in paths:
    p = ROOT / name
    if p.is_file() and name not in excluded and not name.startswith('eval/baselines/phase-0/'):
        files[name] = hashlib.sha256(p.read_bytes()).hexdigest()
manifest = {'head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(), 'python': sys.version, 'dependencies': {n: importlib.metadata.version(n) for n in ['pytest', 'ruff', 'sqlalchemy', 'psycopg', 'pymupdf']}, 'files': files}
results = {}
for folder in sorted((ROOT / 'samples').iterdir()):
    if not folder.is_dir():
        continue
    runs = []
    hashes = []
    for _ in range(3):
        start = time.perf_counter()
        profile = build_profile(load_dir(folder))
        data = profile.model_dump(mode='json')
        # Generated timestamps are excluded recursively from deterministic comparison.
        def normalize(v):
            if isinstance(v, dict):
                return {k: normalize(x) for k, x in v.items() if k not in {'created_at', 'generated_at', 'extracted_at'}}
            if isinstance(v, list):
                return [normalize(x) for x in v]
            return v
        hashes.append(hashlib.sha256(json.dumps(normalize(data), sort_keys=True).encode()).hexdigest())
        runs.append(round(time.perf_counter() - start, 3))
    (OUT / (folder.name + '-profile.json')).write_text(json.dumps(data, indent=2), encoding='utf-8')
    results[folder.name] = {'durations_seconds': runs, 'normalized_hashes': hashes, 'repeatable': len(set(hashes)) == 1, 'stats': data.get('stats'), 'sources': data.get('sources'), 'warnings': data.get('warnings'), 'fields': len(profile.fields), 'pins': len(profile.pins), 'bom': len(profile.bom), 'interfaces': len(profile.interfaces)}
    if folder.name == 'rs485-gateway':
        scored = score(profile, json.loads((ROOT / 'eval/golden/rs485-gateway.json').read_text(encoding='utf-8')))
        (OUT / 'rs485-gateway.json').write_text(json.dumps(scored, indent=2), encoding='utf-8')
        results[folder.name]['evaluation'] = scored
(OUT / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
(OUT / 'summary.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
print(json.dumps({k: {n: v[n] for n in ['repeatable', 'durations_seconds', 'fields', 'pins', 'bom', 'interfaces']} for k,v in results.items()}, indent=2))
print(json.dumps(results['rs485-gateway']['evaluation'], indent=2))
