# Copyright © 2026 Randall Coulter — GPL-3.0
import os,json,hashlib,secrets,string,hmac,time,base64,math
from pathlib import Path
from Cryptodome.Cipher import AES
from PyQt6.QtCore import QStandardPaths,QSaveFile,QIODevice,QTimer,Qt,QLockFile,QSettings
from PyQt6.QtWidgets import (QApplication,QDialog,QFormLayout,QLineEdit,QPushButton,
    QLabel,QListWidget,QMessageBox,QHBoxLayout,QVBoxLayout,QComboBox,QRadioButton,
    QButtonGroup,QGroupBox,QGridLayout,QWidget,QSizePolicy)

MAGIC=b'AEVORA-PWv2\x00'
ITERATIONS=600000
_SESSION={}

class VaultError(Exception):pass
class Locked(VaultError):pass
class MissingKey(VaultError):pass

def origin(url):
    if url.scheme()!='https' or not url.host() or url.userInfo():return ''
    host=url.toAce(url.host()).data().decode('ascii').lower()
    if not host:return ''
    return 'https://'+host+(':'+str(url.port()) if url.port(443)!=443 else '')

def derive(password,salt,iterations=ITERATIONS):
    return hashlib.pbkdf2_hmac('sha256',password.encode(),salt,iterations,32)

def seal(key,salt,items):
    nonce=os.urandom(12)
    aes=AES.new(key,AES.MODE_GCM,nonce=nonce)
    body,tag=aes.encrypt_and_digest(json.dumps(items).encode())
    return salt+nonce+tag+body

def unlock(password,data):
    if len(data)<46:raise ValueError()
    key=derive(password,data[:16])
    return decode_key(key,data)

def decode_key(key,data):
    if len(data)<46 or len(key)!=32:raise ValueError()
    aes=AES.new(key,AES.MODE_GCM,nonce=data[16:28])
    return key,json.loads(aes.decrypt_and_verify(data[44:],data[28:44]))

# --- RC16 vault format v2 -------------------------------------------------
# A random 256-bit vault key encrypts the saved logins.  Unlock secrets wrap
# that key.  PIN wrapping mixes in a random pepper kept by the operating
# system credential store, so a copied vault file cannot be brute-forced
# offline with a four-digit PIN.

def is_v2(raw):
    return isinstance(raw,(bytes,bytearray)) and bytes(raw).startswith(MAGIC)

def _b64(value):
    return base64.b64encode(value).decode('ascii')

def _unb64(value):
    return base64.b64decode(value,validate=True)

def _gcm_encrypt(key,data,aad):
    nonce=os.urandom(12)
    aes=AES.new(key,AES.MODE_GCM,nonce=nonce)
    aes.update(aad)
    body,tag=aes.encrypt_and_digest(data)
    return nonce+tag+body

def _gcm_decrypt(key,blob,aad):
    if len(blob)<28:raise ValueError()
    aes=AES.new(key,AES.MODE_GCM,nonce=blob[:12])
    aes.update(aad)
    return aes.decrypt_and_verify(blob[28:],blob[12:28])

def _data_aad(vault_id):
    return ('AevoraVault-Data-v2|'+vault_id).encode()

def _wrap_aad(mode,vault_id,iterations):
    return ('AevoraVault-Wrap-v2|%s|%s|%d'%(mode,vault_id,int(iterations))).encode()

def check_password(password):
    if not isinstance(password,str) or not 14<=len(password)<=256:
        raise ValueError('Use a master password of 14–256 characters.')

def check_pin(pin):
    if not isinstance(pin,str) or not 4<=len(pin)<=64 or any(
            not ch.isprintable() or ch in '\r\n\x00' for ch in pin):
        raise ValueError('Use a PIN or unlock code of 4–64 printable characters.')

def _wrap_blob(rk,secret,salt,iterations,mode,vault_id,pepper=None):
    base=derive(secret,salt,iterations)
    key=hmac.digest(pepper,base,'sha256') if pepper else base
    return _gcm_encrypt(key,rk,_wrap_aad(mode,vault_id,iterations))

def _password_wrap(rk,password,vault_id):
    salt=os.urandom(16)
    return {'salt':_b64(salt),'iterations':ITERATIONS,
            'blob':_b64(_wrap_blob(rk,password,salt,ITERATIONS,'password',vault_id))}

def _pin_wrap(rk,pin,vault_id,pepper,pepper_id):
    salt=os.urandom(16)
    return {'salt':_b64(salt),'iterations':ITERATIONS,'pepper_id':pepper_id,
            'blob':_b64(_wrap_blob(rk,pin,salt,ITERATIONS,'pin',vault_id,pepper))}

def _data_blob(rk,items,vault_id):
    raw=json.dumps(items,separators=(',',':'),ensure_ascii=False).encode()
    return _b64(_gcm_encrypt(rk,raw,_data_aad(vault_id)))

