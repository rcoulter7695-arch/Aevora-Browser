import os,tempfile
from aegis import *
from PyQt6.QtCore import QTimer
app=QApplication(['Aegis'])
tmp=tempfile.TemporaryDirectory()
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,tmp.name)
QSettings('Aegis','Browser').setValue('startup',False)
w=Window()
from unittest.mock import Mock,patch
from PyQt6.QtTest import QTest
from transfers import QFileDialog
from pathlib import Path
w.resize(1280,650)
w.show()
QTest.qWait(100)
d=w.transfers
arrow=d.arrow
def get(name,size=100,received=60,mime='application/octet-stream'):
    r=Mock()
    r.suggestedFileName.return_value=name
    r.mimeType.return_value=mime
    r.downloadDirectory.return_value=tmp.name
    r.totalBytes.return_value=size
    r.receivedBytes.return_value=received
    r.isFinished.return_value=r.isPaused.return_value=False
    with patch.object(QFileDialog,'getSaveFileName',return_value=(tmp.name+'/'+name,'')):
        d.download(r)
    r.accept.assert_called_once()
    return r
first=get('notes.zip')
d.refresh()
assert not d.isVisible() and arrow.progress==.6 and '60%' in arrow.toolTip()
if os.getenv('CAPTURE'):w.bar.grab().save(os.environ['CAPTURE'])
second=get('photo.png',300,40)
assert arrow.progress==.25
second.totalBytes.return_value=-1
d.refresh()
assert arrow.spin.isActive() and not d.isVisible()
arrow.click()
assert d.isVisible()
d.hide()
d.action('Cancel')
assert arrow.progress==.6
first.isPaused.return_value=True
d.refresh()
assert arrow.progress=='paused'
first.isPaused.return_value=False
first.state.return_value=first.DownloadState.DownloadCompleted
first.isFinished.return_value=True
d.refresh()
assert not d.isVisible() and arrow.progress=='done' and not d.timer.isActive()
for name,mime in [('archive.TORRENT','application/octet-stream'),('metadata','application/x-bittorrent')]:
    get(name,mime=mime)
    assert d.isVisible()
    d.hide()
    d.action('Cancel')
assert not d.timer.isActive()
with patch.object(QFileDialog,'getSaveFileName',return_value=(tmp.name+'/fixture.txt','')):
    w.view().page().download(QUrl('data:text/plain,hello'),'fixture.txt')
    # Download Shield stages the file and runs the local scanner asynchronously.
    for _ in range(300):
        QTest.qWait(100)
        if Path(tmp.name,'fixture.txt').exists() and not d.timer.isActive():break
assert Path(tmp.name,'fixture.txt').read_bytes()==b'hello'
assert not d.isVisible() and arrow.progress=='done'
sheets=list(d.shield.records())
assert sheets and sheets[0]['status']=='No Threats Detected', sheets[:1]
assert sheets[0]['final_path']==str(Path(tmp.name,'fixture.txt'))
print('WebEngine file, concurrent, unknown size, pause, cancel, complete, panel, torrent routing and Download Shield staging passed')
w.close()
