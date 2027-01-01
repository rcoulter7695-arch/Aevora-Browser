"""Focused Microsoft Defender integration checks for the Windows source copy."""
import os
import stat
import tempfile
from pathlib import Path, PosixPath

import download_shield as ds

TMP = Path(tempfile.mkdtemp(prefix='aevora-defender-'))
program_data = TMP / 'ProgramData'
program_files = TMP / 'ProgramFiles'
platform = program_data / 'Microsoft' / 'Windows Defender' / 'Platform'
newest = platform / '4.18.25010.7' / 'MpCmdRun.exe'
older = platform / '4.17.25010.1' / 'MpCmdRun.exe'
for exe in (newest, older):
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_text('fake defender executable')
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
program_files.mkdir(parents=True, exist_ok=True)

originals = (
    ds.os.name,
    os.environ.get('ProgramData'),
    os.environ.get('ProgramFiles'),
    os.environ.get('ProgramFiles(x86)'),
    ds._run_command,
    ds.shutil.which,
    ds.Path,
)
calls = []


def fake_run(cmd, timeout):
    calls.append((list(cmd), timeout))
    script = fake_run.queue.pop(0)
    return script


fake_run.queue = []
try:
    ds.os.name = 'nt'
    ds.Path = PosixPath
    os.environ['ProgramData'] = str(program_data)
    os.environ['ProgramFiles'] = str(program_files)
    os.environ['ProgramFiles(x86)'] = str(program_files)
    ds.shutil.which = lambda name: None
    ds._run_command = fake_run

    found = ds._defender_command()
    assert found == newest, found
    info = ds.detect_scanner()
    assert info['backend'] == 'Microsoft Defender', info
    assert info['available'] is True and info['command'] == str(newest), info
    assert 'Microsoft Defender' in info['message'], info

    target = TMP / 'download.txt'
    target.write_text('sample')
    shield = ds.DownloadShield.__new__(ds.DownloadShield)
    shield._scan_override = None
    shield.scan_timeout = 60

    fake_run.queue = [(0, 'Scan starting...\nScan finished. No threats found.', '', False)]
    result = shield._scan_locked(target, False)
    assert result['status'] == ds.CLEAN and result['scanner'] == 'Microsoft Defender', result
    assert calls[-1][0] == [str(newest), '-Scan', '-ScanType', '3', '-File', str(target), '-DisableRemediation'], calls[-1]

    fake_run.queue = [(2, 'Threat : Win.Test.EICAR_HDB-1\n', '', False)]
    result = shield._scan_locked(target, False)
    assert result['status'] == ds.THREAT, result
    assert result['scanner'] == 'Microsoft Defender', result
    assert result['findings'][0]['signature'] == 'Win.Test.EICAR_HDB-1', result

    fake_run.queue = [(None, '', '', True)]
    result = shield._scan_locked(target, False)
    assert result['status'] == ds.SUSPICIOUS and 'timed out' in result['reason'], result

    fake_run.queue = [(1, '', 'Access denied', False)]
    result = shield._scan_locked(target, False)
    assert result['status'] == ds.UNAVAILABLE and 'could not complete' in result['reason'], result

    updater = ds.DownloadShield.__new__(ds.DownloadShield)
    cmd = updater._update_command()
    assert cmd == [str(newest), '-SignatureUpdate'], cmd

    win_aegis = PosixPath('win/aegis.py').read_text(encoding='utf-8')
    assert 'Windows Defender' in win_aegis
    print('WINDOWS_DEFENDER_CHECKS_PASSED detection, scan clean/threat/timeout/error, update command and UI label')
finally:
    ds.os.name = originals[0]
    for key, value in (('ProgramData', originals[1]), ('ProgramFiles', originals[2]), ('ProgramFiles(x86)', originals[3])):
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    ds._run_command = originals[4]
    ds.shutil.which = originals[5]
    ds.Path = originals[6]