def make_doc(items,password=None,pin=None,path=None,rk=None):
    """Create a v2 vault document and return (document, vault_key)."""
    if password is not None:check_password(password)
    if pin is not None:
        check_pin(pin)
        import credential_store
        if not credential_store.available(path):
            raise OSError(credential_store.reason(path))
    if password is None and pin is None:raise ValueError('Unlock protection is required.')
    rk=rk or os.urandom(32)
    vault_id=secrets.token_hex(16)
    doc={'v':2,'id':vault_id,'kdf':'pbkdf2-sha256','wraps':{},
         'data':_data_blob(rk,items,vault_id)}
    if password is not None:doc['wraps']['password']=_password_wrap(rk,password,vault_id)
    if pin is not None:
        import credential_store
        pepper_id=secrets.token_hex(16)
        pepper=os.urandom(32)
        credential_store.store(path,pepper_id,pepper)
        try:
            doc['wraps']['pin']=_pin_wrap(rk,pin,vault_id,pepper,pepper_id)
        except Exception:
            credential_store.delete(path,pepper_id)
            raise
    return doc,rk

def parse_v2(raw):
    if not is_v2(raw):raise ValueError('Not an RC16 vault.')
    try:doc=json.loads(bytes(raw)[len(MAGIC):].decode('utf-8'))
    except (UnicodeError,ValueError):raise ValueError('Unreadable vault.')
    if not isinstance(doc,dict) or doc.get('v')!=2:raise ValueError('Unreadable vault.')
    if not isinstance(doc.get('id'),str) or len(doc['id'])!=32:raise ValueError('Unreadable vault.')
    if not isinstance(doc.get('wraps'),dict) or not isinstance(doc.get('data'),str):
        raise ValueError('Unreadable vault.')
    for mode,w in doc['wraps'].items():
        if mode not in ('password','pin') or not isinstance(w,dict):
            raise ValueError('Unreadable vault.')
        if not isinstance(w.get('salt'),str) or not isinstance(w.get('blob'),str):
            raise ValueError('Unreadable vault.')
        if mode=='pin' and not isinstance(w.get('pepper_id'),str):
            raise ValueError('Unreadable vault.')
    return doc

def serialize_doc(doc):
    return MAGIC+json.dumps(doc,separators=(',',':'),sort_keys=True).encode('utf-8')

def doc_gcm_decrypt(rk,doc):
    return json.loads(_gcm_decrypt(rk,_unb64(doc['data']),_data_aad(doc['id'])).decode('utf-8'))

def open_items(rk,raw):
    """Decrypt saved logins with a vault key.  Supports RC15 and RC16 data."""
    if is_v2(raw):
        return doc_gcm_decrypt(rk,parse_v2(raw))
    return decode_key(rk,raw)[1]

def _try_wrap(doc,mode,secret,path):
    w=doc['wraps'].get(mode)
    if not isinstance(w,dict):raise ValueError()
    salt=_unb64(w['salt']); iterations=int(w.get('iterations',ITERATIONS))
    if not 100000<=iterations<=10000000:raise ValueError()
    base=derive(secret,salt,iterations)
    if mode=='pin':
        import credential_store
        pepper=credential_store.load(path,w['pepper_id'])
        key=hmac.digest(pepper,base,'sha256')
    else:
        key=base
    rk=_gcm_decrypt(key,_unb64(w['blob']),_wrap_aad(mode,doc['id'],iterations))
    if len(rk)!=32:raise ValueError()
    return rk

def _unlock_doc(doc,secret,path,mode=None):
    modes=[mode] if mode else [m for m in ('password','pin') if m in doc['wraps']]
    first_error=None
    for candidate in modes:
        if candidate not in doc['wraps']:continue
        try:
            rk=_try_wrap(doc,candidate,secret,path)
        except OSError as exc:
            if first_error is None:first_error=exc
            continue
        except (ValueError,KeyError,TypeError):
            continue
        try:items=doc_gcm_decrypt(rk,doc)
        except (ValueError,KeyError,TypeError):
            continue
        return rk,items,candidate
    if isinstance(first_error,OSError):raise MissingKey(str(first_error))
    if first_error is not None:raise VaultError(str(first_error))
    raise ValueError('Incorrect password or PIN.')

def unlock_raw(raw,secret,path,mode=None):
    """Return (rk, items, doc_or_None, used_mode). doc is None for RC15 data."""
    if is_v2(raw):
        doc=parse_v2(raw)
        rk,items,used=_unlock_doc(doc,secret,path,mode)
        return rk,items,doc,used
    if mode=='pin':raise ValueError('This vault has no PIN unlock.')
    key,items=unlock(secret,raw)
    return key,items,None,'legacy'

def save_doc(path,doc):
    raw=serialize_doc(doc)
    out=QSaveFile(str(path))
    if not out.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError('Could not open vault for writing.')
    if out.write(raw)!=len(raw) or not out.commit():
        out.cancelWriting()
        raise OSError('Could not write the vault. No changes saved.')

def set_password_doc(doc,rk,new_password):
    check_password(new_password)
    updated=json.loads(json.dumps(doc))
    updated['wraps']['password']=_password_wrap(rk,new_password,doc['id'])
    return updated

def set_pin_doc(doc,rk,new_pin,path):
    """Add or replace the PIN wrapper. Returns (new_doc, new_pepper_id)."""
    check_pin(new_pin)
    import credential_store
    if not credential_store.available(path):
        raise OSError(credential_store.reason(path))
    pepper_id=secrets.token_hex(16)
    pepper=os.urandom(32)
    credential_store.store(path,pepper_id,pepper)
    try:
        updated=json.loads(json.dumps(doc))
        updated['wraps']['pin']=_pin_wrap(rk,new_pin,doc['id'],pepper,pepper_id)
    except Exception:
        credential_store.delete(path,pepper_id)
        raise
    return updated,pepper_id

