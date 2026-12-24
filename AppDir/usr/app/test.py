from import_test import check
check()
from aegis import *
from PyQt6.QtCore import QTimer
app=QApplication(['Aegis'])
from tempfile import TemporaryDirectory
testdir=TemporaryDirectory()
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,testdir.name)
import aegis
def isolated(*args):return QSettings(testdir.name+'/prefs.ini',QSettings.Format.IniFormat)
aegis.QSettings=isolated
isolated().setValue('remember',True)
w=Window()
assert w.profile.isOffTheRecord()
assert w.profile.httpCacheType()==QWebEngineProfile.HttpCacheType.MemoryHttpCache
assert w.profile.persistentCookiesPolicy()==QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies
from types import SimpleNamespace
L=QWebEngineLoadingInfo
def example_load(status,code,domain):
    return load_result(SimpleNamespace(status=lambda:status,errorCode=lambda:code,errorDomain=lambda:domain))
assert example_load(L.LoadStatus.LoadStoppedStatus,-3,L.ErrorDomain.InternalErrorDomain)=='Stopped or replaced'
assert example_load(L.LoadStatus.LoadFailedStatus,-202,L.ErrorDomain.CertificateErrorDomain)=='Certificate failure (-202)'
assert example_load(L.LoadStatus.LoadFailedStatus,403,L.ErrorDomain.HttpStatusCodeDomain)=='HTTP status failure (403)'
assert blank_page(QUrl('about:blank#fixture'))
assert not blank_page(QUrl('about:srcdoc#fixture'))
assert not blank_page(QUrl('https://example.com/#about:blank'))
chat=QUrl('https://chatgpt.com/')
claude=QUrl('https://claude.ai/')
config=QUrl('https://statsig.anthropic.com/v1/initialize')
verify=QUrl('https://challenges.cloudflare.com/')
assert w.guard.denies(config,claude,'xhr')
assert not w.guard.denies(chat,chat,'mainframe')
assert not w.guard.denies(claude,claude,'mainframe')
w.prefs.setValue('aiCompat',True)
w.apply_settings()
assert not w.guard.denies(config,claude,'xhr')
assert w.guard.denies(config,chat,'xhr')
assert w.guard.denies(config,QUrl('https://claude.ai.example.com/'),'xhr')
claude_com=QUrl('https://claude.com/login')
assert ai_site(QUrl('https://claude.com/'))=='claude.ai'
assert ai_site(QUrl('https://www.claude.com/'))=='claude.ai'
assert ai_site(QUrl('https://sso.claude.com/'))=='claude.ai'
assert ai_site(QUrl('https://claude.com.evil.invalid/')) is None
assert login_page(QUrl('https://claude.com/login'))
assert login_page(QUrl('https://claude.com/oauth/authorize'))
assert not login_page(QUrl('http://claude.com/login'))
assert not w.guard.denies(config,claude_com,'xhr')
assert not w.guard.denies(QUrl('https://assets-proxy.anthropic.com/x.js'),claude_com,'script')
assert not w.guard.denies(QUrl('https://sso.claude.com/login'),claude_com,'script')
assert w.guard.denies(config,QUrl('https://claude.com.evil.invalid/'),'xhr')
assert not ai_resource(chat,QUrl('https://auth.openai.com.invalid/'))
assert not ai_resource(chat,QUrl('http://auth.openai.com'))
assert not ai_resource(QUrl('https://chatgpt.com:441/'),verify)
assert w.guard.denies(QUrl('https://www.google-analytics.com/analytics.js'),chat,'script')
request=SimpleNamespace(thirdParty=True,firstPartyUrl=chat,origin=verify)
assert w.cookie_policy(request)
gsi=QUrl('https://accounts.google.com/gsi/transform')
google_req=SimpleNamespace(thirdParty=True,firstPartyUrl=claude,origin=gsi)
assert w.cookie_policy(google_req)
assert consent_resource(gsi,QUrl('https://accounts.google.com/_/signin/batchexecute'))
assert consent_resource(gsi,QUrl('https://www.gstatic.com/_/signin/script.js'))
assert not consent_resource(gsi,QUrl('https://www.gstatic.com.evil.test/_/signin/script.js'))
assert not consent_resource(gsi,QUrl('https://accounts.google.com/gsi/log'))
assert consent_resource(gsi,QUrl('https://accounts.google.com/v3/signin/identifier'))
assert consent_resource(gsi,QUrl('https://accounts.google.com/v3/signin/challenge/pwd'))
assert not consent_resource(gsi,QUrl('https://www.google-analytics.com/analytics.js'))
assert not consent_resource(claude,gsi)
claude_com_req=SimpleNamespace(thirdParty=True,firstPartyUrl=QUrl('https://claude.com/login'),origin=gsi)
assert w.cookie_policy(claude_com_req)
assert not w.guard.denies(gsi,claude,'subframe')
for bad in ['https://accounts.google.com.example.org','http://accounts.google.com','https://accounts.google.com:8080']:
    assert not w.cookie_policy(SimpleNamespace(thirdParty=True,firstPartyUrl=claude,origin=QUrl(bad)))
