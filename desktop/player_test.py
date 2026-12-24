import sys,tempfile,subprocess
from pathlib import Path
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication,QWidget
from PyQt6.QtCore import QUrl
from PyQt6.QtTest import QTest
import player
from player import canonical,allowed_stream,external
vid='jNQXAC9IVRw'
url='https://www.youtube.com/watch?v='+vid
for x in [url+'%26bad','https://evil.example/watch?v='+vid,'https://youtube.com.fake.org/watch?v='+vid,'https://youtube.com@evil.org/watch?v='+vid,'https://youtu.be/--option','file:///tmp/video']:
    assert canonical(x)==None,x
for x in [url+'&list=123','https://youtu.be/'+vid+'?si=remove','https://m.youtube.com/shorts/'+vid,'https://www.youtube.com/live/'+vid]:
    assert canonical(x)==url
assert allowed_stream('https://x.googlevideo.com/videoplayback')
assert not allowed_stream('https://abc.googlevideo.com.fake.com/videoplayback')
with patch('shutil.which',lambda n:'/fake/'+n):
    assert external('freetube',url) is None
    assert external('mpv',url)[-1]==url
from yt_dlp import YoutubeDL
with patch.object(YoutubeDL,'extract_info',return_value={'url':'https://x.googlevideo.com/videoplayback','title':'Check'}) as mock:
    assert player.extract(url)[1]=='Check'
    mock.assert_called_once_with(url,download=False)
print('Canonical links, extraction interface, stream validation, player arguments passed',flush=True)
import shutil
if not shutil.which('ffmpeg'):
    print('SKIP: local video playback test needs ffmpeg (not installed on this host)')
    raise SystemExit(0)
app=QApplication([])
w=QWidget()
with tempfile.TemporaryDirectory() as temp:
    path=Path(temp)/'test.webm'
    subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','testsrc2=size=320x180:rate=20','-t','4','-c:v','libvpx',str(path)],check=True)
    player.extract=lambda url:(QUrl.fromLocalFile(str(path)).toString(),'Local playback test')
    p=player.Player(w,url);p.show()
    QTest.qWait(1250)
    print(p.status.text(),p.media.duration(),p.media.position(),flush=True)
    assert p.media.position()>0
    p.play_pause();QTest.qWait(200);assert not p.media.isPlaying()
    p.play_pause();QTest.qWait(200);assert p.media.isPlaying()
    p.close();QTest.qWait(100)
print('Local playback, pause and resume passed')
