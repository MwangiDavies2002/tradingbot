from pathlib import Path
import json
from scripts.verify_master_rerun_sources import _compare_lab, _compare_csv, _dump
from app.quant.lab import exp005_exit as E
from app.quant.lab.master_rerun import CSV_SOURCES

backend = Path('C:/Users/win/Desktop/mean-reversion-bot_2/mean-reversion-bot/backend')
out = backend / 'experiments/master_rerun_source_verification_targeted'
out.mkdir(parents=True, exist_ok=True)
records = E.load_xauusd_records(backend / 'data/local.db')
results = []
print('replaying exp004 trade ledgers', flush=True)
results.append(_compare_lab('004', out / 'exp004', records))
for experiment, directory in CSV_SOURCES.items():
    print(f'replaying exp{experiment}', flush=True)
    results.append(_compare_csv(experiment, directory, out / f'exp{experiment}'))
audit = json.loads((backend / 'experiments/master_rerun_003_007/entry_audit.json').read_text())
payload = {
    'passed': all(item['passed'] for item in results),
    'partial': True,
    'results': results,
    'exp003': {
        'passed': None,
        'status': 'Full Experiment 003 grid not regenerated; immutable ledger and frozen entry-chain audits passed.',
        'source_audit_passed': audit['passed'],
    },
    'scope': 'Exp004 and Exp005-007 original engines replayed into separate directories. Exp003 full bootstrap/grid replay was not completed; master account inputs remain frozen original ledgers.',
}
_dump(out / 'source_verification.json', payload)
print(json.dumps({'passed': payload['passed'], 'partial': True,
                  'experiments': [{'experiment': x['experiment'], 'passed': x['passed']} for x in results]}, indent=2), flush=True)
if not payload['passed']:
    raise SystemExit(1)
