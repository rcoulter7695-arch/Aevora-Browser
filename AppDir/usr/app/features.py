# Copyright 2026 Randall Coulter • GPL-3.0
import os,time,threading,subprocess,re,shutil
from pathlib import Path
from collections import deque
from urllib.parse import unquote_plus
from PyQt6.QtCore import Qt,QTimer,QUrl,QStringListModel
from PyQt6.QtWidgets import (QApplication,QDialog,QVBoxLayout,QLabel,QListWidget,QCheckBox,QMenu,QPushButton,QCompleter,QMessageBox,QDialogButtonBox)
from PyQt6.QtGui import QShortcut,QKeySequence
from PyQt6.QtWebEngineCore import QWebEnginePage,QWebEngineSettings

def clean(url):
    if url.scheme()!='https' or not url.hasQuery():return url
    parts=url.query(QUrl.ComponentFormattingOption.FullyEncoded).split('&')
    keys=[unquote_plus(v.split('=',1)[0]).lower() for v in parts]
    if any(k in ('code','state','signature','sig','token','expires','access_token','id_token','redirect_uri') or k.startswith('x-amz-') for k in keys):return url
    keep=[v for v,k in zip(parts,keys) if not (k in ('fbclid','gclid','msclkid','dclid','mc_eid','mc_cid','igshid','twclid') or k.startswith('utm_'))]
    if keep==parts:return url
    out=QUrl(url)
    out.setQuery('&'.join(keep) if keep else None)
    return out

def hosts(prefs,key):
    return frozenset(prefs.value(key,'').split(','))-{''}

