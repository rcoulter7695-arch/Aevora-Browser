"""Aevora stable channel. Build-time trust anchor, no remote key enrollment."""
import threading, base64, hashlib, os, re, ssl, sys, tempfile, time, urllib.request
from pathlib import Path
import certifi
from Cryptodome.PublicKey import RSA
from Cryptodome.Hash import SHA256
from Cryptodome.Signature import pkcs1_15
from PyQt6.QtCore import QObject, pyqtSignal, QStandardPaths
from PyQt6.QtWidgets import QMessageBox
CHANNEL=Path(__file__).with_name('channel.txt').read_text().split()
BUILD=34
import json, urllib.error
def newer(data):
    if len(data)>262144:raise ValueError()
    item=json.loads(data)
    tag=item['tag_name']
    if item['draft'] or item['prerelease'] or not re.fullmatch(r'v(0|[1-9][0-9]{0,4})(\.(0|[1-9][0-9]{0,4})){2}',tag):raise ValueError()
    return tag if tuple(map(int,tag[1:].split('.'))) >= (1,0,0) else None

NAMES=['x86_64.AppImage','Windows-x64.exe','Android.apk']

def verify(raw,key,floor):
    signature,body=raw.split(b'\n',1)
    pub=RSA.import_key(base64.b64decode(key,validate=True))
    if pub.size_in_bits()<3072: raise ValueError()
    pkcs1_15.new(pub).verify(SHA256.new(body),base64.b64decode(signature,validate=True))
    tag,code,version,expires,*hashes=body.decode('ascii').split()
    if tag!='aegis-v1' or not re.fullmatch(r'[0-9]{1,5}(\.[0-9]{1,5}){2}',version): raise ValueError()
    if int(code)<floor or not time.time()<int(expires)<=time.time()+32*86400: raise ValueError()
    if len(hashes)!=3 or not all(re.fullmatch('[0-9a-f]{64}',h) for h in hashes): raise ValueError()
    return int(code),version,hashes

class Secure(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,url):
        if not url.startswith('https://'): raise ValueError()
        return super().redirect_request(req,fp,code,msg,headers,url)

def stage(stream,digest,dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as out:
        tmp=Path(out.name)
    try:
        h=hashlib.sha256()
        with tmp.open('wb') as out:
            while chunk:=stream.read(262144):
                if out.tell()+len(chunk)>600*1024**2: raise ValueError()
                h.update(chunk)
                out.write(chunk)
        if h.hexdigest()!=digest: raise ValueError()
        tmp.chmod(0o700)
        os.replace(tmp,dest)
    finally: tmp.unlink(missing_ok=True)

class Check(QObject):
    report=pyqtSignal(str,int)
    def run(self):
        try:
            repo=CHANNEL[0]
            if not re.fullmatch(r'[\w-]+/[\w.-]+',repo): raise ValueError()
            origin='https://github.com/'+repo+'/releases/'
            client=urllib.request.build_opener(Secure(),urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())))
            if len(CHANNEL)==1:
                try:
                    with client.open('https://api.github.com/repos/'+repo+'/releases/latest',timeout=15) as response:
                        tag=newer(response.read(262145))
                except urllib.error.HTTPError as e:
                    if e.code!=404:raise
                    tag=None
                self.report.emit('Aevora '+tag+' is available. See GitHub Releases for downloads.' if tag else 'No newer stable release found.',-1 if tag else 0)
                return
            repo,key=CHANNEL
            with client.open(origin+'latest/download/aegis.feed',timeout=20) as r:
                data=r.read(8193)
                if len(data)>8192: raise ValueError()
                code,v,hashes=verify(data,key,self.floor)
            if code<=BUILD:
                self.report.emit('No newer stable build.',code)
                return
            i=int(os.name=='nt')
            name='Aevora-'+v+'-'+NAMES[i]
            dest=Path(self.folder)/'Aevora Updates'/name
            if not dest.exists() or dest.is_symlink() or hashlib.file_digest(dest.open('rb'),'sha256').hexdigest()!=hashes[i]:
                with client.open(origin+'download/v'+v+'/'+name,timeout=30) as r: stage(r,hashes[i],dest)
            self.report.emit('Verified update ready. Close Aevora before installing.\n'+str(dest),code)
        except Exception: self.report.emit('Update check failed. No new package was accepted.',0)

def start(w,manual=False):
    p=w.prefs
    if not CHANNEL:
        if manual: QMessageBox.information(w,'Browser updates','No signed release channel is configured for this build.')
        return
    if not manual and (not p.value('autoRelease',True,type=bool) or time.time()-p.value('lastRelease',0,type=float)<86400):return
    if getattr(w,'checking',None) and w.checking.worker.is_alive():return
    p.setValue('lastRelease',time.time())
    t=w.checking=Check()
    t.floor=max(BUILD,p.value('releaseFloor',BUILD,type=int))
    t.folder=QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
    def done(msg,code):
        if code==-1:
            from PyQt6.QtGui import QDesktopServices
            from PyQt6.QtCore import QUrl
            if QMessageBox.question(w,'Browser updates',msg+' Open the release page?')==QMessageBox.StandardButton.Yes:
                QDesktopServices.openUrl(QUrl('https://github.com/'+CHANNEL[0]+'/releases/latest'))
            return
        if code:p.setValue('releaseFloor',code)
        if manual or code>BUILD: QMessageBox.information(w,'Browser updates',msg)
    t.report.connect(done)
    t.worker=threading.Thread(target=t.run,daemon=True)
    t.worker.start()
