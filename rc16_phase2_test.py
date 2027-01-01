# Copyright © 2026 Randall Coulter — GPL-3.0
"""RC16 Phase 2 tests: decision cache, conditional filter refresh, scriptlets,
and embedded YouTube ad handling. Uses synthetic fixtures only."""
import json
import os
import stat
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TEMP = tempfile.mkdtemp(prefix='aevora-rc16-phase2-')
os.environ['HOME'] = TEMP
os.environ['XDG_CONFIG_HOME'] = TEMP + '/config'
os.environ['XDG_DATA_HOME'] = TEMP + '/data'
os.environ['XDG_CACHE_HOME'] = TEMP + '/cache'
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QUrl, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWebEngineCore import (QWebEngineProfile, QWebEnginePage,
                                   QWebEngineScript)
from PyQt6.QtWebEngineWidgets import QWebEngineView
app = QApplication(['AevoraRC16Phase2Test'])
import update

# --- filter parsing and scriptlet cache ------------------------------------
filters = (ROOT / 'desktop' / 'filters.txt').read_text(encoding='utf8')
rules = update.load_scriptlet_rules(filters)
assert len(rules) >= 40, len(rules)
assert any(r[2] == 'set' and r[3][0] == 'Navigator.prototype.globalPrivacyControl' for r in rules)
assert any(r[2] == 'rmnt' for r in rules)
assert rules == update.load_scriptlet_rules(filters), 'scriptlet cache mismatch'
assert update.SCRIPTLET_CACHE.is_file()

# --- conditional list fetch (HTTP fixture only) ----------------------------
state = {'etag': '"v1"', 'data': b'[Adblock Plus 2.0]\n' + b'! rule\n' * 20000, 'hits': 0}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def do_GET(self):
        state['hits'] += 1
        if self.path == '/bad.txt':
            self.send_response(200)
            self.send_header('Content-Length', '9')
            self.end_headers()
            self.wfile.write(b'bad list\n')
            return
        if self.headers.get('If-None-Match') == state['etag']:
            self.send_response(304)
            self.end_headers()
            return
        data = state['data']
        self.send_response(200)
        self.send_header('ETag', state['etag'])
        self.send_header('Content-Type', 'text/plain')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

srv = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = 'http://127.0.0.1:%d' % srv.server_address[1]
lists_dir = Path(TEMP) / 'lists'
cache = lists_dir / 'easylist.txt'
etag = lists_dir / 'easylist.etag'
data1, changed1 = update._fetch_list(base + '/easylist.txt', cache, etag)
assert changed1 is True and data1 == state['data'] and cache.read_bytes() == state['data']
data2, changed2 = update._fetch_list(base + '/easylist.txt', cache, etag)
assert changed2 is False and data2 == state['data']
state['etag'] = '"v2"'
state['data'] = b'[Adblock Plus 2.0]\n' + b'! changed\n' * 20000
data3, changed3 = update._fetch_list(base + '/easylist.txt', cache, etag)
assert changed3 is True and data3 == state['data']
try:
    update._fetch_list(base + '/bad.txt', cache, etag)
except ValueError:
    pass
else:
    raise AssertionError('bad filter list accepted')
assert cache.read_bytes() == state['data'], 'bad download replaced cached list'
srv.shutdown()

# --- Guard decision cache --------------------------------------------------
from aegis import Guard
g = Guard(None)
site = QUrl('https://www.youtube.com/watch?v=fixture')
ad = QUrl('https://www.google-analytics.com/analytics.js')
assert g.denies(ad, site, 'script') is True
assert g.denies(ad, site, 'script') is True
assert len(g._decisions) == 1
# A direct guard setting change must not reuse an old decision.
g.youtube = False
g.enabled = False
assert g.denies(ad, site, 'script') is False
g.enabled = True
g.youtube = True
g.clear_cache()
assert not g._decisions