assert not w.cookie_policy(SimpleNamespace(thirdParty=True,firstPartyUrl=QUrl('https://other.invalid'),origin=QUrl('https://accounts.google.com/gsi/log')))
w.prefs.setValue('rule',2)
w.apply_settings()
assert not w.cookie_policy(request)
assert not w.cookie_policy(google_req)
w.prefs.setValue('rule',0)
w.prefs.setValue('aiCompat',False)
w.apply_settings()
# CAPTCHA/Cloudflare verification helper cookies stay allowed without AI mode.
assert w.cookie_policy(request)
assert not w.cookie_policy(SimpleNamespace(thirdParty=True,firstPartyUrl=chat,origin=QUrl('https://statsig.anthropic.com/v1/initialize')))
assert w.cookie_policy(google_req)
for third in ['https://accounts.google.com/gsi/log','https://accounts.google.com:444/gsi/transform','http://accounts.google.com/gsi/transform','https://www.google-analytics.com/analytics.js','https://accounts.google.com.example.org/gsi/transform']:
    assert not w.cookie_policy(SimpleNamespace(thirdParty=True,firstPartyUrl=QUrl('https://other.invalid'),origin=QUrl(third))),third
assert w.cookie_policy(SimpleNamespace(thirdParty=True,firstPartyUrl=QUrl('https://other.invalid'),origin=QUrl('https://accounts.google.com/o/oauth2/auth')))
assert w.cookie_policy(SimpleNamespace(thirdParty=True,firstPartyUrl=QUrl('https://www.youtube.com'),origin=QUrl('https://accounts.youtube.com/accounts/SetSID')))
assert not w.cookie_policy(SimpleNamespace(thirdParty=True,firstPartyUrl=QUrl('https://other.invalid'),origin=QUrl('https://accounts.youtube.com.evil.invalid/')))
for bad_first in ['http://other.invalid','https://user@other.invalid','https://other.invalid:444']:
    assert not w.cookie_policy(SimpleNamespace(thirdParty=True,firstPartyUrl=QUrl(bad_first),origin=QUrl('https://accounts.google.com/gsi/transform'))),bad_first
assert set(PROTECTION_PRESETS)=={'Balanced','Strict','Maximum'}
assert PROTECTION_PRESETS['Maximum']['js'] is False and PROTECTION_PRESETS['Strict']['js'] is True
assert all(v['ads'] and v['ytfilter'] for v in PROTECTION_PRESETS.values())
print('AI site filter scope and block-all override passed')

w.show_startup()
assert w.isMaximized() and not w.isFullScreen()
w.toggle_fullscreen()
assert w.isFullScreen() and not w.exit_full.isHidden()
w.exit_full.click()
assert w.isMaximized() and not w.isFullScreen()
for mode in ('Windowed','Maximized','Full screen'):
    w.prefs.setValue('startupWindow',mode)
    w.show_startup()
    assert w.isFullScreen()==(mode=='Full screen')
    assert w.isMaximized()==(mode=='Maximized')
    if mode=='Windowed':
        w.toggle_fullscreen()
        assert w.isFullScreen()
        w.toggle_fullscreen()
        assert not w.isMaximized() and not w.isFullScreen()
