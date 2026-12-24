"""Startup, homepage, ad-blocking and session restoration checks."""
import os,tempfile,json
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from aegis import *
from PyQt6.QtCore import QSettings,QUrl
from PyQt6.QtWebEngineCore import QWebEngineProfile
app=QApplication(['SessionTest'])
tmp=tempfile.TemporaryDirectory()
def isolated(*args):return QSettings(tmp.name+'/prefs.ini',QSettings.Format.IniFormat)
import aegis
aegis.QSettings=isolated
p=isolated()
p.setValue('startupHomeRC14',True)

# Homepage default, validation and persistence.
assert home_url(p)==HOME
p.setValue('home','http://insecure.example/')
assert home_url(p)==HOME
p.setValue('home','')
assert home_url(p)==HOME
p.setValue('home','https://custom.example/')
assert home_url(p)==home_url(p)=='https://custom.example/'
p.setValue('startup',False)

# Private session (remember off): private tabs must not enter session data.
p.setValue('remember',False)
p.setValue('restoreSession',True)
p.sync()
w=Window()
assert w.profile.isOffTheRecord()
w.new(False,url='https://private.example/a')
w.new(False,url='https://private.example/b')
assert w.tabs.count()==3
w.close()
assert not p.value('sessionTabs') or json.loads(p.value('sessionTabs'))==[]
# A new private window neither restores nor leaks the saved homepage fallback.
w2=Window()
assert w2.tabs.count()==1
assert w2.view().page().requestedUrl()!=QUrl('https://private.example/a')
# Home button opens the configured homepage.
w2.home()
assert w2.view().page().requestedUrl()==QUrl('https://custom.example/')
# Removing the homepage exemption keeps normal ad blocking active.
assert not hasattr(w2.guard,'home')
assert w2.guard.denies(QUrl('https://www.google-analytics.com/analytics.js'),QUrl('https://duckduckgo.com/'),'script')
assert w2.guard.denies(QUrl('https://www.google-analytics.com/analytics.js'),QUrl('https://custom.example/'),'script')
assert w2.guard.denies(QUrl('http://custom.example/'),QUrl('https://custom.example/'),'mainframe')
assert not valid('http://custom.example/')
w2.close()

# Saved session (remember on): save normal tabs only; skip private tabs.
p.setValue('remember',True)
p.setValue('restoreSession',True)
p.setValue('startup',False)
p.setValue('home','https://custom.example/')
p.remove('sessionTabs')
p.sync()
w3=Window()
assert not w3.profile.isOffTheRecord()
w3.new(False,url='https://saved.example/one')
w3.new(False,url='https://saved.example/two')
private=QWebEngineProfile(w3)
private.trusted=frozenset()
pt=w3.new(False,profile=private)
pt.setUrl(QUrl('https://private.example/secret'))
assert private.isOffTheRecord()
w3.close()
saved=json.loads(p.value('sessionTabs'))
assert saved==['https://saved.example/one','https://saved.example/two'],saved
assert not any('private.example' in u for u in saved)
# Saved homepage survived the close.
assert p.value('home')=='https://custom.example/'
w4=Window()
assert w4.tabs.count()==2
urls=[w4.tabs.widget(i).page().requestedUrl().toString() for i in range(w4.tabs.count())]
assert urls==saved,urls
assert w4.guard.denies(QUrl('https://www.google-analytics.com/analytics.js'),QUrl('https://custom.example/'),'script')
w4.close()

# Turning session restoration off removes saved data.
p.setValue('restoreSession',False)
p.setValue('sessionTabs','["https://old.example/"]')
p.sync()
w5=Window()
w5.new(False,url='https://new.example/')
w5.close()
assert not p.value('sessionTabs')

# Legacy RC13/early RC14 profile: saved startup=false and a saved homepage.
# The first launch after upgrade moves it to the homepage once.
import shutil
legacy_dir=tempfile.TemporaryDirectory()
legacy_path=legacy_dir.name+'/prefs.ini'
shutil.copy(tmp.name+'/prefs.ini',legacy_path)
def legacy_settings(*args):return QSettings(legacy_path,QSettings.Format.IniFormat)
aegis.QSettings=legacy_settings
lp=legacy_settings()
for key in ('startupHomeRC14','sessionTabs'):lp.remove(key)
lp.setValue('windowControls078',True)
lp.setValue('startup',False)
lp.setValue('newtab',False)
lp.setValue('restoreSession',False)
lp.setValue('home','https://legacy-home.example/')
lp.setValue('startupWindow','Maximized')
lp.sync()
w6=Window()
assert w6.tabs.count()==1
assert w6.view().page().requestedUrl()==QUrl('https://legacy-home.example/'),w6.view().page().requestedUrl()
assert lp.value('startup',True,type=bool) is True
assert lp.value('startupHomeRC14',False,type=bool) is True
w6.close()
# After the one-time migration, a deliberate later false value is respected.
lp.setValue('startup',False)
lp.remove('sessionTabs')
lp.sync()
w7=Window()
assert w7.view().page().requestedUrl().isEmpty()
w7.close()
print('Homepage, ad blocking and private-session checks passed')
