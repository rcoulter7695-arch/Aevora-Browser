"""Verify the authoritative desktop sources match the win and AppImage copies."""
import subprocess, sys
from pathlib import Path
root = Path(__file__).resolve().parent
result = subprocess.run([sys.executable, str(root / 'sync_sources.py'), '--check'], capture_output=True, text=True)
print(result.stdout.strip() or result.stderr.strip())
assert result.returncode == 0, 'Run python sync_sources.py'
# Platform-only files must not be copied over the staging folders.
assert (root / 'win' / 'start.py').is_file()
assert (root / 'win' / 'aegis.ico').is_file()
assert not (root / 'win' / 'test.py').exists()
print('Source consolidation check passed')
