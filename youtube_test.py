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
def js(view,script):
    out=[]
    view.page().runJavaScript(script,out.append)
    for i in range(100):
        if out:return out[0]
        QTest.qWait(10)
    raise AssertionError('JavaScript timed out')
# All documents are in-memory fixtures. No remote video requests.
fixture="""<div id="movie_player" class="html5-video-player">
<video id="clip"></video>
<div class="ytp-ad-player-overlay" id="ad-overlay"><div class="ytp-ad-player-overlay-layout" id="ad-layout">
<button class="ytp-ad-skip-button-modern" id="ad-skip" disabled onclick="window.bad=true">Skip Ad</button>
</div></div>
<div class="ytp-skip-ad-button-container">
<button hidden onclick="window.bad=true">Hidden</button>
<button disabled onclick="window.bad=true">Disabled</button>
<button onclick="window.skipped++">Skip</button></div></div>
<ytd-companion-slot-renderer id="promo">Ad</ytd-companion-slot-renderer>
<script>window.skipped=0;window.bad=false;clip.playbackRate=1.25;</script>"""
for host,enabled in [('www.youtube.com',True),('m.youtube.com',True),('www.youtube.com.example.org',False)]:
    v.setHtml(fixture,QUrl('https://'+host+'/watch?v=fixture'))
    QTest.qWait(600)
    assert js(v,'!!window.__aegisVideo062')==enabled,host
    assert js(v,'skipped===0 && !clip.muted && clip.playbackRate===1.25')
    assert js(v,'getComputedStyle(promo).display==="none"')==enabled
    js(v,'movie_player.classList.add("ad-showing")')
    QTest.qWait(400)
    assert js(v,'!bad && window.skipped===%s && clip.muted===%s'%(int(enabled),str(enabled).lower())),host
    # The ad player overlay and Skip Ad control must stay visible. A previous
    # cosmetic rule hid the overlay and removed the user's skip control.
    assert js(v,'getComputedStyle(document.getElementById("ad-overlay")).display!=="none"'),host
    assert js(v,'getComputedStyle(document.getElementById("ad-layout")).display!=="none"'),host
    assert js(v,'getComputedStyle(document.getElementById("ad-skip")).visibility==="visible"'),host
    if enabled:
        assert js(v,'clip.hasAttribute("data-aegis-ad") && getComputedStyle(clip).opacity==="0"'),host
        assert js(v,'clip.muted && getComputedStyle(document.getElementById("ad-overlay")).opacity!=="0"'),host
    else:
        assert js(v,'!clip.hasAttribute("data-aegis-ad") && !clip.muted'),host
    js(v,"document.querySelector('.ytp-skip-ad-button-container').remove();movie_player.insertAdjacentHTML('beforeend','<button class=ytp-skip-ad-button-mobile onclick=window.skipped++>Next</button>')")
    QTest.qWait(200)
    assert js(v,'!bad && skipped==='+str(2*int(enabled))),host
    js(v,'movie_player.classList.remove("ad-showing")')
    QTest.qWait(350)
    assert js(v,'!clip.muted && !clip.hasAttribute("data-aegis-ad") && getComputedStyle(clip).opacity==="1" && clip.playbackRate===1.25'),host
    print(host,'passed')

# Consecutive videos, a mid-roll ad, and a legitimate video that must stay
# visible/unmuted. Also simulates a fresh page (restart) with a new script run.
for label, url in [('signed-out watch','https://www.youtube.com/watch?v=firstVideo01'),
                   ('signed-in watch','https://www.youtube.com/watch?v=secondVideo2')]:
    v.setHtml(fixture,QUrl(url))
    QTest.qWait(450)
    assert js(v,'!!window.__aegisVideo062 && !clip.muted && clip.playbackRate===1.25')
    # Legitimate video: no ad class means no black screen and no mute.
    assert js(v,'!clip.hasAttribute("data-aegis-ad") && getComputedStyle(clip).opacity==="1" && !clip.muted')
    js(v,'window.skipped=0;movie_player.classList.add("ad-showing")')
    QTest.qWait(250)
    assert js(v,'clip.hasAttribute("data-aegis-ad") && getComputedStyle(clip).opacity==="0" && clip.muted')
    # End the pre-roll and play the legitimate content video.
    js(v,'movie_player.classList.remove("ad-showing")')
    QTest.qWait(250)
    assert js(v,'!clip.hasAttribute("data-aegis-ad") && getComputedStyle(clip).opacity==="1" && !clip.muted && clip.playbackRate===1.25')
    # Mid-roll ad on the same video element, then automatic skip when available.
    js(v,'window.skipped=0;window.bad=false;movie_player.classList.add("ad-showing");clip.playbackRate=1')
    QTest.qWait(250)
    assert js(v,'clip.muted && getComputedStyle(clip).opacity==="0"')
    js(v,"movie_player.insertAdjacentHTML('beforeend','<button id=mid-skip class=ytp-skip-ad-button-modern onclick=window.skipped++>Skip Ad</button>')")
    QTest.qWait(250)
    assert js(v,'skipped===1 && !bad')
    js(v,'movie_player.classList.remove("ad-showing")')
    QTest.qWait(250)
    assert js(v,'!clip.muted && getComputedStyle(clip).opacity==="1" && clip.playbackRate===1.25')
    print(label,'passed')
w.close()

from PyQt6.QtCore import QCoreApplication,QEvent
QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