class Features:
    def extras(self,bar):
        self.bar=bar
        self.darkstyle=self.styleSheet()
        self.closed=deque(maxlen=20)
        self.icons={}
        self.tabs.setMovable(True)
        t=self.tabs.tabBar()
        t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        t.customContextMenuRequested.connect(self.tabmenu)
        for key,fn in [('Ctrl+Shift+T',self.reopen),('Ctrl+Shift+S',self.shield_dialog)]:
            QShortcut(QKeySequence(key),self).activated.connect(fn)
        self.complete=QCompleter(self.address)
        self.complete.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.complete.setFilterMode(Qt.MatchFlag.MatchContains)
        self.suggestions=QStringListModel(self.complete)
        self.complete.setModel(self.suggestions)
        self.address.setCompleter(self.complete)
        self.address.textEdited.connect(self.suggest)
        self.tabs.currentChanged.connect(self.wake)
        self.sleep_timer=QTimer(self)
        self.sleep_timer.timeout.connect(self.freeze_tabs)
        self.sleep_timer.start(60000)
        self.filter_done.connect(self.filter_result)
        self.updating=False
        QTimer.singleShot(4500,self.scheduled_filters)
    def suggest(self,raw):
        active=self.prefs.value('suggest',True,type=bool) and raw.strip()
        self.suggestions.setStringList([x for x in self.saved() if raw.lower() in x.lower()][:15] if active else [])
    def wake(self,i):
        v=self.tabs.widget(i)
        if v:
            v.page().setLifecycleState(QWebEnginePage.LifecycleState.Active)
            v.used=time.monotonic()
    def freeze_tabs(self):
        sleep=self.prefs.value('sleepTabs',True,type=bool)
        saver=self.prefs.value('memSaver',True,type=bool)
        if not sleep and not saver:return
        for i in range(self.tabs.count()):
            v=self.tabs.widget(i)
            p=v.page()
            if v==self.view():
                v.used=time.monotonic()
                continue
            idle=time.monotonic()-v.used
            if p.isLoading() or p.recentlyAudible() or getattr(p,'auth_popup',False):continue
            if saver and idle>=1800:
                # Memory saver: discard and reload when the tab is selected again.
                if p.recommendedState()==p.LifecycleState.Active:
                    p.setLifecycleState(p.LifecycleState.Discarded)
                continue
            if not sleep or idle<900 or p.recommendedState()!=p.LifecycleState.Active:continue
            p.setLifecycleState(p.LifecycleState.Frozen)
    def reopen(self):
        if self.closed:self.new(False).setUrl(self.closed.pop())
        else:self.statusBar().showMessage('No recently closed tabs',2500)
    def tabmenu(self,point):
        bar=self.tabs.tabBar()
        i=bar.tabAt(point)
        if i<0:return
        v=self.tabs.widget(i)
        m=QMenu(self)
        m.addAction('Reload',v.reload)
        url=v.url()
        if url.scheme()=='https':
            m.addAction('Duplicate tab',lambda:self.new(False).setUrl(url))
            m.addAction('Copy clean link',lambda:QApplication.clipboard().setText(clean(url).toString()))
        m.addAction('Unmute' if v.page().isAudioMuted() else 'Mute',lambda:v.page().setAudioMuted(not v.page().isAudioMuted()))
        m.addSeparator()
        m.addAction('Reopen closed tab    Ctrl+Shift+T',self.reopen).setEnabled(bool(self.closed))
        m.addAction('Close tab',lambda:self.remove(self.tabs.indexOf(v)))
        m.exec(bar.mapToGlobal(point))
        m.deleteLater()
    def page_icon(self,v,icon):
        i=self.tabs.indexOf(v)
        if i<0:return
        self.tabs.setTabIcon(i,icon)
        if not icon.isNull() and v.url().scheme()=='https':
            self.icons[v.url().host()]=icon
            if v.url().toString() in self.saved():self.refresh_shelf()
    def video_full(self,v,request):
        if self.view()!=v or v.url().scheme()!='https':request.reject();return
        request.accept()
        if request.toggleOn():
            self.end_find(False)
            self.was_max=self.isMaximized()
            self.was_full=self.isFullScreen()
            self.video_view=v
            self.bar.hide();self.shelf.hide();self.tabs.row.hide()
            self.showFullScreen()
            self.exit_full.show()
            self.statusBar().showMessage('Full screen • '+v.url().host()+' • Esc to leave')
        else:self.end_video()
    def end_video(self):
        if not getattr(self,'video_view',None):return
        self.video_view=None
        self.bar.show();self.tabs.row.show();self.refresh_shelf()
        if not self.was_full:
            if self.was_max:self.showMaximized()
            else:self.showNormal()
        self.exit_full.setVisible(self.was_full)
        self.refresh_status()
        self.statusBar().clearMessage()
    def escape(self):
        if not self.findbar.isHidden():self.end_find();return
        if getattr(self,'video_view',None):
            self.video_view.page().triggerAction(QWebEnginePage.WebAction.ExitFullScreen)
            self.end_video()
        elif self.isFullScreen():self.toggle_fullscreen()
        else:self.view().stop()
    def record(self,site,host):
        if len(self.stats)>300:self.stats.pop(next(iter(self.stats)))
        counts=self.stats.setdefault(site,{})
        if len(counts)>=80 and host not in counts:host='Other'
        counts[host]=counts.get(host,0)+1
    def shield_dialog(self):
        v=self.view()
        if not v:return
        url=v.url()
        site=url.host() if url.scheme()=='https' and url.port(443)==443 else ''
        d=QDialog(self);d.setWindowTitle('Aevora Shield');d.resize(510,465)
        f=QVBoxLayout(d)
        f.addWidget(QLabel(site or 'Privacy dashboard'))
        f.addWidget(QLabel(f'{self.count} requests blocked this session across {len(self.stats)} site'+(('s') if len(self.stats)!=1 else '')))
        rows=QListWidget()
        for root,counts in sorted(self.stats.items(),key=lambda kv:kv[0]!=site):
            for host,num in sorted(counts.items(),key=lambda x:-x[1]):
                rows.addItem(f'{root}  →  {host}    × {num}')
        if not rows.count():rows.addItem('No blocked requests recorded yet')
        f.addWidget(rows)
        options={}
        for key,label in [('unshield','Pause network ad filtering for this site'),('denyCookies','Block all cookies on this site'),('allowCookies','Allow third-party cookies on this site'),('verifySites','Allow CAPTCHA/Cloudflare verification helpers on this site (canvas readback and verification requests)')]: 
            b=QCheckBox(label);b.setChecked(site in hosts(self.prefs,key));b.setEnabled(bool(site))
            options[key]=b;f.addWidget(b)
        note=QLabel('Exceptions are saved locally for this exact HTTPS host. Block all takes priority. CAPTCHA/Cloudflare helper exceptions allow known verification providers only and are reversible. Video filtering is separate.')
        note.setWordWrap(True);f.addWidget(note)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(d.accept);buttons.rejected.connect(d.reject);f.addWidget(buttons)
        if d.exec() and site:
            for key,b in options.items():
                values=set(hosts(self.prefs,key))
                values.discard(site)
                if b.isChecked() and not (key=='allowCookies' and options['denyCookies'].isChecked()):values.add(site)
                self.prefs.setValue(key,','.join(sorted(values)))
            self.apply_settings()
            self.statusBar().showMessage('Shield updated. Reload to apply to the current page.',5500)
    def scheduled_filters(self):
        if self.prefs.value('refreshFilters',False,type=bool) and time.time()-self.prefs.value('filterTime',0,type=int)>604800:self.refresh_filters()
    def refresh_filters(self):
        if self.updating:return
        self.updating=True
        self.statusBar().showMessage('Updating EasyList and EasyPrivacy…')
        def job():
            try:
                from update import refresh
                result=refresh()
            except Exception:result=None
            try:self.filter_done.emit(result)
            except RuntimeError:pass
        threading.Thread(target=job,daemon=True).start()
    def filter_result(self,engine):
        self.updating=False
        if engine is not None:
            self.guard.engine=engine
            if hasattr(self.guard,'clear_cache'):self.guard.clear_cache()
            try:
                from update import load_scriptlet_rules,target
                self.guard.scriptlet_rules=load_scriptlet_rules(target.read_text(encoding='utf8'))
                if hasattr(self,'mount_scriptlet_script'):self.mount_scriptlet_script()
            except Exception:pass
            self.prefs.setValue('filterTime',int(time.time()))
        self.statusBar().showMessage('New filters active' if engine is not None else 'Update failed. Previous filters retained.',8000)
    def appearance(self):
        theme=self.prefs.value('theme','Dark')
        light=theme=='Light' or (theme=='System' and QApplication.palette().window().color().lightness()>128)
        css=self.darkstyle
        if light:
            for a,b in [('#101d26','#edf3f6'),('#203441','#ffffff'),('#eff8ff','#102738'),('#67e2c5','#006b65'),('#325565','#c1e9e5'),('color:white','color:#183342')]:css=css.replace(a,b)
        if light:css=css.replace('#08141c','#ffffff').replace('#0b151e','#dce6ee').replace('#263d4b','#ffffff').replace('#a4b9c7','#365066')
        self.setStyleSheet(css)
        from slim import icons
        icons(self,light)
        for a in self.bar.actions():
            b=self.bar.widgetForAction(a)
            if isinstance(b,QPushButton) and b.property('command') in ('Home','Downloads','Video'):
                a.setVisible(self.prefs.value('show'+b.property('command'),True,type=bool))
    def linux_default(self):
        try:
            app=Path(os.environ.get('APPIMAGE',''))
            if not app.is_absolute() or not app.is_file() or not re.fullmatch(r'[/A-Za-z0-9_. -]+',str(app)):
                raise ValueError('Run the AppImage from its permanent location.')
            data=Path(os.environ.get('XDG_DATA_HOME') or Path.home()/'.local/share')
            apps=data/'applications'
            apps.mkdir(parents=True,exist_ok=True)
            icon=data/'icons/aegis-browser.png'
            icon.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(Path(__file__).with_name('aegis.png'),icon)
            exe='"'+str(app)+'"' if ' ' in str(app) else str(app)
            entry=apps/'aegis.desktop'
            entry.write_text('[Desktop Entry]\nType=Application\nName=Aevora\nExec='+exe+' %u\nIcon='+str(icon)+'\nTerminal=false\nCategories=Network;WebBrowser;\nMimeType=x-scheme-handler/https;x-scheme-handler/http;\n')
            def run(*cmd):return subprocess.check_output(cmd,timeout=15,text=True).strip()
            if shutil.which('update-desktop-database'):run('update-desktop-database',str(apps))
            if 'KDE' in os.getenv('XDG_CURRENT_DESKTOP','').upper() and shutil.which('kwriteconfig6'):
                run('kwriteconfig6','--file','kdeglobals','--group','General','--key','BrowserApplication','aegis.desktop')
            for protocol in ('http','https'):
                kind='x-scheme-handler/'+protocol
                run('xdg-mime','default',entry.name,kind)
                if run('xdg-mime','query','default',kind)!=entry.name:raise ValueError('Select Aevora in System Settings → Default Applications.')
            QMessageBox.information(self,'Default browser','Aevora is now the default for HTTP and HTTPS links.')
        except Exception as ex:QMessageBox.warning(self,'Default browser',str(ex))
