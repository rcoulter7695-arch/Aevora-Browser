# Password vault RC16: PIN unlock, password change and migration

Updated: 2026-12-30

RC16 raises the local password vault from the RC15 format (v1) to format v2
on desktop and Android. RC15 vaults still open with the existing master
password and are migrated atomically on first successful unlock. Saved logins,
autofill, CSV import and export are preserved.

## Vault format v2

Desktop implementation: `desktop/passwords.py`, `desktop/credential_store.py`.
Android implementation: `PasswordData.java`, `Passwords.java`.

- A random 256-bit **vault key** encrypts the saved login list with
  AES-256-GCM and authenticated associated data bound to the vault ID.
- Unlock secrets wrap the vault key in separate password and PIN wrappers:
  - **Master password**: 14–256 characters; PBKDF2-HMAC-SHA256 with 600,000
    iterations and a random 16-byte salt, then AES-256-GCM wrapping.
  - **PIN/local unlock**: 4–64 printable characters (4 digits allowed);
    PBKDF2-HMAC-SHA256 600,000 iterations with its own random salt, then an
    HMAC-SHA256 mix with a random 32-byte OS-held **pepper**, then AES-256-GCM
    wrapping. The PIN is never the sole encryption secret.
- The OS credential store holds only the random pepper, keyed by a random
  32-character `pepper_id` stored in the vault wrapper:
  - Linux desktop: Secret Service via `secret-tool` (GNOME Keyring, KWallet
    Secret Service, KeePassXC and others), with KWallet CLI fallback
    (`kwallet-query`) if `secret-tool` is unavailable.
  - Windows desktop: DPAPI (current Windows user), stored in a separate
    `vaultname.pinpepper` file next to the vault.
  - Android: pepper wrapped by Android Keystore (separate key alias
    `aegis.vault.pin.v1`) in private app preferences.
- If no OS-backed store is available, PIN setup is refused with a clear
  message; master-password protection stays active. A copied vault without
  the matching OS pepper cannot be brute-forced offline with a 4-digit PIN.
- Changing the master password or PIN re-wraps the random vault key and does
  not re-encrypt or alter saved logins. Removing a PIN requires a master
  password to remain; the old pepper is deleted from the OS store.
- Migration from RC15 v1 uses an atomic `QSaveFile` commit after successful
  unlock; a failed write leaves the original RC15 file unchanged. Unlock with
  a wrong secret leaves the v1 file untouched.

## Attempt throttling

Failed unlocks through the Aevora UI are tracked per vault in
`<vault>.attempts`. After 5 failures, delays start at 30 s and grow through
60 s, 120 s and 300 s as failures continue; a lockout returns “Too many
incorrect attempts” with the wait time. A successful unlock clears the
counter. This throttles the application interface; the OS pepper protects a
copied vault file against offline short-PIN guessing. It does not stop a
process already running as the same unlocked desktop user from observing
keystrokes or memory.

## Auto-lock and re-authentication

- Desktop: saved-login sessions auto-lock after the selected timeout
  (default 120 s; choices include 60 s, 2, 5, 10 and 30 minutes). Manual
  “Lock” clears the in-memory vault key and decrypted entries. Changing vault
  protection, master password, PIN, or removing PIN requires re-entering the
  current master password or PIN. Lock helpers clear the desktop session and
  close unlocked dialogs.
- Android: `Passwords.pauseNow()` and `Passwords.onActivityPause(activity)`
  lock/expire the session on activity pause. The default option is “When
  Aevora leaves the screen”; optional timers are 1, 2, 5, 10 and 30 minutes.
  The main activity calls the pause hooks and the JVM `android_session_test.py`
  fixture covers the session hooks.

## Tests

- `password_test.py` (RC15 regression) passed.
- `rc16_password_test.py` passed on 2026-12-28, covering: RC15 v1→v2 migration
  with atomic-save failure preserving the old file; master-password change
  keeping data and wraps; PIN pepper mixing and wrong-PIN rejection; a copied
  vault without the OS pepper cannot PIN-unlock; attempt throttling; pepper
  rotation when changing PIN; PIN removal; auto-lock helpers. It uses an
  in-memory simulated OS credential store.
- `PasswordDataTest.java` passed on the JVM (Java crypto, v2 vault, import).
- Android compilation and `android_session_test.py` passed.
- **Desktop production UI and live keyring (2026-12-30):**
  `rc16_acceptance_test.py` passed PIN creation, master-password backup,
  existing-vault enable/change PIN and unavailable-keyring safety. The real
  xcb workflow `.rc16-live/acceptance/pin_capture.py` with live GNOME Secret
  Service (`secret-tool`) created a 4-digit PIN vault, saved a login, unlocked
  with the PIN, rejected a wrong PIN and cleaned test data. Screenshots:
  `.rc16-live/acceptance/screens/vault-new.png`, `pin-create-100.png`,
  `pin-unlock-100.png`, `pin-unlocked-100.png`, `pin-unlocked-pin-100.png`.
  The production Password dialog now clearly offers "PIN on this device
  (4 digits)" (default when keyring works) or "Master password (14+
  characters)", and an existing unlocked vault has a "PIN and master
  password" group to enable/change/remove PIN without losing passwords.
- **Not manually verified in this session:** UI-driven migration with a real
  copied RC15 desktop profile; KWallet/Windows DPAPI or Android Keystore PIN
  flows on a physical device. Keep a master password as backup; losing the OS
  credential store/pepper makes PIN unlock impossible (the master password, if
  set, still unlocks the vault).
