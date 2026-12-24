from aegis import *
from PyQt6.QtTest import QTest
from PyQt6.QtCore import QPoint
import tempfile
import aegis
folder=tempfile.TemporaryDirectory()
aegis.QSettings=lambda *a:QSettings(folder.name+'/prefs.ini',QSettings.Format.IniFormat)
app=QApplication(['Aegis'])
aegis.QSettings().setValue('startup',False)
w=Window()
w.resize(1000,700)
w.show()
v=w.new(False)
base=Page.acceptNavigationRequest
Page.acceptNavigationRequest=lambda p,u,k,m:True if p is v.page() and u.scheme()=='data' else base(p,u,k,m)
v.setHtml("""<button style="position:fixed;inset:0" onclick="window.open('about:blank','signin','width=360,height=480')">Sign in</button>
<script>onmessage=e=>document.title=e.data</script>""",QUrl('https://claude.ai/'))
QTest.qWait(800)
print('start',v.url().host(),w.tabs.count(),flush=True)
count=w.tabs.count()
QTest.mouseClick(v.focusProxy(),Qt.MouseButton.LeftButton,pos=QPoint(50,50))
QTest.qWait(550)
print('after',w.tabs.count(),flush=True)
assert w.tabs.count()==count+1
child=w.view()
assert w.check_login.isVisible()
w.prefs.setValue('aiCompat',True)
w.apply_settings()
google=QUrl('https://accounts.google.com/signin/oauth/id')
attr=QWebEngineSettings.WebAttribute.ReadingFromCanvasEnabled
w.site_settings(child,google)
assert child.settings().testAttribute(attr)
w.site_settings(child,QUrl('https://other.invalid'))
assert not child.settings().testAttribute(attr)
from types import SimpleNamespace
from PyQt6.QtWebEngineCore import QWebEngineUrlRequestInfo
def filtered(raw,src=google):
    hits=[]
    w.guard.interceptRequest(SimpleNamespace(requestUrl=lambda:QUrl(raw),firstPartyUrl=lambda:src,
        resourceType=lambda:QWebEngineUrlRequestInfo.ResourceType.ResourceTypeXhr,
        block=hits.append,setHttpHeader=lambda *args:None))
    return bool(hits)
probe='https://play.google.com/log?format=json'
assert not filtered(probe)
assert filtered(probe,QUrl('https://other.invalid'))
assert filtered('https://www.google-analytics.com/analytics.js')
assert filtered('http://accounts.google.com/gsi/log')
assert not google_popup_request(google,QUrl('https://accounts.google.com.example.org/'))
w.guard.ai=False
assert filtered(probe)
w.guard.ai=True
child.page().runJavaScript("console.error('Storage fixture-secret')")
QTest.qWait(200)
w.check_login.click()
QTest.qWait(400)
box=app.activeModalWidget()
assert box and 'opener connected' in box.text() and 'fixture-secret' not in box.text()
print(box.text(),flush=True)
assert 'Storage 1' in box.text() and 'Allowed • Logging or connectivity 1' in box.text()
assert 'Popup profile Private' in box.text() and 'Claude cookies allowed' in box.text()
assert 'Popup request Other' in box.text()
assert 'Claude sign-in cookie events added ' in box.text()
assert 'Claude sign-in cookie' in box.text()
assert any(b.text()=='Reset Claude sign-in' for b in box.buttons())
box.accept()
assert child.page().profile()==v.page().profile()
child.page().runJavaScript("window.opener.postMessage('test-result','*');window.close()")
QTest.qWait(700)
assert filtered(probe)
print('end',v.title(),w.tabs.count(),flush=True)
assert v.title()=='test-result' and w.tabs.count()==count and w.view() is v
from PyQt6.QtWebEngineCore import QWebEngineUrlRequestInterceptor
class Capture(QWebEngineUrlRequestInterceptor):
    def __init__(self):
        super().__init__()
        self.methods=[]
    def interceptRequest(self,info):
        if info.requestUrl().scheme()=='https':
            self.methods.append((info.requestUrl().host(),info.requestUrl().path(),bytes(info.requestMethod())))
            info.block(True)
capture=Capture()
w.profile.setUrlRequestInterceptor(capture)
v.setHtml("""<form action="https://accounts.google.com/gsi/transform" method="post" target="_blank">
<input type="hidden" name="fixture" value="test">
<button style="position:fixed;inset:0">Test</button></form>""",QUrl('https://claude.ai/'))
QTest.qWait(550)
QTest.mouseClick(v.focusProxy(),Qt.MouseButton.LeftButton,pos=QPoint(50,50))
QTest.qWait(600)
print('Captured locally',capture.methods,flush=True)
assert ('accounts.google.com','/gsi/transform',b'POST') in capture.methods
print(list(w.view().page().steps),flush=True)
assert 'Google Accounts • Access denied (-10)' in w.view().page().steps
assert all("https:" not in x and "transform" not in x for x in w.view().page().steps)
w.close()
QTest.qWait(150)
print('Popup test passed')