def remove_pin_doc(doc):
    if 'pin' not in doc['wraps']:raise ValueError('PIN unlock is not enabled.')
    if 'password' not in doc['wraps']:
        raise ValueError('Add a master password before removing the PIN.')
    old=doc['wraps']['pin'].get('pepper_id')
    updated=json.loads(json.dumps(doc))
    updated['wraps'].pop('pin',None)
    return updated,old

# --- attempt throttling ---------------------------------------------------
# The OS pepper stops offline brute force of a short PIN against a copied
# vault.  These delays stop repeated guesses through the Aevora interface.

def _attempt_path(path):
    return Path(str(path)+'.attempts')

def locked_for(path):
    try:data=json.loads(_attempt_path(path).read_text())
    except (OSError,ValueError):return 0
    try:until=float(data.get('until',0))
    except (TypeError,ValueError):return 0
    return max(0,until-time.time())

def _read_attempts(path):
    try:data=json.loads(_attempt_path(path).read_text())
    except (OSError,ValueError):return {'count':0,'until':0}
    if not isinstance(data,dict):return {'count':0,'until':0}
    try:return {'count':max(0,int(data.get('count',0))),'until':float(data.get('until',0))}
    except (TypeError,ValueError):return {'count':0,'until':0}

def failure_delay(count):
    if count<5:return 0
    return (30,60,120,300)[min((count-5)//3,3)]

def note_failure(path):
    data=_read_attempts(path)
    data['count']+=1
    delay=failure_delay(data['count'])
    data['until']=time.time()+delay if delay else 0
    try:
        dest=_attempt_path(path)
        tmp=dest.with_name(dest.name+'.tmp')
        tmp.write_text(json.dumps(data))
        os.chmod(tmp,0o600)
        os.replace(tmp,dest)
    except OSError:pass
    return delay

def clear_failures(path):
    try:_attempt_path(path).unlink()
    except OSError:pass

def authenticate(raw,secret,path,mode=None):
    wait=locked_for(path)
    if wait>0:raise Locked('Too many incorrect attempts. Wait %d seconds.'%math.ceil(wait))
    try:
        result=unlock_raw(raw,secret,path,mode)
    except ValueError:
        note_failure(path)
        raise VaultError('Incorrect password or PIN.')
    except MissingKey:
        raise
    except VaultError:
        note_failure(path)
        raise
    clear_failures(path)
    return result

def import_rows(path,existing):
    import csv,io
    from PyQt6.QtCore import QUrl
    with open(path,'rb') as stream:raw=stream.read(8000001)
    if len(raw)>8000000:raise ValueError()
    reader=csv.reader(io.StringIO(raw.decode('utf-8-sig'),newline=''),strict=True)
    headers=[h.strip().lower() for h in next(reader,[])]
    indexes=[headers.index(h) for h in ('url','username','password')]
    seen={(s,u) for s,u,_ in existing}
    added=[]
    skipped=0
    for row in reader:
        if not row:continue
        if len(row)!=len(headers):
            skipped+=1;continue
        url,user,secret=[row[i] for i in indexes]
        host=origin(QUrl(url,QUrl.ParsingMode.StrictMode))
        if not host or not user.strip() or not secret or (host,user) in seen or any(x in user for x in '\r\n\x00'):
            skipped+=1;continue
        seen.add((host,user))
        added.append([host,user,secret])
    return added,skipped

def remembered_fill(parent,view,site,key,data):
    from PyQt6.QtWidgets import QInputDialog
    entries=open_items(key,data)
    matches=[row for row in entries if row[0]==site]
    if not matches:
        parent.statusBar().showMessage('No saved login for this site. Use Save login first.',5000)
        return
    index=0
    if len(matches)>1:
        names=[str(i+1)+' • '+row[1] for i,row in enumerate(matches)]
        name,ok=QInputDialog.getItem(parent,'Choose a login',site,names,0,False)
        if not ok:return
        index=names.index(name)
    if view!=parent.view() or origin(view.url())!=site:return
    script=Path(__file__).with_name('fill.js').read_text()
    args=','.join(json.dumps(v) for v in matches[index])
    view.page().runJavaScript('('+script+')('+args+')',1,
        lambda ok:parent.statusBar().showMessage('Login filled' if ok else 'No matching empty login form.',4500))

def _autolock_seconds():
    value=QSettings('Aegis','Browser').value('vaultAutoLock',120,type=int)
    return value if value in (60,120,300,600,1800) else 120

def _autolock_label(seconds):
    if seconds<60:return str(seconds)+' seconds'
    minutes=seconds//60
    return str(minutes)+' minute'+('' if minutes==1 else 's')

def lock_all():
    _SESSION.clear()

def manage(parent,quick=None):
    view=parent.view()
    path=Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))/'passwords-v1.bin'
    try:path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    except OSError:
        QMessageBox.warning(parent,'Passwords','Cannot open the local data folder.')
        return
    lock=QLockFile(str(path)+'.lock')
    if not lock.tryLock(0):
        QMessageBox.warning(parent,'Passwords','Vault busy or unavailable.')
        return
    site=origin(parent.view().url())
    import device_unlock as device
    from PyQt6.QtWidgets import QCheckBox
    device_file=path.with_name('autofill-v1.bin')
    failed=False
    if quick=='fill' and site and path.exists() and device.enabled(device_file):
        try:
            remembered_fill(parent,view,site,device.load(device_file),path.read_bytes())
        except (ValueError,OSError):
            failed=True
        else:
            lock.unlock()
            return
    d=QDialog(parent)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose,True)
    d.setWindowTitle('Aevora passwords • Local only')
    d.setMinimumWidth(440)
    d.setStyleSheet("""
    QDialog{background:#101d26}
    QLabel{color:#e6f3f8;font:13px sans-serif;font-weight:normal}
    QCheckBox,QRadioButton{color:#e6f3f8;font:13px sans-serif;spacing:6px;background:transparent}
    QRadioButton::indicator{width:15px;height:15px;border:1px solid #9fb7c4;border-radius:8px;background:#0d1b24}
    QRadioButton::indicator:checked{background:#67e2c5;border:3px solid #0d1b24}
    QGroupBox{color:#67e2c5;font:bold 13px sans-serif;border:1px solid #2a4657;border-radius:7px;margin-top:9px;padding-top:9px}
    QGroupBox::title{subcontrol-origin:margin;left:9px;padding:0 4px}
    QPushButton{background:#203441;color:#eff8ff;padding:7px 10px;border:1px solid transparent;border-radius:6px;font:13px sans-serif}
    QPushButton:hover{background:#325565}
    QPushButton:disabled{color:#8aa0ae;background:#182a35}
    QLineEdit,QComboBox{background:#203441;color:#eff8ff;padding:7px;border:1px solid #2a4657;border-radius:5px;font:13px sans-serif}
    QLineEdit:focus{border-color:#67e2c5}
    QListWidget{background:#142832;color:#eff8ff;border:1px solid #2a4657;border-radius:5px}
    """)
    f=QFormLayout(d)
    def label(text):
        l=QLabel(text)
        l.setTextFormat(Qt.TextFormat.PlainText)
        l.setWordWrap(True)
        f.addRow(l)
        return l
    label(site or 'Open an HTTPS login page to save or fill credentials.')
    new=not path.exists()
    import credential_store
    pin_available=credential_store.available(path)
    pin_reason=credential_store.reason(path)
    existing_raw=b''
    existing_pin=False
    if not new:
        try:
            existing_raw=path.read_bytes()
            existing_pin=is_v2(existing_raw) and 'pin' in parse_v2(existing_raw)['wraps']
        except (OSError,ValueError):existing_pin=False
    if new:
        if pin_available:
            hint_text='Choose unlock protection. A 4-digit PIN is protected by the system keyring on this device.'
        else:
            hint_text='PIN unlock is unavailable: '+pin_reason+' A master password of 14–256 characters is required.'
    else:
        if existing_pin and pin_available:
            hint_text='Unlock with your PIN or master password.'
        elif existing_pin:
            hint_text='PIN unlock is enabled, but the system keyring is unavailable. Use your master password instead.'
        else:
            hint_text='Unlock with your master password. After unlocking, you can set up a 4-digit PIN.'
        if existing_raw and not is_v2(existing_raw):
            hint_text+=' Your RC15 vault will upgrade safely after unlock.'
    hint=label(hint_text)
    if quick:label('Unlock to fill the matching account.' if quick=='fill' else 'Unlock to review and save the login typed on this page.')
    pin_mode=None
    password_mode=None
    option_box=None
    if new and pin_available:
        option_box=QGroupBox('Unlock protection')
        option_layout=QVBoxLayout(option_box)
        pin_mode=QRadioButton('PIN on this device (4 digits)')
        pin_mode.setToolTip('The vault key is wrapped with your PIN and a random 32-byte key kept in the system keyring. A copied vault cannot be brute-forced offline.')
        password_mode=QRadioButton('Master password (14+ characters)')
        password_mode.setToolTip('A long passphrase protects the vault without the system keyring. It is also the backup unlock if the keyring is lost.')
        group=QButtonGroup(option_box)
        group.addButton(pin_mode)
        group.addButton(password_mode)
        option_layout.addWidget(pin_mode)
        option_layout.addWidget(password_mode)
        pin_mode.setChecked(True)
        f.addRow(option_box)
    def field(title,hidden=False):
        e=QLineEdit()
        if hidden:e.setEchoMode(QLineEdit.EchoMode.Password)
        f.addRow(title,e)
        return e
    master=field('PIN or unlock code' if pin_mode is not None else
                 ('PIN or master password' if existing_pin and pin_available else 'Master password'),True)
    if pin_mode is not None:
        master.setPlaceholderText('4 digits (or 4–64 characters)')
    again=field('Confirm PIN' if pin_mode is not None else 'Confirm',True) if new else None
    if pin_mode is not None and again is not None:
        again.setPlaceholderText('Enter the PIN again')
    remember=QCheckBox('Remember this device for Autofill')
    f.addRow(remember)
    if pin_mode is not None:
        def toggle_mode(checked):
            first_label=f.labelForField(master)
            second_label=f.labelForField(again)
            if checked:
                if first_label:first_label.setText('PIN or unlock code')
                if second_label:second_label.setText('Confirm PIN')
                hint.setText('Create a 4-digit PIN or 4–64 character code. The system keyring protects it on this device. No recovery if the keyring is lost. Add a master password later as backup.')
                master.setPlaceholderText('4 digits (or 4–64 characters)')
                if again:again.setPlaceholderText('Enter the PIN again')
            else:
                if first_label:first_label.setText('Master password')
                if second_label:second_label.setText('Confirm master password')
                hint.setText('Create a master password of 14–256 characters. No reset or recovery. After unlocking, you can set up a 4-digit PIN on this device.')
                master.setPlaceholderText('14–256 characters')
                if again:again.setPlaceholderText('Enter the master password again')
        pin_mode.toggled.connect(toggle_mode)
        password_mode.toggled.connect(lambda checked:toggle_mode(not checked))
        toggle_mode(True)
    warning=label('Anyone using your unlocked device can fill saved logins.')
    forget=QPushButton('Forget this device')
    f.addRow(forget)
    def toggle():
        active=device.enabled(device_file)
        forget.setVisible(active)
        remember.setVisible(not active or failed)
        if active:warning.setText('Autofill is enabled. Managing logins still requires your unlock.')
    def revoke():
        try:device.forget(device_file)
        except OSError:
            warning.setText('Could not turn off device access.');return
        remember.setChecked(False)
        toggle()
        warning.setText('Device access removed. Your saved passwords are unchanged.')
    forget.clicked.connect(revoke)
    toggle()
    if failed:hint.setText('Device unlock unavailable. Use your password or PIN.')
    go=QPushButton('Create vault' if new else 'Unlock')
    f.addRow(go)
    timer=QTimer(d)
    timer.setSingleShot(True)
    state={}
    expires_at={'value':0.0}
    auto_seconds=_autolock_seconds()

    def clear_session():
        _SESSION.pop(str(path),None)
        state.clear()

    def remember_session():
        expires_at['value']=time.time()+auto_seconds
        _SESSION[str(path)]={'key':state['key'],'items':state['items'],'doc':state['doc'],'expires':expires_at['value']}

    def lock_dialog():
        clear_session()
        d.reject()

    timer.timeout.connect(lock_dialog)

    # Reuse an unlocked in-memory session inside the configured auto-lock
    # window to avoid repeated unlock prompts.  The key is never written.
    cached=_SESSION.get(str(path))
    if cached and cached.get('expires',0)>time.time() and path.exists() and not failed:
        state.update(key=cached['key'],items=cached['items'],doc=cached['doc'])
        expires_at['value']=cached['expires']
    else:
        _SESSION.pop(str(path),None)

    def show_unlocked():
        nonlocal auto_seconds
        for e in [go,master,again,remember,warning,forget,option_box]:
            if e is not None:
                try:f.setRowVisible(e,False)
                except (TypeError,AttributeError):e.hide()
        remaining=max(1,int((expires_at['value']-time.time())*1000))
        timer.start(remaining)
        hint.setText('Select an account or enter a new one. Auto-lock after '+_autolock_label(auto_seconds)+'.')
        search=field('Find login')
        rows=QListWidget()
        def filter_rows(term):
            for i in range(rows.count()):
                row=rows.item(i)
                row.setHidden(term.casefold() not in row.text().casefold())
            if rows.currentItem() and rows.currentItem().isHidden():rows.setCurrentRow(-1)
        search.textChanged.connect(filter_rows)
        f.addRow(rows)
        user=field('Username')
        secret=field('Password',True)
        protect_note=label('Saved logins are encrypted locally. Vault changes need your current password or PIN.')
        protect_note.hide()
        def say(text):
            protect_note.setText(text)
            protect_note.show()
        def reload():
            search.clear();rows.clear()
            for s,u,p in state['items']:rows.addItem(s+'   '+u)
        def choose(i):
            if i>=0:
                s,u,p=state['items'][i]
                user.setText(u);secret.setText(p)
                hint.setText('Selected '+s if s==site else 'Different site. Open that site to update or fill.')
        rows.currentRowChanged.connect(choose)
        reload()
        def commit(entries):
            if not state:return False
            doc=json.loads(json.dumps(state['doc']))
            doc['data']=_data_blob(state['key'],entries,doc['id'])
            try:save_doc(path,doc)
            except OSError as exc:
                hint.setText(str(exc));return False
            state['doc']=doc
            state['items']=entries
            remember_session()
            return True
        def save():
            u,p=user.text().strip(),secret.text()
            if rows.currentRow()>=0 and state['items'][rows.currentRow()][0]!=site:
                hint.setText('Select New first to add a different site.');return
            if not site or not u or not p or site!=origin(parent.view().url()):
                hint.setText('Check the site, username and password.');return
            entries=[r for r in state['items'] if r[:2]!=[site,u]]
            if len(entries)!=len(state['items']) and QMessageBox.question(d,'Replace password','Replace this saved login?')!=QMessageBox.StandardButton.Yes:return
            if not state:return
            if commit(entries+[[site,u,p]]):
                reload();rows.setCurrentRow(rows.count()-1);hint.setText('Saved locally.')
        def delete():
            i=rows.currentRow()
            if i<0:return
            if QMessageBox.question(d,'Remove login','Delete the selected login?')!=QMessageBox.StandardButton.Yes or not state:return
            if commit(state['items'][:i]+state['items'][i+1:]):
                user.clear();secret.clear();reload()
        def fill():
            i=rows.currentRow()
            if i<0 or state['items'][i][0]!=site or not site or site!=origin(parent.view().url()):
                hint.setText('Select a saved login for this exact site.');return
            script=Path(__file__).with_name('fill.js').read_text()
            args=','.join(json.dumps(v) for v in state['items'][i])
            d.accept()
            parent.view().page().runJavaScript('('+script+')('+args+')',1,
                lambda ok:parent.statusBar().showMessage('Login filled' if ok else 'No matching visible login form.',4000))
        def import_file():
            import csv
            from PyQt6.QtWidgets import QFileDialog
            file,_=QFileDialog.getOpenFileName(d,'Choose browser password export','','CSV files (*.csv *.CSV)',options=QFileDialog.Option.DontUseNativeDialog)
            if not file or not state:return
            try:added,skipped=import_rows(file,state['items'])
            except (ValueError,OSError,csv.Error):
                hint.setText('Use a UTF-8 CSV under 8 MB with URL, username and password columns.')
                return
            if not added:
                hint.setText(f'No new HTTPS logins. Skipped {skipped}.');return
            if QMessageBox.question(d,'Import logins',f'Add {len(added)} logins to this device? Skipped {skipped} duplicate or unsupported rows. Existing passwords stay unchanged.')!=QMessageBox.StandardButton.Yes or not state:return
            if commit(state['items']+added):
                reload();hint.setText(f'Imported {len(added)}. Remove the unencrypted CSV after checking your logins.')

        def confirm_current():
            raw=path.read_bytes()
            dlg=QDialog(d)
            dlg.setWindowTitle('Confirm current unlock')
            dlg.setMinimumWidth(390)
            box=QVBoxLayout(dlg)
            info=QLabel('Enter your current master password or PIN before changing vault protection. Saved logins stay unchanged.')
            info.setWordWrap(True);box.addWidget(info)
            field_now=QLineEdit();field_now.setEchoMode(QLineEdit.EchoMode.Password)
            field_now.setPlaceholderText('Current master password or PIN')
            box.addWidget(field_now)
            note=QLabel('');note.setWordWrap(True);box.addWidget(note)
            row=QHBoxLayout();box.addLayout(row)
            cancel=QPushButton('Cancel');okay=QPushButton('Continue')
            row.addWidget(cancel);row.addWidget(okay)
            result={'ok':False}
            def submit():
                try:
                    rk,items,_,used=authenticate(raw,field_now.text(),path)
                except Locked as exc:
                    note.setText(str(exc));field_now.clear();return
                except VaultError as exc:
                    note.setText(str(exc));field_now.clear();return
                except ValueError:
                    note.setText('Incorrect password or PIN.');field_now.clear();return
                if rk!=state.get('key') or items!=state.get('items'):
                    note.setText('The vault changed. Close and unlock again.');field_now.clear();return
                result['ok']=True
                field_now.clear();dlg.accept()
            cancel.clicked.connect(dlg.reject)
            okay.clicked.connect(submit)
            field_now.returnPressed.connect(submit)
            dlg.exec()
            return result['ok']

        def secret_dialog(title,instructions,label1,label2,validator):
            dlg=QDialog(d)
            dlg.setWindowTitle(title)
            dlg.setMinimumWidth(420)
            box=QVBoxLayout(dlg)
            info=QLabel(instructions);info.setWordWrap(True);box.addWidget(info)
            form=QFormLayout();box.addLayout(form)
            one=QLineEdit();one.setEchoMode(QLineEdit.EchoMode.Password)
            two=QLineEdit();two.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow(label1,one);form.addRow(label2,two)
            note=QLabel('');note.setWordWrap(True);box.addWidget(note)
            buttons=QHBoxLayout();box.addLayout(buttons)
            cancel=QPushButton('Cancel');saveb=QPushButton('Save')
            buttons.addWidget(cancel);buttons.addWidget(saveb)
            result={'value':None}
            def submit():
                first,second=one.text(),two.text()
                if first!=second:
                    note.setText('Both entries must match.');two.clear();return
                try:validator(first)
                except ValueError as exc:
                    note.setText(str(exc));return
                result['value']=first
                one.clear();two.clear();dlg.accept()
            cancel.clicked.connect(dlg.reject)
            saveb.clicked.connect(submit)
            two.returnPressed.connect(submit)
            dlg.exec()
            return result['value']

        def change_password():
            if not confirm_current():return
            has_password='password' in state['doc']['wraps']
            title='Change master password' if has_password else 'Add master password'
            instructions=('Enter a new master password of 14–256 characters. Saved logins stay unchanged. Your PIN still works if one is set. Use the new master password the next time you unlock on another device.' if has_password else
                          'Add a master password of 14–256 characters as a recovery unlock for this vault. Your PIN still works. Saved logins stay unchanged.')
            def validate(value):check_password(value)
            value=secret_dialog(title,instructions,'New master password','Confirm new master password',validate)
            if value is None:return
            try:
                updated=set_password_doc(state['doc'],state['key'],value)
                save_doc(path,updated)
            except (OSError,ValueError) as exc:
                say(str(exc));return
            state['doc']=updated
            remember_session()
            refresh_protection_status()
            say('Master password changed. Use the new master password next time you unlock.' if has_password else 'Master password added. Use it as backup if the PIN or system keyring is unavailable.')

        protect_status=QLabel('')
        protect_status.setWordWrap(True)
        protect_status.setTextFormat(Qt.TextFormat.PlainText)
        def refresh_protection_status():
            wraps=state.get('doc',{}).get('wraps',{})
            pin_ok=credential_store.available(path)
            if 'pin' in wraps:
                pin_state='enabled on this device' if pin_ok else 'enabled, but system keyring unavailable'
            else:
                pin_state='not set' if pin_ok else 'unavailable (no secure system keyring)'
            pwd_state='set (backup)' if 'password' in wraps else 'not set'
            protect_status.setText('Unlock protection: 4-digit PIN — '+pin_state+
                                   '  •  Master password — '+pwd_state)
            pin_button.setText('Change PIN…' if 'pin' in wraps else 'Set up 4-digit PIN…')
            pin_button.setEnabled(pin_ok or 'pin' in wraps)
            if not pin_ok and 'pin' not in wraps:
                pin_button.setToolTip(credential_store.reason(path))
            else:
                pin_button.setToolTip('PIN unlock uses a random key in the system keyring. Saved logins stay encrypted.')

        def change_pin():
            if not credential_store.available(path):
                say('PIN unlock unavailable. '+credential_store.reason(path)+' Master password protection stays active. Encryption was not weakened.')
                return
            if not confirm_current():return
            has_pin='pin' in state['doc']['wraps']
            title='Change PIN unlock' if has_pin else 'Set up 4-digit PIN unlock'
            instructions=('Enter a new 4-digit PIN (or a 4–64 character code). The PIN works only on this device because a random key is stored in the system keyring. Saved passwords stay unchanged. Keep your master password as backup.' if has_pin else
                          'Enter a 4-digit PIN (or a 4–64 character code). It works only on this device because a random key is stored in the system keyring. Saved passwords stay unchanged. A master password can be added as backup.')
            def validate(value):check_pin(value)
            value=secret_dialog(title,instructions,'New 4-digit PIN','Confirm PIN',validate)
            if value is None:return
            old_pepper=state['doc']['wraps'].get('pin',{}).get('pepper_id')
            try:
                updated,new_pepper=set_pin_doc(state['doc'],state['key'],value,path)
            except (OSError,ValueError) as exc:
                say(str(exc));return
            try:save_doc(path,updated)
            except OSError as exc:
                credential_store.delete(path,new_pepper)
                say(str(exc));return
            if old_pepper and old_pepper!=new_pepper:
                credential_store.delete(path,old_pepper)
            state['doc']=updated
            remember_session()
            refresh_protection_status()
            say('PIN unlock changed. Use the new PIN next time you unlock on this device.' if has_pin else '4-digit PIN unlock enabled on this device. Use your PIN next time, or your master password as backup.')

        def remove_pin():
            if 'pin' not in state['doc']['wraps']:return
            if not confirm_current():return
            try:
                updated,old_pepper=remove_pin_doc(state['doc'])
                save_doc(path,updated)
            except (OSError,ValueError) as exc:
                say(str(exc));return
            if old_pepper:credential_store.delete(path,old_pepper)
            state['doc']=updated
            remember_session()
            refresh_protection_status()
            say('PIN unlock removed. Unlock with your master password.')

        # Explicit PIN and master password controls. The PIN is wrapped by
        # the OS keyring pepper; these actions never rewrite saved logins.
        protect_box=QGroupBox('PIN and master password')
        protect_layout=QVBoxLayout(protect_box)
        status_holder=QWidget()
        status_layout=QVBoxLayout(status_holder)
        status_layout.setContentsMargins(0,0,0,0)
        status_layout.addWidget(protect_status)
        protect_layout.addWidget(status_holder)
        button_grid=QGridLayout()
        button_grid.setHorizontalSpacing(6)
        button_grid.setVerticalSpacing(6)
        pwd_button=QPushButton('Change master password…' if 'password' in state['doc']['wraps'] else 'Add master password backup…')
        pwd_button.setAutoDefault(False);pwd_button.clicked.connect(change_password)
        pin_button=QPushButton('Set up 4-digit PIN…')
        pin_button.setAutoDefault(False);pin_button.clicked.connect(change_pin)
        remove_button=None
        if 'pin' in state['doc']['wraps']:
            remove_button=QPushButton('Remove PIN')
            remove_button.setAutoDefault(False);remove_button.clicked.connect(remove_pin)
        button_grid.addWidget(pin_button,0,0)
        button_grid.addWidget(pwd_button,0,1)
        if remove_button is not None:button_grid.addWidget(remove_button,1,0)
        protect_layout.addLayout(button_grid)
        f.addRow(protect_box)
        refresh_protection_status()
        auto_row=QHBoxLayout()
        auto_row.addWidget(QLabel('Auto-lock'))
        auto_combo=QComboBox()
        for label_text,seconds in [('1 minute',60),('2 minutes',120),('5 minutes',300),('10 minutes',600),('30 minutes',1800)]:
            auto_combo.addItem(label_text,seconds)
        current=max(0,auto_combo.findData(auto_seconds))
        auto_combo.setCurrentIndex(current)
        def auto_changed(index):
            nonlocal auto_seconds
            value=auto_combo.itemData(index)
            if value is None:return
            auto_seconds=int(value)
            QSettings('Aegis','Browser').setValue('vaultAutoLock',auto_seconds)
            if state:
                remember_session()
                timer.start(auto_seconds*1000)
                hint.setText('Auto-lock set to '+_autolock_label(auto_seconds)+'.')
        auto_combo.currentIndexChanged.connect(auto_changed)
        auto_row.addWidget(auto_combo,1)
        f.addRow(auto_row)
        imp=QPushButton('Import passwords from browser CSV…')
        imp.clicked.connect(import_file)
        f.addRow(imp)
        buttons=QGridLayout()
        buttons.setHorizontalSpacing(6);buttons.setVerticalSpacing(6)
        def generate():
            secret.setText(''.join(secrets.choice(string.ascii_letters+string.digits+'!@#$%_-') for _ in range(24)))
            hint.setText('Generated. Save it before using it.')
        actions=[('New',lambda:(rows.setCurrentRow(-1),user.clear(),secret.clear())),('Generate',generate),('Show / hide',lambda:secret.setEchoMode(QLineEdit.EchoMode.Normal if secret.echoMode()==QLineEdit.EchoMode.Password else QLineEdit.EchoMode.Password)),('Save',save),('Delete',delete),('Fill',fill),('Lock',lock_dialog)]
        for index,(title,fn) in enumerate(actions):
            b=QPushButton(title);b.setAutoDefault(False);b.clicked.connect(fn)
            b.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
            buttons.addWidget(b,index//4,index%4)
        f.addRow(buttons)
        if quick and site and parent.view()==view and origin(view.url())==site:
            search.setText(site)
            matches=[i for i,r in enumerate(state['items']) if r[0]==site]
            if quick=='fill':
                if len(matches)==1:
                    rows.setCurrentRow(matches[0])
                    fill()
                else:
                    hint.setText('Select an account and click Fill.' if matches else 'No matching login. Enter your credentials on the page and use Save login.')
            elif quick=='save':
                def offer(pair):
                    if not state or not d.isVisible() or view!=parent.view() or origin(view.url())!=site:return
                    if not isinstance(pair,list) or len(pair)!=2 or not all(isinstance(v,str) and v for v in pair):
                        hint.setText('Enter both fields before choosing Save login, or save manually here.')
                        return
                    user.setText(pair[0]);secret.setText(pair[1])
                    if QMessageBox.question(d,'Save login?',f'Save this login locally for {site}?')==QMessageBox.StandardButton.Yes and state:
                        save()
                        if state and [site,pair[0],pair[1]] in state['items']:d.accept()
                script=Path(__file__).with_name('fill.js').read_text()
                view.page().runJavaScript('('+script+')('+json.dumps(site)+',null,null,"save")',1,offer)

    def enter():
        password=master.text()
        use_pin=bool(pin_mode is not None and pin_mode.isChecked())
        if new:
            try:
                if password!=again.text():
                    raise ValueError('Both entries must match.')
                if use_pin:
                    check_pin(password)
                    doc,rk=make_doc([],pin=password,path=path)
                else:
                    check_password(password)
                    doc,rk=make_doc([],password=password,path=path)
                save_doc(path,doc)
            except (ValueError,OSError) as exc:
                hint.setText(str(exc));return
            state.update(key=rk,items=[],doc=doc)
        else:
            try:raw=path.read_bytes()
            except OSError:
                hint.setText('Could not read the vault.');return
            try:
                rk,items,doc,used=authenticate(raw,password,path)
            except Locked as exc:
                hint.setText(str(exc));return
            except (VaultError,ValueError) as exc:
                master.clear();hint.setText(str(exc) if str(exc) else 'Incorrect password or PIN.');return
            migrated=False
            if doc is None:
                # RC15 vault: upgrade atomically to the RC16 key-wrapped
                # format.  The original file stays intact until commit.
                try:
                    doc,rk=make_doc(items,password=password,path=path)
                    save_doc(path,doc)
                except (ValueError,OSError) as exc:
                    hint.setText('Could not upgrade the vault safely. No changes were made. '+str(exc));return
                migrated=True
            state.update(key=rk,items=items,doc=doc)
            if migrated and device.enabled(device_file):
                try:device.save(device_file,rk)
                except OSError:pass
        master.clear()
        if again:again.clear()
        if remember.isChecked():
            try:device.save(device_file,state['key'])
            except OSError:
                device._session[device_file]=state['key']
                QMessageBox.information(d,'Session only','System key storage is unavailable. Autofill will remember this unlock until Aevora closes. On Linux, check secret-tool and your desktop keyring.')
        remember_session()
        show_unlocked()

    go.clicked.connect(enter)
    master.returnPressed.connect(enter)
    if again:again.returnPressed.connect(enter)

    def inactive(status):
        if status!=Qt.ApplicationState.ApplicationActive:
            _SESSION.pop(str(path),None)
            try:d.reject()
            except RuntimeError:pass
    app=QApplication.instance()
    app.applicationStateChanged.connect(inactive)
    if state:
        show_unlocked()
        timer.start(max(1,int((expires_at['value']-time.time())*1000)))
    try:d.exec()
    finally:
        try:app.applicationStateChanged.disconnect(inactive)
        except (RuntimeError,TypeError):pass
        state.clear()
        lock.unlock()
