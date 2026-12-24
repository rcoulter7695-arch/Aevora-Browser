"""Live offscreen regression test for the Claude missing-cookie callback.

Uses the real claude.ai login page in an isolated saved profile. It never
selects a Google account and uses a fixture authorization code. It reproduces
Claude's HTTP 204 callback when __Host-google-start is missing, checks the new
diagnostics, and verifies a scoped reset plus a fresh callback.
"""
import os,tempfile
base=tempfile.mkdtemp(prefix='aegis-claude-live-')
for key,name in [('XDG_DATA_HOME','data'),('XDG_CACHE_HOME','cache'),('XDG_CONFIG_HOME','config')]:
    os.environ[key]=os.path.join(base,name)
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from urllib.parse import urlparse,parse_qs
from PyQt6.QtCore import QSettings,QUrl,QTimer,QEventLoop,QPoint,Qt
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from PyQt6.QtNetwork import QNetworkCookie
import aegis

folder=tempfile.TemporaryDirectory()
aegis.QSettings=lambda *a:QSettings(folder.name+'/prefs.ini',QSettings.Format.IniFormat)
app=QApplication(['Aegis'])
p=aegis.QSettings()
for key,value in [('startup',False),('remember',True),('memoryDefault080',True),('aiCompat',True),('rule',0)]:
    p.setValue(key,value)
p.sync()
w=aegis.Window()
w.resize(1000,700)
w.show()
requests=[];captured=[]
original_open=w.open_link
def capture_open(req,opener):
    requests.append(req.requestedUrl().toString())
    result=original_open(req,opener)
    if w.tabs.count()>1:captured.append(w.view())
    return result
w.open_link=capture_open
closed_traces=[]
original_close=w.close_signin
def capture_close(child,opener):
    try:closed_traces.append(list(child.page().nav_trace))
    except RuntimeError:pass
    return original_close(child,opener)
w.close_signin=capture_close

def wait(ms):
    loop=QEventLoop();QTimer.singleShot(ms,loop.quit);loop.exec()
def js(page,code):
    out=[];loop=QEventLoop()
    page.runJavaScript(code,0,lambda value:(out.append(value),loop.quit()))
    QTimer.singleShot(3000,loop.quit);loop.exec()
    return out[0] if out else None
def click_google(view):
    target=js(view.page(),"(()=>{let b=Array.from(document.querySelectorAll('button,a')).find(e=>/google/i.test((e.innerText||e.getAttribute('aria-label')||'')));if(!b)return null;let r=b.getBoundingClientRect();return {x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)}})()")
    assert target,'Google button not found'
    QTest.mouseClick(view.focusProxy(),Qt.MouseButton.LeftButton,pos=QPoint(target['x'],target['y']))
    wait(2500)
def open_custom(view):
    """Open a custom Claude popup; retry if Claude serves Google Identity Services."""
    for _ in range(6):
        requests.clear();captured.clear()
        click_google(view)
        url=requests[0] if requests else ''
        query=parse_qs(urlparse(url).query)
        popup=captured[-1] if captured else None
        if query.get('redirect_uri')==['https://claude.ai/login/popup-google-auth'] and popup is not None:
            return url,query['state'][0],popup
        if w.tabs.count()>1 and w.view() is not view:
            w.close_signin(w.view(),view)
        wait(600);view.reload();wait(6000)
    raise AssertionError('Claude did not open the custom Google popup')
def opener_cookie(view):
    return js(view.page(),"document.cookie") or ''

view=w.new(False)
view.setUrl(QUrl('https://claude.ai/login'))
wait(8000)
# First attempt: capture the popup, then remove only the start marker to
# reproduce the missing-cookie condition.
url,state,popup=open_custom(view)
assert aegis.google_signin_flow(QUrl(url))=='Claude custom popup'
assert '__Host-google-start=' in opener_cookie(view)
assert any(kind=='added' for kind,_ in w.profile.auth_events)
target=QNetworkCookie(b'__Host-google-start')
target.setDomain('claude.ai');target.setPath('/');target.setSecure(True)
w.profile.cookieStore().deleteCookie(target)
wait(700)
assert '__Host-google-start=' not in opener_cookie(view)
assert any(kind=='removed' for kind,_ in w.profile.auth_events)
popup.page().runJavaScript(
    "location.assign('https://claude.ai/login/popup-google-auth?code=fixture_code&state=%s')"%state)
wait(5000)
trace=list(popup.page().nav_trace)
assert any('claude.ai/login/popup-google-auth' in line and 'Stopped or replaced' in line
           and 'callback params code,state' in line for line in trace),trace
assert any(w.tabs.widget(i) is popup for i in range(w.tabs.count()))

# Scoped reset clears Claude cookies/storage only, then a fresh popup has a
# new marker and the callback loads with HTTP 200.
removed=w.reset_claude_auth(w.profile,[view,popup])
assert removed>=1,removed
wait(700)
assert not any(aegis.claude_cookie_domain(domain) for domain,path,name in w.cookies),w.cookies
w.close_signin(popup,view)
view.setUrl(QUrl('https://claude.ai/login'))
wait(8000)
url,state,popup=open_custom(view)
assert aegis.google_signin_flow(QUrl(url))=='Claude custom popup'
assert '__Host-google-start=' in opener_cookie(view)
popup.page().runJavaScript(
    "location.assign('https://claude.ai/login/popup-google-auth?code=fixture_code&state=%s')"%state)
wait(6000)
if any(w.tabs.widget(i) is popup for i in range(w.tabs.count())):
    trace=list(popup.page().nav_trace)
else:
    trace=closed_traces[-1] if closed_traces else []
assert any('claude.ai/login/popup-google-auth' in line and ' • Loaded' in line for line in trace),trace
assert '__Host-google-start=' not in opener_cookie(view)
w.close();wait(300)
print('Claude missing-cookie callback and scoped reset live test passed')