# --- scriptlet injection fixture -------------------------------------------
def js(view, code, timeout=5000):
    out = []
    view.page().runJavaScript(code, lambda x: out.append(x))
    for _ in range(timeout // 10):
        if out:
            return out[0]
        QTest.qWait(10)
    raise AssertionError('JavaScript timed out: ' + code[:80])

profile = QWebEngineProfile()
script = QWebEngineScript()
script.setName('Phase 2 scriptlet fixture')
script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
script.setRunsOnSubFrames(True)
fixture_rules = [
    [['example.test'], [], 'set', ['Navigator.prototype.globalPrivacyControl', 'false']],
    [['example.test'], [], 'set', ['navigator.globalPrivacyControl', 'false']],
    [['example.test'], [], 'set-local-storage-item', ['aevora-key', '1']],
    [['example.test'], [], 'rmnt', ['script', '"ad-marker"']],
]
source = (ROOT / 'desktop' / 'scriptlets.js').read_text(encoding='utf8')
source += '\nAevoraScriptlets(' + json.dumps(fixture_rules) + ');\n'
script.setSourceCode(source)
profile.scripts().insert(script)
view = QWebEngineView()
view.setPage(QWebEnginePage(profile, view))
view.resize(500, 350)
view.show()
view.setHtml('<html><body><script>"ad-marker";window.ran=1;</script><script>window.after=1;</script></body></html>',
             QUrl('https://example.test/'))
QTest.qWait(650)
assert js(view, 'navigator.globalPrivacyControl') is False
assert js(view, "localStorage.getItem('aevora-key')") == '1'
assert js(view, "document.querySelectorAll('script').length") == 1
assert js(view, 'window.after') == 1
# Rules must not apply to an unrelated host.
view.setHtml('<html><body><script>"ad-marker";window.ran=1;</script><script>window.after=1;</script></body></html>',
             QUrl('https://other.test/'))
QTest.qWait(650)
assert js(view, "document.querySelectorAll('script').length") == 2
assert js(view, "localStorage.getItem('aevora-key')") is None
view.close()
view.deleteLater()

# --- embedded YouTube fixture (synthetic, no remote media) -----------------
yt_profile = QWebEngineProfile()
yt_script = QWebEngineScript()
yt_script.setName('Phase 2 YouTube fixture')
yt_script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
yt_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
yt_script.setRunsOnSubFrames(True)
yt_script.setSourceCode((ROOT / 'desktop' / 'youtube.js').read_text(encoding='utf8'))
yt_profile.scripts().insert(yt_script)
yt_view = QWebEngineView()
yt_view.setPage(QWebEnginePage(yt_profile, yt_view))
yt_view.resize(640, 360)
yt_view.show()
yt_view.setHtml('''<html><body><div id="movie_player" class="html5-video-player ad-showing">
<video></video></div><script>
window.ytInitialPlayerResponse={videoDetails:{videoId:"fixture",lengthSeconds:"600"},
adPlacements:[1],playerAds:[1],adSlots:[1],streamingData:{id:"keep"}};
const clip=document.querySelector("video");
clip.playbackRate=1.25;
Object.defineProperties(clip,{duration:{value:20,configurable:true},readyState:{value:3}});
</script></body></html>''', QUrl('https://www.youtube.com/embed/fixture'))
QTest.qWait(700)
assert js(yt_view, 'ytInitialPlayerResponse.adPlacements.length+ytInitialPlayerResponse.playerAds.length+ytInitialPlayerResponse.adSlots.length') == 0
assert js(yt_view, 'ytInitialPlayerResponse.streamingData.id') == 'keep'
assert js(yt_view, 'document.querySelector("video").muted')
assert js(yt_view, 'document.querySelector("video").playbackRate') == 16
assert js(yt_view, '!!window.__aegisVideo062')
assert js(yt_view, 'document.querySelector("video").getAttribute("data-aegis-ad")') == 'fast'
# Restore the normal speed even when YouTube resets playbackRate during the
# switch back to content.
js(yt_view, 'document.querySelector("video").playbackRate=1;document.querySelector("#movie_player").classList.remove("ad-showing")')
QTest.qWait(250)
assert js(yt_view, '!document.querySelector("video").muted && document.querySelector("video").playbackRate===1.25')
assert js(yt_view, 'getComputedStyle(document.querySelector("video")).opacity==="1" && !document.querySelector("video").hasAttribute("data-aegis-ad")')
# An unskippable or unknown-duration ad restores the black-screen and muted
# fallback while keeping its Skip Ad control visible.
js(yt_view, '''document.querySelector("#movie_player").insertAdjacentHTML('beforeend','<button id="skip-ad" class="ytp-ad-skip-button-modern">Skip Ad</button>');document.querySelector("#movie_player").classList.add("ad-showing");window.ytInitialPlayerResponse.videoDetails.lengthSeconds="20";''')
QTest.qWait(250)
assert js(yt_view, 'document.querySelector("video").getAttribute("data-aegis-ad")') == 'watch'
assert js(yt_view, 'getComputedStyle(document.querySelector("video")).opacity==="0" && document.querySelector("video").muted')
assert js(yt_view, 'getComputedStyle(document.getElementById("skip-ad")).visibility==="visible" && getComputedStyle(document.getElementById("skip-ad")).display!=="none" && getComputedStyle(document.getElementById("skip-ad")).pointerEvents!=="none"')
js(yt_view, 'document.querySelector("#movie_player").classList.remove("ad-showing")')
QTest.qWait(200)
assert js(yt_view, '!document.querySelector("video").muted && document.querySelector("video").playbackRate===1.25')
yt_view.close()
yt_view.deleteLater()
print('RC16 Phase 2 tests passed: conditional filter refresh, Guard decision cache, scriptlets, embedded YouTube ads')
