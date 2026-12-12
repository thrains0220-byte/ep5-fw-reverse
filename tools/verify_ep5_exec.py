"""Audit the limits of the archived CPU/cache and plugin lifecycle observations."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def audit(native, plugins):
    if (native.get('physical_camera_test') is not False or
            plugins.get('physical_camera_test') is not False or plugins.get('installable') is not False):
        raise ValueError('expected two explicitly model-only observations')
    if not native.get('cpu_source_revision') or native['cpu_source_revision'] != plugins.get('cpu_revision'):
        raise ValueError('CPU model revisions differ')
    boot, cache = native['boot'], native['art_cache']
    if not boot['covers_module'] or not cache['irq_mask_and_call_frame_restored']:
        raise ValueError('expected stock boot-request and cache-routine observations are missing')
    failures = [case for case in plugins['cases'] if case['name'] == 'sync_failure']
    matrix = {(case['side'], case['base']) for case in failures}
    bases = {base for _, base in matrix}
    expected = {(side, base) for side in (17, 33) for base in bases}
    if len(bases) < 2 or not expected.issubset(matrix):
        raise ValueError('incomplete sync-failure coverage')
    activity = ('plugin_starts', 'plugin_stops', 'remaining_effects', 'modified', 'claims', 'submits', 'discards')
    if any(case[key] != 0 for case in failures for key in activity):
        raise ValueError('a failed synchronization changed plugin or frame state')
    return {
        'physical_camera_test': False,
        'main_sha256': native['main_sha256'],
        'cpu_source_revision': native['cpu_source_revision'],
        'boot_copy_request': {
            'covers_candidate': boot['covers_module'], 'requested_bytes': boot['bytes'],
            'reader_boundary': 'The observed path stops at the flash reader entry. Physical transfer and later residency were not observed.',
        },
        'cache_helper': {
            'simulated_bank_word_reads': cache['words_read'], 'modeled_busy_polls': cache['busy_reads'],
            'restored_interrupt_mask_and_call_frame': cache['irq_mask_and_call_frame_restored'],
            'cache_visibility': 'The model does not simulate DMA, cache-line eviction, instruction fetch visibility or cross-processor synchronization.',
        },
        'plugin_sync_failure': {
            'matched_cases': len(failures), 'grids': [17, 33], 'distinct_model_bases': len(bases),
            'started_plugins': 0, 'modified_frames': 0, 'remaining_effects': 0,
            'scope': 'Runtime behavior when the model reports synchronization failure.',
        },
    }


def verify(main, plugin_report):
    from tools.native_contracts import run_contracts

    native = run_contracts(main)
    raw = plugin_report.read_bytes()
    plugins = json.loads(raw)
    report = audit(native, plugins)
    prefixes = ('tools/', 'firmware/', 'tests/fixtures/')
    plugin_sources = {k: v for k, v in plugins['dependencies_sha256'].items() if k.startswith(prefixes)}
    if not plugin_sources:
        raise ValueError('plugin report has no recorded source dependencies')
    for name, expected in plugin_sources.items():
        path = (ROOT / name).resolve()
        if ROOT not in path.parents or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f'plugin evidence does not match the current source: {name}')
    report['evidence'] = {
        'native_source_sha256': {k: v for k, v in native['dependencies_sha256'].items() if k.startswith(prefixes)},
        'plugin_source_sha256': plugin_sources, 'plugin_report_sha256': hashlib.sha256(raw).hexdigest(),
    }
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('main', type=Path)
    parser.add_argument('plugin_report', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.main, args.plugin_report)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
