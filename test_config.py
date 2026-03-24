import sys
sys.path.insert(0, 'src')
from callisto.cli import _test_config
print('🔍 Testing configuration validation...', flush=True)
result = _test_config('config/callisto.cfg', 'config/scheduler.cfg')
print(f'Exit code: {result}', flush=True)
sys.exit(result)
