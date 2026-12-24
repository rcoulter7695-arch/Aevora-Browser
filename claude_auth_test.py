"""Offline regression tests for Claude sign-in cookie diagnostics and reset.

These tests use the real Qt WebEngine cookie store in an isolated profile.
They do not contact Claude or Google and do not use real credentials.
"""
import os,tempfile
base=tempfile.mkdtemp(prefix='aegis-claude-auth-')
for key,name in [('XDG_DATA_HOME','data'),('XDG_CACHE_HOME','cache'),('XDG_CONFIG_HOME','config')]:
    os.environ[key]=os.path.join(base,name)
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import json
from PyQt6.QtCore import QSettings,QUrl
from PyQt6.QtNetwork import QNetworkCookie
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
import aegis
from aegis import google_signin_flow,callback_params,claude_cookie_domain,Window,Page

folder=tempfile.TemporaryDirectory()
aegis.QSettings=lambda *a:QSettings(folder.name+'/prefs.ini',QSettings.Format.IniFormat)
app=QApplication(['Aegis'])
prefs=aegis.QSettings()
prefs.setValue('startup',False)
prefs.setValue('remember',True)
prefs.setValue('memoryDefault080',True)
prefs.setValue('aiCompat',True)
prefs.setValue('rule',0)
prefs.sync()

# Flow labels: fixed strings only, never query values.
custom='https://accounts.google.com/o/oauth2/v2/auth?redirect_uri=https%3A%2F%2Fclaude.ai%2Flogin%2Fpopup-google-auth&state=secret-state&code_challenge=secret'
gis='https://accounts.google.com/o/oauth2/v2/auth?gsiwebsdk=gis_attributes&redirect_uri=gis_transform&state=secret-state'
other='https://accounts.google.com/o/oauth2/v2/auth?redirect_uri=https%3A%2F%2Fgithub.com%2Flogin'
assert google_signin_flow(QUrl(custom))=='Claude custom popup'
assert google_signin_flow(QUrl(gis))=='Google Identity Services'
assert google_signin_flow(QUrl(other))=='Google sign-in'
assert google_signin_flow(QUrl('https://accounts.google.com/v3/signin/identifier'))=='Google sign-in'
assert google_signin_flow(QUrl('https://example.org/'))=='Other'
for label in [google_signin_flow(QUrl(custom)),google_signin_flow(QUrl(gis))]:
    assert 'secret' not in label and 'http' not in label

# Callback diagnostics: only key names, never code/state values.
callback='https://claude.ai/login/popup-google-auth?code=fixture-secret&state=page:secret'
assert callback_params(QUrl(callback))=='code,state'
assert 'secret' not in callback_params(QUrl(callback))
assert callback_params(QUrl('https://claude.ai/login/popup-google-auth?error=return_refused'))=='error'
assert callback_params(QUrl('https://claude.ai/login/popup-google-auth'))=='none'
assert callback_params(QUrl('https://claude.ai/login?code=x&state=y'))==''
assert callback_params(QUrl('https://example.org/login/popup-google-auth?code=x&state=y'))==''
for host in ('claude.ai','.claude.ai','www.claude.ai','claude.com','.claude.com','sso.claude.com','platform.claude.com'):
    assert claude_cookie_domain(host),host
for host in ('accounts.google.com','example.org','claude.ai.evil.invalid','claude.com.evil.invalid','notclaude.com'):
    assert not claude_cookie_domain(host),host

# Cookie lifecycle and safe per-site reset on the real saved profile cookie store.
prefs.setValue('marks',json.dumps({'https://example.org/':'Keep bookmark'}))
prefs.sync()
w=Window()
assert not w.profile.isOffTheRecord()
view=w.new(False)
page=view.page()
original=Page.acceptNavigationRequest
Page.acceptNavigationRequest=lambda p,u,k,m:True if p is page and u.scheme()=='data' else original(p,u,k,m)
view.setHtml('<p>Claude cookie fixture</p>',QUrl('https://claude.ai/'))
QTest.qWait(800)
jar=w.profile.cookieStore()
assert jar is w.jar

def add_cookie(name,value,domain,path='/'):
    c=QNetworkCookie(name.encode(),value.encode())
    if not name.startswith('__Host-'):
        c.setDomain(domain)
    c.setPath(path)
    c.setSecure(True)
    jar.setCookie(c,QUrl('https://'+domain.lstrip('.')+'/'))

add_cookie('__Host-google-start','page:fixture', 'claude.ai')
add_cookie('sessionKey','fixture-session','claude.ai')
add_cookie('__cf_bm','fixture-cloudflare','.claude.ai')
add_cookie('unrelated_cookie','keep','example.org')
add_cookie('SID','keep-google','accounts.google.com')
QTest.qWait(800)

def names(known):
    return {(domain,path,name) for domain,path,name in known}

identities=names(w.cookies)
start=[x for x in identities if x[2]==b'__Host-google-start']
assert start and start[0][0] in ('claude.ai','.claude.ai'),identities
assert any(kind=='added' for kind,_ in w.profile.auth_events)
assert any(x[2]==b'unrelated_cookie' for x in identities)
assert any(x[2]==b'SID' for x in identities)

# Missing-cookie condition: remove only the start cookie, as on a failed callback.
target=QNetworkCookie(b'__Host-google-start')
target.setDomain('claude.ai')
target.setPath('/')
target.setSecure(True)
jar.deleteCookie(target)
QTest.qWait(500)
assert not any(x[2]==b'__Host-google-start' for x in w.cookies)
assert any(kind=='removed' for kind,_ in w.profile.auth_events)
assert any(x[2]==b'sessionKey' for x in w.cookies)

# A fresh sign-in writes a new start cookie and the lifecycle tracker records it.
add_cookie('__Host-google-start','page:fresh','claude.ai')
QTest.qWait(500)
assert any(x[2]==b'__Host-google-start' for x in w.cookies)
added=sum(1 for kind,_ in w.profile.auth_events if kind=='added')
assert added>=2,list(w.profile.auth_events)

# Safe per-site reset removes only Claude cookies; unrelated site and Google
# session cookies, bookmarks and settings remain.
view=w.view()
removed=w.reset_claude_auth(w.profile,[view])
assert removed>=3,removed
QTest.qWait(700)
left=names(w.cookies)
assert not any(claude_cookie_domain(domain) for domain,path,name in left),left
assert any(name==b'unrelated_cookie' and domain.lstrip('.')=='example.org' for domain,path,name in left),left
assert any(name==b'SID' and domain.lstrip('.')=='accounts.google.com' for domain,path,name in left),left
assert json.loads(w.prefs.value('marks'))=={'https://example.org/':'Keep bookmark'}
assert w.prefs.value('remember',False,type=bool) is True
assert w.prefs.value('aiCompat',False,type=bool) is True
assert not w.profile.auth_marks
assert any(kind=='removed' for kind,_ in w.profile.auth_events)
w.close()
QTest.qWait(200)
print('Claude sign-in cookie diagnostics and safe reset tests passed')