w.showNormal()
print('Startup modes and fullscreen toggle passed')
buttons={(b.property('command') or b.text()):b for b in w.findChildren(QPushButton)}
assert 'VPN' not in buttons
assert [a.text() for a in buttons['Video'].menu().actions()]==['Aevora Player (beta)','Open in mpv']
import vault
assert vault.os.path.exists(vault.certifi.where())
sample=vault.account('https://test.invalid','test','test-only passphrase')
assert vault.decrypt(sample[3],vault.encrypt(sample[3],w.snapshot()))==w.snapshot()
def verify_cloud():
    d=app.activeModalWidget()
    assert len(d.findChildren(QLineEdit))==4
    d.reject()
QTimer.singleShot(50,verify_cloud)
w.cloud_dialog()

assert w.view().page().requestedUrl()==QUrl(HOME)
assert valid(HOME) and not valid('http://example.com')
def check_scroll():
    from PyQt6.QtWidgets import QScrollArea
    from PyQt6.QtTest import QTest
    d=app.activeModalWidget()
    assert d.screen().availableGeometry().contains(d.frameGeometry())
    d.resize(440,320)
    QTest.qWait(60)
    scroll=d.findChild(QScrollArea)
    bar=scroll.verticalScrollBar()
    assert bar.maximum()>0
    footer=d.findChild(QDialogButtonBox)
    start=footer.pos()
    bar.setValue(bar.maximum())
    QTest.qWait(60)
    about=next(b for b in d.findChildren(QPushButton) if b.text()=='About Aevora')
    assert not about.visibleRegion().isEmpty()
    for button in footer.buttons():
        assert not button.visibleRegion().isEmpty()
    assert footer.pos()==start and footer.y()>=scroll.geometry().bottom()
    print('Scrolled to About with fixed Save and Cancel',flush=True)
    d.reject()
QTimer.singleShot(100,check_scroll)
w.settings_dialog()
def accept_settings():
    d=app.activeModalWidget()
    d.findChild(QSpinBox).setValue(120)
    next(b for b in d.findChildren(QCheckBox) if b.text()=="YouTube sign-in compatibility").setChecked(True)
    d.findChild(QLineEdit).setText('https://example.org/')
    d.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
QTimer.singleShot(10,accept_settings)
w.settings_dialog()
assert isolated().value('home')=='https://example.org/' and w.zoom==1.2
v=w.view()
v.url=lambda:QUrl('https://example.org/')
QInputDialog.getText=lambda *a,**k:('Example',True)
w.star()
assert json.loads(isolated().value('marks'))=={'https://example.org/':'Example'}
def check_bookmarks():
    d=app.activeModalWidget()
    assert d.findChild(QListWidget).count()==1
    d.reject()
QTimer.singleShot(10,check_bookmarks)
w.bookmarks()
del v.url
w.show()
def verify_license():
    from PyQt6.QtWidgets import QTextBrowser
    d=app.activeModalWidget()
    content=d.findChild(QTextBrowser).toPlainText()
    assert '© 2026 Randall Coulter' in content and 'GNU GENERAL PUBLIC LICENSE' in content
    d.accept()
def verify_about():
    d=app.activeModalWidget()
    labels=[label.text() for label in d.findChildren(QLabel)]
    assert 'Created by Randall Coulter' in labels and '1.0.0 RC15' in labels
    QTimer.singleShot(50,verify_license)
    next(b for b in d.findChildren(QPushButton) if b.text()=='Copyright and licenses').click()
    d.accept()
def open_about():
    d=app.activeModalWidget()
    QTimer.singleShot(50,verify_about)
    next(b for b in d.findChildren(QPushButton) if b.text()=='About Aevora').click()
    d.reject()
QTimer.singleShot(50,open_about)
w.settings_dialog()
assert w.profile.isOffTheRecord()
assert not w.profile.settings().testAttribute(QWebEngineSettings.WebAttribute.ReadingFromCanvasEnabled)
assert destination('http://example.org').scheme()=='https'
assert destination('two words').host()=='duckduckgo.com'
for bad in ('file:///tmp/a','javascript:alert(1)','https://user@example.org'):
    assert destination(bad) is None
