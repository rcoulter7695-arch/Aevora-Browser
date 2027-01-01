from aegis import *
from passwords import *
import passwords as pwmod
from PyQt6.QtCore import QTimer
from PyQt6.QtTest import QTest
from tempfile import TemporaryDirectory
temp=TemporaryDirectory()
os.environ['XDG_DATA_HOME']=temp.name
os.environ['XDG_CONFIG_HOME']=temp.name
# Windows uses APPDATA/LOCALAPPDATA for the vault location.
os.environ['APPDATA']=temp.name
os.environ['LOCALAPPDATA']=temp.name
from PyQt6.QtCore import QStandardPaths
QStandardPaths.writableLocation=staticmethod(lambda *a: temp.name+'/data')
app=QApplication(['AegisTest'])
salt=os.urandom(16)
pw='mock passphrase 9843'
k=derive(pw,salt)
raw=seal(k,salt,[['https://example.org','sample','secret-value']])
assert b'secret-value' not in raw and unlock(pw,raw)[1][0][2]=='secret-value'
for p,data in [('wrong',raw),(pw,raw[:-1]+bytes([raw[-1]^1]))]:
    try:unlock(p,data)
    except ValueError:continue
    raise AssertionError()
assert origin(QUrl('https://example.org/a'))=='https://example.org'
assert origin(QUrl('http://example.org'))==''
assert origin(QUrl('https://example.org:8443'))=='https://example.org:8443'
QSettings('Aegis','Browser').setValue('startup',False)
w=Window();w.show()
v=w.view()
Page.acceptNavigationRequest=lambda self,url,t,m:url.scheme()=='data'
v.setHtml('<input type=email><input type=password>',QUrl('https://example.org/login'))
QTest.qWait(500)
def click(d,t):next(b for b in d.findChildren(QPushButton) if b.text()==t).click()
def create():
 d=app.activeModalWidget()
 for e in d.findChildren(QLineEdit):e.setText(pw)
 click(d,'Create vault')
 d.findChildren(QLineEdit)[-2].setText('user')
 click(d,'Generate')
 click(d,'Save')
 assert d.findChild(QListWidget).count()==1
 click(d,'Lock')
QTimer.singleShot(100,create);w.passwords()
def fill():
 d=app.activeModalWidget()
 d.findChildren(QLineEdit)[0].setText(pw)
 click(d,'Unlock')
 d.findChild(QListWidget).setCurrentRow(0)
 click(d,'Fill')
pwmod.lock_all();QTimer.singleShot(100,fill);w.passwords()
result=[]
QTest.qWait(300)
v.page().runJavaScript("document.querySelector('input[type=password]').value.length",result.append)
QTest.qWait(300)
assert result==[24],result

print('Vault tests passed')
csvpath=Path(temp.name)/'test.csv'
csvpath.write_text('\ufeffname,url,username,password,note\r\nx,https://Example.org/login,alice,"a,b""c","multi\nline"\r\nx,https://example.org/,alice,new,\nx,http://example.org/,bob,p,\n',encoding='utf-8')
assert import_rows(csvpath,[])==([['https://example.org','alice','a,b"c']],2)
assert import_rows(csvpath,[['https://example.org','alice','keep']])==([],3)
csvpath.write_text('"url","username","password","httpRealm"\n"https://example.org:8443","test","pass",""',encoding='utf-8')
assert import_rows(csvpath,[])[0]==[['https://example.org:8443','test','pass']]
print('CSV tests passed')

from PyQt6.QtWidgets import QFileDialog
QFileDialog.getOpenFileName=lambda *args,**kwargs:(str(csvpath),'')
QMessageBox.question=lambda *args,**kwargs:QMessageBox.StandardButton.Yes
def import_test():
 d=app.activeModalWidget()
 d.findChildren(QLineEdit)[0].setText(pw)
 click(d,'Unlock')
 click(d,'Import passwords from browser CSV…')
 assert d.findChild(QListWidget).count()==2
 click(d,'Lock')
pwmod.lock_all();QTimer.singleShot(100,import_test);w.passwords()
pwmod.lock_all();QTimer.singleShot(100,import_test);w.passwords()
print('UI import and duplicate checks passed')
def fixture(html):
 v.setHtml(html,QUrl('https://login.invalid/login'))
 QTest.qWait(400)
def js(code):
 out=[]
 v.page().runJavaScript(code,1,out.append)
 QTest.qWait(150)
 return out[0]
def quicklogin():
 d=app.activeModalWidget()
 d.findChildren(QLineEdit)[0].setText(pw)
 click(d,'Unlock')
fixture('<form method=post><input type=email value="someone@example.org"><input type=password value="demo-password"></form>')
pwmod.lock_all()
w.activateWindow();QTest.qWait(100);w.probe_login();QTest.qWait(200);assert w.prompt.isVisible();QTimer.singleShot(100,quicklogin);click(w.prompt,'Save login…')
fixture('<form method=post><input type=email><input type=password></form>')
pwmod.lock_all()
w.activateWindow();QTest.qWait(100);w.probe_login();QTest.qWait(200);assert w.prompt.isVisible();QTimer.singleShot(100,quicklogin);click(w.prompt,'Autofill')
assert js("document.querySelector('input[type=password]').value==='demo-password'")
script='('+Path('AppDir/usr/app/fill.js').read_text()+')("https://login.invalid","someone@example.org","changed")'
assert js(script)==False
fixture('<form action="https://other.invalid/" method=post><input type=email><input type=password></form>')
assert js(script)==False
fixture('<form><input type=email><input type=password></form>')
assert js(script.replace('https://login.invalid','https://other.invalid'))==False
import device_unlock as dev
store={}
def fake(action,ident,value=None):
    if action=='store':store[ident]=value
    if action=='clear':store.pop(ident,None)
    if action=='lookup':
        if ident not in store:raise OSError()
        return store[ident]
dev.service=fake
if os.name=='nt':
    # Windows protects the device key with DPAPI instead of a keyring.
    protected={}
    def fake_dpapi(data,protect):
        if protect:
            token=os.urandom(8)
            protected[token]=bytes(data)
            return token
        if data not in protected:raise OSError()
        return protected[data]
    dev.dpapi=fake_dpapi
else:
    protected=store
def enable():
 d=app.activeModalWidget()
 d.findChild(QCheckBox).setChecked(True)
 quicklogin()
pwmod.lock_all();QTimer.singleShot(100,enable);manage(w,'fill')
QTest.qWait(300)
assert js("document.querySelector('input[type=password]').value==='demo-password'")
assert protected and not dev._session
fixture('<form><input type=email><input type=password></form>')
pwmod.lock_all()
manage(w,'fill')
QTest.qWait(300)
assert js("document.querySelector('input[type=password]').value==='demo-password'")
def forget_test():
 d=app.activeModalWidget()
 click(d,'Forget this device')
 d.reject()
pwmod.lock_all();QTimer.singleShot(100,forget_test);manage(w)
if os.name=='nt':
    # DPAPI has no central store to clear; forgetting removes the file.
    assert not (Path(temp.name)/'data'/'autofill-v1.bin').exists()
else:
    assert not store
print('Remembered fill and revocation passed with simulated device protection')
print('Quick save, autofill, existing password and origin guards passed')

w.close()
QTimer.singleShot(100,app.quit);app.exec()
