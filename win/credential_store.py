# Copyright © 2026 Randall Coulter — GPL-3.0
"""OS-backed secret storage for the local password vault PIN protector.

The vault PIN is never the only secret that protects the vault key.  A
random 32-byte pepper is kept in an operating-system store and mixed into
the key-encryption key.  A copied vault file alone cannot be used to
brute-force a short PIN offline.

Backends:
  Windows: DPAPI, bound to the current Windows user, stored next to the
           vault in a separate file (vaultname.pinpepper).
  Linux:   Secret Service (secret-tool: GNOME Keyring, KWallet Secret
           Service, KeePassXC and others), with a KWallet CLI fallback
           (kwallet-query) when secret-tool is unavailable.

OS stores protect against a copied vault file and against another user or
computer.  They do not make a short PIN strong against a process that is
already running as the same unlocked desktop user.  Aevora therefore also
keeps attempt delays and supports a longer master password as backup.
"""
import os, shutil, subprocess

_LABEL = 'Aevora vault PIN key'
_FOLDER = 'Aevora Browser'
_ATTRS = ['application', 'aevora-browser', 'vault-pepper']
_cache = {}


def _secret_tool():
    return shutil.which('secret-tool')


def _kwallet_query():
    return shutil.which('kwallet-query')


def _secret_tool_call(action, ident_hex, value=None):
    args = [_secret_tool(), action]
    if action == 'store':
        args += ['--label=' + _LABEL]
    args += _ATTRS + [ident_hex]
    try:
        result = subprocess.run(args, input=(value or b''), capture_output=True, timeout=12)
    except (OSError, subprocess.SubprocessError) as exc:
        raise OSError('System credential store unavailable') from exc
    if action == 'lookup':
        if result.returncode != 0:
            raise OSError('Secret not found in system credential store')
        return result.stdout.strip()
    if action == 'store' and result.returncode != 0:
        raise OSError('Could not store secret in system credential store')
    if action == 'clear' and result.returncode not in (0, 1):
        raise OSError('Could not remove secret from system credential store')
    return b''


def _kwallet_call(command, ident_hex, value=None):
    entry = 'aevora-vault-pepper-' + ident_hex
    args = [_kwallet_query(), '-f', _FOLDER, command, entry, 'kdewallet']
    try:
        result = subprocess.run(args, input=(value or b''), capture_output=True, timeout=12)
    except (OSError, subprocess.SubprocessError) as exc:
        raise OSError('KWallet unavailable') from exc
    if command == '-r':
        if result.returncode != 0 or not result.stdout.strip():
            raise OSError('Secret not found in KWallet')
        return result.stdout.strip()
    if command == '-w':
        if result.returncode != 0:
            raise OSError('Could not store secret in KWallet')
        return b''
    return b''


def _secret_service_works():
    if not _secret_tool() or not os.environ.get('DBUS_SESSION_BUS_ADDRESS'):
        return False
    try:
        result = subprocess.run(
            [_secret_tool(), 'lookup'] + _ATTRS + ['aevora-availability-probe'],
            capture_output=True, timeout=6)
    except (OSError, subprocess.SubprocessError):
        return False
    # Exit 1 with no error message means the service answered and the key
    # was simply not found.  D-Bus or keyring errors are printed on stderr.
    if result.returncode == 0:
        return True
    return result.returncode == 1 and not result.stderr.strip()


def backend(path=None):
    """Return the available backend name, or None when no secure store works."""
    if os.name == 'nt':
        return 'dpapi'
    key = 'backend'
    if key in _cache:
        return _cache[key]
    if _secret_service_works():
        _cache[key] = 'secret-service'
    elif _kwallet_query():
        _cache[key] = 'kwallet'
    else:
        _cache[key] = None
    return _cache[key]


def available(path=None):
    return backend(path) is not None


def reason(path=None):
    if available(path):
        return ''
    return ('No secure system credential store was found. '
            'On Linux, start GNOME Keyring or KWallet with Secret Service support. '
            'On Windows, DPAPI is required.')


def _pepper_file(path):
    from pathlib import Path
    p = Path(path)
    return p.with_name(p.name + '.pinpepper')


def store(path, ident_hex, secret):
    """Store a 32-byte pepper under the given 32-character hex identifier."""
    if len(secret) != 32 or len(ident_hex) != 32:
        raise ValueError('Invalid secret')
    value = secret.hex().encode('ascii')
    kind = backend(path)
    if kind == 'dpapi':
        from device_unlock import dpapi
        blob = ident_hex.encode('ascii') + b'\n' + dpapi(secret, True)
        dest = _pepper_file(path)
        try:
            tmp = dest.with_name(dest.name + '.tmp')
            with open(tmp, 'wb') as out:
                out.write(blob)
            os.chmod(tmp, 0o600)
            os.replace(tmp, dest)
        except OSError as exc:
            raise OSError('Could not save DPAPI-protected PIN key') from exc
        return
    if kind == 'secret-service':
        _secret_tool_call('store', ident_hex, value)
        return
    if kind == 'kwallet':
        _kwallet_call('-w', ident_hex, value)
        return
    raise OSError(reason(path))


def load(path, ident_hex):
    if len(ident_hex) != 32:
        raise OSError('Invalid PIN key identifier')
    kind = backend(path)
    try:
        if kind == 'dpapi':
            from device_unlock import dpapi
            data = _pepper_file(path).read_bytes()
            head, blob = data.split(b'\n', 1)
            if head != ident_hex.encode('ascii'):
                raise OSError('PIN key does not match this vault')
            secret = dpapi(blob, False)
        elif kind == 'secret-service':
            secret = bytes.fromhex(_secret_tool_call('lookup', ident_hex).decode('ascii'))
        elif kind == 'kwallet':
            secret = bytes.fromhex(_kwallet_call('-r', ident_hex).decode('ascii'))
        else:
            raise OSError(reason(path))
    except (ValueError, UnicodeError) as exc:
        raise OSError('PIN key is unreadable') from exc
    if len(secret) != 32:
        raise OSError('PIN key is unreadable')
    return secret


def delete(path, ident_hex):
    if len(ident_hex) != 32:
        return
    kind = backend(path)
    if kind == 'dpapi':
        dest = _pepper_file(path)
        try:
            data = dest.read_bytes()
            head = data.split(b'\n', 1)[0]
            if head == ident_hex.encode('ascii'):
                dest.unlink()
        except OSError:
            pass
        return
    if kind == 'secret-service':
        try:
            _secret_tool_call('clear', ident_hex)
        except OSError:
            pass
        return
    if kind == 'kwallet':
        # kwallet-query has no delete command.  Overwrite with an empty
        # value so load() treats the entry as absent.
        try:
            _kwallet_call('-w', ident_hex, b'')
        except OSError:
            pass