source=QUrl('https://example.org')
for url,expected in [('http://example.org',True),('https://example.org/main.js',False),
                     ('https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js',True),
                     ('https://www.google-analytics.com/analytics.js',True)]:
    assert w.guard.denies(QUrl(url),source,'script')==expected,url
class Sample:
    def resourceType(self):
        from PyQt6.QtWebEngineCore import QWebEngineUrlRequestInfo
        return QWebEngineUrlRequestInfo.ResourceType.ResourceTypeScript
    def requestUrl(self): return QUrl('https://example.org/main.js')
    def firstPartyUrl(self): return source
    def setHttpHeader(self,name,value): self.header=(name,value)
sample=Sample()
w.guard.interceptRequest(sample)
assert sample.header==(b'Sec-GPC', b'1')
w.new(False)  # No live homepage request racing the local session fixture.
from PyQt6.QtWidgets import QComboBox
def save_standard():
    d=app.activeModalWidget()
    d.findChildren(QComboBox)[0].setCurrentText('Remember logins')
    QTimer.singleShot(50,lambda:app.activeModalWidget().accept())
    d.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
QTimer.singleShot(50,save_standard)
w.privacy()
assert w.prefs.value('remember',False,type=bool)
from types import SimpleNamespace
for first,origin,expected in [
    ('https://www.youtube.com','https://accounts.google.com',True),
    ('https://accounts.google.com','https://www.youtube.com',True),
    ('https://example.org','https://accounts.google.com',False),
    ('https://www.youtube.com','https://accounts.google.com.evil.invalid',False),
    ('https://www.youtube.com','https://ads.google.com',False),
    ('http://www.youtube.com','https://accounts.google.com',False)]:
    req=SimpleNamespace(firstPartyUrl=QUrl(first),origin=QUrl(origin),thirdParty=True)
    assert not cookie_allowed(req,False)
    assert cookie_allowed(req,True)==expected
assert cookie_allowed(SimpleNamespace(thirdParty=False),False)
assert w.profile.isOffTheRecord()
assert w.view().page().profile()==w.profile
assert w.profile.settings().testAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled)
assert w.tabs.count()==2
from PyQt6.QtCore import QEventLoop
assert w.prefs.value('ytlogin',False,type=bool) and hasattr(w,'video_script')
v=w.view()
# Permit only the local fixture's data navigation in this test page.
# Qt uses a data: first party for setHtml. Map only this synthetic fixture to its HTTPS base.
def fixture_filter(req):
    if req.firstPartyUrl.scheme()=="data" and req.origin.host()=="video.invalid":
        return cookie_allowed(SimpleNamespace(firstPartyUrl=QUrl("https://video.invalid"),origin=req.origin,thirdParty=False),True)
    return cookie_allowed(req,True)
w.profile.cookieStore().setCookieFilter(fixture_filter)
original=Page.acceptNavigationRequest
Page.acceptNavigationRequest=lambda self,u,k,m:u.scheme()=='data' or original(self,u,k,m)
for i in (1,2):
    results=[]
    loop=QEventLoop()
    def done(value):
        results.append(value)
        loop.quit()
    def loaded(ok):
        if not ok:done('failed')
        else:v.page().runJavaScript("document.cookie+'|'+localStorage.getItem('fixture')",done)
    v.loadFinished.connect(loaded)
    html="<script>document.cookie='fixture=active; Path=/; Secure';localStorage.setItem('fixture','active')</script>" if i==1 else '<p>Second video</p>'
    v.setHtml(html,QUrl('https://video.invalid/watch?v='+str(i)))
    QTimer.singleShot(5000,loop.quit)
    loop.exec()
    v.loadFinished.disconnect(loaded)
    assert results==['fixture=active|active'],(i,results)
Page.acceptNavigationRequest=original
print('Same tab session passed')
w.remove(1)
assert w.tabs.count()==1
QTimer.singleShot(300,w.close)
app.exec()
print('Passed')
