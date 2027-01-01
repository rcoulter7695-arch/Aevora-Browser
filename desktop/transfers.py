# Copyright 2026 Randall Coulter, GPL-3.0
from pathlib import Path
from tempfile import mkdtemp
from PyQt6.QtCore import QTimer,QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QPushButton,QTreeWidget,
    QTreeWidgetItem,QInputDialog,QFileDialog,QMessageBox,QLabel,QWidget,QSpinBox,
    QScrollArea,QGroupBox,QGridLayout,QFrame,QSizePolicy,QHeaderView)

from PyQt6.QtCore import QStorageInfo,QSettings,QStandardPaths,Qt,QPointF
from PyQt6.QtWidgets import QComboBox,QLineEdit,QCheckBox,QDialogButtonBox,QMenu
from vpn import VpnController, VpnPanel, FlowLayout, VpnError, WorkerSession, RemoteError, RemoteHandle
from tempfile import TemporaryDirectory
from collections import deque
import os, re, shutil, sys, time
from download_shield import (DownloadShield, SCANNING, CLEAN, THREAT, SUSPICIOUS,
    UNAVAILABLE, TERMINAL, safe_filename, STATUSES)

def format_speed(bytes_per_second):
    """Format a byte rate with one shared unit rule for tables and graphs."""
    try:
        rate=max(0.0,float(bytes_per_second or 0))
    except (TypeError,ValueError):
        rate=0.0
    if rate>=1_000_000:
        return '%.2f MB/s' % (rate/1_000_000)
    return '%.1f KB/s' % (rate/1_000)

TORRENT_DHT_ROUTERS = (
    'dht.libtorrent.org:25401',
    'router.bittorrent.com:6881',
    'router.utorrent.com:6881',
    'dht.transmissionbt.com:6881',
)
TORRENT_RECOVERY_STALL_SECONDS = 12.0
TORRENT_RECOVERY_COOLDOWN_SECONDS = 30.0
TORRENT_RECOVERY_ZERO_PEER_COOLDOWN_SECONDS = 2.0
TORRENT_RECOVERY_ZERO_PEER_RETRY_SECONDS = 1.0
TORRENT_RECOVERY_TRACKER_COOLDOWN_SECONDS = 30.0
TORRENT_RECOVERY_SLOW_RATE = 128 * 1024
TORRENT_RECOVERY_PROGRESS_STEP = 16 * 1024


def _seconds(value):
    if value is None:
        return None
    if hasattr(value, 'total_seconds'):
        try:
            return float(value.total_seconds())
        except Exception:
            return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def initial_dht_nudge(handle):
    """Ask DHT for peers as soon as a torrent is added."""
    try:
        fn = getattr(handle, 'force_dht_announce', None)
        if callable(fn):
            fn()
            return True
    except Exception:
        pass
    return False


def new_recovery_state(now=None):
    now = time.monotonic() if now is None else float(now)
    return {'started': now, 'last_bytes': 0, 'last_progress': now,
            'last_recover': now - TORRENT_RECOVERY_COOLDOWN_SECONDS,
            'last_tracker_recover': now - TORRENT_RECOVERY_TRACKER_COOLDOWN_SECONDS,
            'recoveries': 0, 'paused': False, 'last_actions': []}


def recovery_due(status, state, now):
    """True only for a slow or stalled active torrent after a grace period."""
    if state is None:
        return False
    now = float(now)
    if bool(getattr(status, 'paused', False)):
        state['paused'] = True
        state['last_progress'] = now
        state['last_recover'] = min(state.get('last_recover', 0.0),
                                   now - TORRENT_RECOVERY_COOLDOWN_SECONDS)
        return False
    if state.get('paused'):
        state['paused'] = False
        state['started'] = now
        state['last_progress'] = now
        state['last_bytes'] = int(getattr(status, 'total_wanted_done', 0) or 0)
        return False
    if bool(getattr(status, 'is_finished', False)) or bool(getattr(status, 'is_seeding', False)):
        return False
    done = int(getattr(status, 'total_wanted_done', 0) or 0)
    total = int(getattr(status, 'total_wanted', 0) or 0)
    if total > 0 and done >= total:
        return False
    if done >= state.get('last_bytes', 0) + TORRENT_RECOVERY_PROGRESS_STEP:
        state['last_bytes'] = done
        state['last_progress'] = now
    quiet = now - state.get('last_progress', now)
    rate = int(getattr(status, 'download_payload_rate', 0) or 0)
    seeds = int(getattr(status, 'num_seeds', 0) or 0)
    peers = int(getattr(status, 'num_peers', 0) or 0)
    zero_peers = (peers + seeds) == 0 and rate == 0
    cooldown = (TORRENT_RECOVERY_ZERO_PEER_COOLDOWN_SECONDS if zero_peers
                else TORRENT_RECOVERY_COOLDOWN_SECONDS)
    if now - state.get('last_recover', 0.0) < cooldown:
        return False
    elapsed = now - state.get('started', now)
    if elapsed < TORRENT_RECOVERY_STALL_SECONDS:
        # Fast path: no peers at all shortly after add/resume. The initial DHT
        # announce can run before the routing table is ready; retry it.
        return (elapsed >= TORRENT_RECOVERY_ZERO_PEER_RETRY_SECONDS
                and quiet >= TORRENT_RECOVERY_ZERO_PEER_RETRY_SECONDS and zero_peers)
    stalled = quiet >= TORRENT_RECOVERY_STALL_SECONDS
    slow = (quiet >= 6.0 and rate < TORRENT_RECOVERY_SLOW_RATE
            and seeds < 4 and peers < 8)
    return stalled or slow


def recover_torrent(handle, session, status, state, now):
    """Nudge DHT and failed trackers without ignoring tracker intervals."""
    actions = []
    now = float(now)
    try:
        running = bool(session is not None and
                       getattr(session, 'is_dht_running', lambda: False)())
        fn = getattr(handle, 'force_dht_announce', None)
        if running and callable(fn):
            fn()
            actions.append('dht')
    except Exception:
        pass
    try:
        announcing = bool(getattr(status, 'announcing_to_trackers', False))
        interval = _seconds(getattr(status, 'announce_interval', None)) or 0.0
        next_announce = _seconds(getattr(status, 'next_announce', None))
        respects_interval = interval > 0 and next_announce is not None and next_announce > 1.0
        fn = getattr(handle, 'force_reannounce', None)
        last_tracker = state.get('last_tracker_recover', -1e18)
        tracker_cool = now - last_tracker >= TORRENT_RECOVERY_TRACKER_COOLDOWN_SECONDS
        if not announcing and not respects_interval and callable(fn) and tracker_cool:
            # No ignore-min-interval flag: libtorrent still enforces tracker limits.
            fn()
            state['last_tracker_recover'] = now
            actions.append('tracker')
    except Exception:
        pass
    state['last_recover'] = now
    state['recoveries'] = state.get('recoveries', 0) + 1
    state['last_actions'] = actions
    return actions


def safe_delete_folder(folder):
    """Delete only an Aevora-created torrent subfolder, never a parent folder."""
    path=Path(folder)
    if not re.match(r'^Aegis-[0-9a-f]{16}-',path.name):
        raise ValueError('Refusing to delete a folder that Aevora did not create for this torrent.')
    if path.is_symlink() or not path.is_dir():
        raise ValueError('The torrent folder is not a normal folder.')
    for base,dirs,files in os.walk(path):
        for item in dirs+files:
            f=Path(base)/item
            if f.is_symlink() or (not f.is_dir() and (not f.is_file() or f.stat().st_nlink!=1)):
                raise ValueError('The torrent folder contains links or special files.')
    shutil.rmtree(path)

class SpeedGraph(QWidget):
    """Small download and upload speed history for the selected torrent."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.history=deque(maxlen=60)
        self.setMinimumHeight(70)
        self.setToolTip('Download (teal) and upload (amber) speed, last 30 seconds')
    def add(self,down,up):
        self.history.append((max(0,float(down)),max(0,float(up))))
        self.setToolTip('Download (teal) and upload (amber) speed, last 30 seconds\n'+self.summary())
        self.update()
    def clear(self):
        self.history.clear()
        self.update()
    def summary(self):
        if not self.history:return '0.0 KB/s'
        down,up=self.history[-1]
        peak=max(max(d,u) for d,u in self.history)
        return 'Download %s  •  Upload %s  •  Peak %s' % (
            format_speed(down),format_speed(up),format_speed(peak))
    def paintEvent(self,event):
        from PyQt6.QtGui import QPainter,QColor,QPen,QPainterPath
        p=QPainter(self)
        p.fillRect(self.rect(),QColor('#0d1b24'))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w,h=self.width(),self.height()
        p.setPen(QPen(QColor('#22394a'),1))
        for y in (h//4,h//2,3*h//4):
            p.drawLine(0,y,w,y)
        if len(self.history)>1:
            peak=max(max(d,u) for d,u in self.history) or 1
            for index,color in ((0,QColor('#18bfaa')),(1,QColor('#e6a439'))):
                path=QPainterPath()
                step=w/max(1,len(self.history)-1)
                for i,sample in enumerate(self.history):
                    x=i*step
                    y=h-3-(h-8)*min(1.0,sample[index]/peak)
                    if i==0:path.moveTo(QPointF(x,y))
                    else:path.lineTo(QPointF(x,y))
                p.setPen(QPen(color,2))
                p.drawPath(path)
        p.setPen(QColor('#9fb7c4'))
        if self.history:
            down,up=self.history[-1]
            peak=max(max(d,u) for d,u in self.history)
            p.drawText(8,15,'D %s   U %s   Peak %s' % (
                format_speed(down),format_speed(up),format_speed(peak)))
        else:
            p.drawText(8,15,'Speed graph • waiting for samples')
        p.end()

class DownloadButton(QPushButton):
    """Draw over the existing icon without changing toolbar geometry."""
    def __init__(self,label):
        super().__init__(label)
        self.progress=None
        self.phase=0
        self.spin=QTimer(self)
        self.spin.setInterval(75)
        self.spin.timeout.connect(self.advance)
        self.reset=QTimer(self)
        self.reset.setSingleShot(True)
        self.reset.timeout.connect(lambda:self.display(None,'Downloads'))
    def advance(self):
        self.phase=(self.phase+18)%360
        self.update()
    def display(self,value,description):
        self.progress=value
        self.reset.stop()
        if value=='busy':
            if not self.spin.isActive():self.spin.start()
        else:self.spin.stop()
        if value in ('done','error','cancel'):self.reset.start(3500)
        self.setToolTip(description+' • Ctrl+J')
        self.setAccessibleDescription(description)
        self.update()
    def paintEvent(self,event):
        super().paintEvent(event)
        value=self.progress
        if value is None:return
        from PyQt6.QtGui import QPainter,QColor,QPen
        from PyQt6.QtCore import QRectF,Qt
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box=QRectF((self.width()-25)/2,(self.height()-25)/2,25,25)
        p.setPen(QPen(QColor(110,151,170,95),2))
        p.drawEllipse(box)
        color={'error':'#f06960','cancel':'#97a8b6','paused':'#e6a439'}.get(value,'#18bfaa')
        p.setPen(QPen(QColor(color),2.4,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        start=90-self.phase if value=='busy' else 90
        angle=80 if value=='busy' else max(5,round(360*value)) if isinstance(value,float) else 360
        p.drawArc(box,start*16,-angle*16)
        p.end()

def destination_folder(raw,expected=''):
    path=Path(raw.strip()).expanduser()
    if not path.is_absolute():
        raise ValueError('Enter a full folder path.')
    path=path.resolve()
    if not path.is_dir():
        raise ValueError('Folder unavailable. Mount the drive or create the folder in Browse.')
    disk=QStorageInfo(str(path))
    if not disk.isReady() or disk.isReadOnly():
        raise ValueError('Drive unavailable or read-only.')
    mount=disk.rootPath()
    if expected and mount!=expected:
        raise ValueError('The saved drive is not mounted at its previous location.')
    if sys.platform.startswith('linux') and mount=='/' and path.parts[1:2] in [('mnt',),('media',),('run',)]:
        raise ValueError('Mount the drive first. This path is on the system partition.')
    with TemporaryDirectory(dir=path,prefix='.aegis-check-'):pass
    return path,mount

class FolderPicker(QDialog):
    def __init__(self,parent,required=0,settings=None):
        super().__init__(parent)
        self.setWindowTitle('Torrent destination')
        self.setMinimumWidth(510)
        self.settings=settings if settings is not None else QSettings('Aegis','Browser')
        self.saved=self.settings.value('torrents/folder','')
        self.required=required
        layout=QVBoxLayout(self)
        layout.addWidget(QLabel('Choose a drive or enter a full folder path'))
        self.drives=QComboBox()
        self.drives.addItem('Mounted drives…','')
        for v in QStorageInfo.mountedVolumes():
            root=v.rootPath()
            if not v.isReady() or v.isReadOnly() or not Path(root).is_dir():continue
            if root.startswith(('/sys/','/proc/','/dev/','/run/')) and not root.startswith('/run/media/'):continue
            self.drives.addItem(f'{root}   {v.name()}   •   {v.bytesAvailable()/2**30:.1f} GiB free',root)
        layout.addWidget(self.drives)
        row=QHBoxLayout()
        self.path=QLineEdit(self.saved or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))
        row.addWidget(self.path)
        browse=QPushButton('Browse…')
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        layout.addLayout(row)
        self.drives.activated.connect(lambda i:self.path.setText(self.drives.itemData(i)) if i else None)
        self.keep=QCheckBox('Remember this folder for future torrents')
        self.keep.setChecked(bool(self.saved))
        layout.addWidget(self.keep)
        layout.addWidget(QLabel('Each torrent gets its own subfolder. Uncheck to forget the saved path.'))
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
    def browse(self):
        start=Path(self.path.text()).expanduser()
        folder=QFileDialog.getExistingDirectory(self,'Select or create a folder',str(start if start.is_dir() else Path.home()))
        if folder:self.path.setText(folder)
    def accept(self):
        raw=self.path.text().strip()
        try:
            folder,mount=destination_folder(raw,self.settings.value('torrents/mount','') if raw==self.saved else '')
            if self.required>QStorageInfo(str(folder)).bytesAvailable():
                raise ValueError('Not enough free space for this torrent.')
        except (ValueError,OSError,RuntimeError) as exc:
            QMessageBox.warning(self,'Choose another folder',str(exc).replace('<','‹'))
            return
        self.folder=str(folder)
        if self.keep.isChecked():
            self.settings.setValue('torrents/folder',self.folder)
            self.settings.setValue('torrents/mount',mount)
        else:
            self.settings.remove('torrents/folder')
            self.settings.remove('torrents/mount')
        self.settings.sync()
        super().accept()


def parameters(source):
    import libtorrent as lt
    if isinstance(source,Path):
        if source.stat().st_size>16*1024**2:raise ValueError('Metadata exceeds 16 MiB.')
        p=lt.load_torrent_buffer(source.read_bytes())
    else:
        if not source.lower().startswith('magnet:?'):raise ValueError('Expected a magnet link.')
        p=lt.parse_magnet_uri(source)
    p.flags &= ~(lt.torrent_flags.paused|lt.torrent_flags.auto_managed)
    p.flags |= lt.torrent_flags.duplicate_is_error
    return p

def make_session(local=False,upnp=True,natpmp=True,lsd=False,ipv6=True,interface='',
                 download_limit=0,upload_limit=0,discovery=None,utp=False):
    """Create a torrent session. discovery= is kept for older callers/tests.

    Settings follow qBittorrent's defaults where they differ from libtorrent's:
    prefer TCP over uTP when both work on a connection (libtorrent's default
    peer-proportional mode cut download speed by about half on our test host),
    a 500-connection limit with 100 per torrent, 20 upload slots, a larger file
    pool and listen queue. Local peer discovery defaults off because it tells
    the local network that a torrent is running; the checkbox in the Downloads
    window can turn it back on.
    """
    import libtorrent as lt
    if discovery is not None:
        upnp=natpmp=lsd=bool(discovery)
    opts=dict(enable_ip_notifier=False,
              enable_upnp=bool(upnp and not local),
              enable_natpmp=bool(natpmp and not local),
              enable_lsd=bool(lsd and not local),
              enable_dht=not local,ssrf_mitigation=True,
              mixed_mode_algorithm=0,
              enable_incoming_utp=bool(utp and not local),
              enable_outgoing_utp=bool(utp and not local),
              connections_limit=500,unchoke_slots_limit=20,
              file_pool_size=100,listen_queue_size=30)
    if not local:
        opts['dht_bootstrap_nodes']=','.join(TORRENT_DHT_ROUTERS)
    if local:
        opts['listen_interfaces']='127.0.0.1:0'
    elif interface:
        # Bind outbound and listening IPv4 sockets to the chosen adapter address.
        opts['listen_interfaces']=str(interface)+':0'
        opts['outgoing_interfaces']=str(interface)
    else:
        opts['listen_interfaces']='0.0.0.0:0,[::]:0' if ipv6 else '0.0.0.0:0'
    if download_limit>0:opts['download_rate_limit']=int(download_limit)*1024
    if upload_limit>0:opts['upload_rate_limit']=int(upload_limit)*1024
    return lt.session(opts)

def interface_choices():
    from PyQt6.QtNetwork import QNetworkInterface
    items=[('Any interface (system default)','')]
    for iface in QNetworkInterface.allInterfaces():
        try:
            if not (iface.flags()&QNetworkInterface.InterfaceFlag.IsUp):continue
        except AttributeError:continue
        for entry in iface.addressEntries():
            ip=entry.ip().toString()
            if ':' in ip or entry.ip().isLoopback():continue
            items.append((iface.name()+'  •  '+ip,ip))
    return items

def torrent_prefix(p):
    import hashlib
    hashes=p.ti.info_hashes() if p.ti else p.info_hashes
    identity=str(hashes.v1) if hashes.has_v1() else str(hashes.v2)
    return 'Aegis-'+hashlib.sha256(identity.encode()).hexdigest()[:16]+'-'

def check_partial(p,folder):
    path=Path(folder)
    if path.is_symlink() or not path.is_dir() or not path.name.startswith(torrent_prefix(p)):
        raise ValueError('Choose the Aegis subfolder created for this same torrent in 0.9.1 or newer.')
    import os
    for base,dirs,files in os.walk(path):
        for item in dirs+files:
            f=Path(base)/item
            if f.is_symlink() or (not f.is_dir() and (not f.is_file() or f.stat().st_nlink!=1)):
                raise ValueError('This folder contains links or special files.')
    return str(path.resolve())

class Transfers(QDialog):
    def __init__(self,parent):
        super().__init__(parent)
        self.setWindowTitle('Aevora • Downloads')
        self.setMinimumSize(460,420)
        self.resize(840,700)
        self.setStyleSheet("""
        QDialog{background:#101d26}
        QWidget#downloadsContent{background:#101d26}
        QScrollArea{border:none;background:#101d26}
        QScrollArea QWidget#qt_scrollarea_viewport{background:#101d26}
        QLabel{color:#e6f3f8;font:13px sans-serif;font-weight:normal}
        QCheckBox{color:#e6f3f8;font:13px sans-serif;spacing:6px;background:transparent;padding:2px}
        QPushButton{background:#203441;color:#eff8ff;padding:7px 10px;border:1px solid transparent;border-radius:6px;font:13px sans-serif}
        QPushButton:hover{background:#325565}
        QPushButton:disabled{color:#8aa0ae;background:#182a35}
        QComboBox,QSpinBox{background:#203441;color:#eff8ff;padding:5px;border:1px solid #2a4657;border-radius:5px;font:13px sans-serif}
        QComboBox QAbstractItemView{background:#203441;color:#eff8ff;selection-background-color:#325565}
        QTreeWidget,QTreeWidget::item{color:#eff8ff;background:#142832;alternate-background-color:#182e3b;font:13px sans-serif}
        QHeaderView::section{background:#203441;color:#cfe6f2;padding:5px;border:none;border-right:1px solid #101d26}
        QGroupBox#vpnSection{color:#67e2c5;font:bold 13px sans-serif;border:1px solid #2a4657;border-radius:7px;margin-top:9px;padding-top:9px;background:#142832}
        QGroupBox#vpnSection::title{subcontrol-origin:margin;left:9px;padding:0 4px;background:#142832}
        QGroupBox#shieldSection{color:#67e2c5;font:bold 13px sans-serif;border:1px solid #2a4657;border-radius:7px;margin-top:9px;padding-top:9px;background:#142832}
        QGroupBox#shieldSection::title{subcontrol-origin:margin;left:9px;padding:0 4px;background:#142832}
        """)
        self.session=None
        self.session_kind=None
        self.app_adapter_ip=''
        self.jobs={}
        self.resume_sources={}
        self.recovery_states={}
        self.staged={}
        self.active_web_scans={}
        self.active_torrent_scans={}
        self.scan_rows={}
        self.key_records={}
        self.pending_scan_keys=set()
        self._last_signature_result=None
        self.shield=DownloadShield(self)
        self.shield.updated.connect(self._shield_updated)
        self.shield.signature_status.connect(self._signature_status)
        self.shield.install_status.connect(self._install_status)
        outer=QVBoxLayout(self)
        outer.setContentsMargins(0,0,0,0)
        self.scroll=QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content=QWidget()
        self.content.setObjectName('downloadsContent')
        self.content.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
        layout=QVBoxLayout(self.content)
        layout.setContentsMargins(12,12,12,12)
        layout.setSpacing(8)
        self.scroll.setWidget(self.content)
        outer.addWidget(self.scroll)
        def buttons(actions):
            holder=QWidget()
            holder.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Minimum)
            row=FlowLayout(holder,spacing=6)
            for label,fn in actions:
                b=QPushButton(label)
                b.setAutoDefault(False)
                b.setSizePolicy(QSizePolicy.Policy.Minimum,QSizePolicy.Policy.Fixed)
                b.clicked.connect(lambda _,f=fn:f())
                row.addWidget(b)
            layout.addWidget(holder)
        buttons([('Open .torrent…',self.pick),('Paste magnet link…',self.paste),('Torrent folder…',self.configure_folder)])
        self.settings=QSettings('Aegis','Browser')
        self.vpn_controller=VpnController(self,settings=self.settings)
        self._last_vpn_state='OFF'
        self._vpn_paused_ids=set()
        self._failure_unprotected=False
        self._fallback_resume_keys=set()
        self._vpn_outage_handled=False
        self._fallback_error=''
        self._fallback_retry_at=0.0
        # Main Downloads shows a compact VPN status. Advanced VPN provider
        # settings live in their own scrollable dialog.
        self.vpn_box=QGroupBox('VPN protection')
        self.vpn_box.setObjectName('vpnSection')
        vpn_box_layout=QVBoxLayout(self.vpn_box)
        vpn_box_layout.setContentsMargins(10,10,10,10)
        vpn_box_layout.setSpacing(7)
        self.vpn_summary=QLabel('Checking VPN status…')
        self.vpn_summary.setWordWrap(True)
        self.vpn_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.vpn_summary.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
        vpn_box_layout.addWidget(self.vpn_summary)
        self.vpn_settings_button=QPushButton('VPN settings…')
        self.vpn_settings_button.setAutoDefault(False)
        self.vpn_settings_button.clicked.connect(self.open_vpn_settings)
        self.vpn_settings_button.setSizePolicy(QSizePolicy.Policy.Minimum,QSizePolicy.Policy.Fixed)
        vpn_box_layout.addWidget(self.vpn_settings_button,0,Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.vpn_box)

        self.vpn_dialog=QDialog(self)
        self.vpn_dialog.setWindowTitle('Aevora • VPN settings')
        self.vpn_dialog.setMinimumSize(460,420)
        self.vpn_dialog.resize(640,640)
        self.vpn_dialog.setStyleSheet(self.styleSheet())
        vpn_dialog_layout=QVBoxLayout(self.vpn_dialog)
        vpn_dialog_layout.setContentsMargins(10,10,10,10)
        vpn_scroll=QScrollArea(self.vpn_dialog)
        vpn_scroll.setWidgetResizable(True)
        vpn_scroll.setFrameShape(QFrame.Shape.NoFrame)
        vpn_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.vpn=VpnPanel(self.vpn_controller,self.vpn_dialog)
        vpn_scroll.setWidget(self.vpn)
        vpn_dialog_layout.addWidget(vpn_scroll,1)
        vpn_close=QPushButton('Close')
        vpn_close.setAutoDefault(False)
        vpn_close.clicked.connect(self.vpn_dialog.hide)
        close_row=QHBoxLayout()
        close_row.addStretch(1)
        close_row.addWidget(vpn_close)
        vpn_dialog_layout.addLayout(close_row)
        self.vpn.summary_changed.connect(self._update_vpn_summary)

        self.vpn.refresh()
        self.shield_box=QGroupBox('Download Shield')
        self.shield_box.setObjectName('shieldSection')
        shield_box_layout=QVBoxLayout(self.shield_box)
        shield_box_layout.setContentsMargins(10,10,10,10)
        shield_box_layout.setSpacing(7)
        self.shield_summary=QLabel('Download Shield: stages and scans downloads and completed torrents before they can open. Files and hashes stay on this device.')
        self.shield_summary.setWordWrap(True)
        self.shield_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.shield_summary.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
        shield_box_layout.addWidget(self.shield_summary)
        self.shield_status=QLabel('Scanner: checking…')
        self.shield_status.setWordWrap(True)
        self.shield_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        shield_box_layout.addWidget(self.shield_status)
        shield_holder=QWidget()
        shield_holder.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Minimum)
        shield_row=FlowLayout(shield_holder,spacing=6)
        self.shield_manager_button=QPushButton('Shield manager…')
        self.shield_manager_button.setAutoDefault(False)
        self.shield_manager_button.clicked.connect(self.open_shield_manager)
        shield_row.addWidget(self.shield_manager_button)
        self.shield_update_button=QPushButton('Update signatures')
        self.shield_update_button.setAutoDefault(False)
        self.shield_update_button.clicked.connect(self.update_signatures)
        shield_row.addWidget(self.shield_update_button)
        self.shield_install_button=QPushButton('Install ClamAV…')
        self.shield_install_button.setAutoDefault(False)
        self.shield_install_button.setToolTip('Install the system ClamAV package with administrator approval, then update signatures.')
        self.shield_install_button.clicked.connect(self.install_clamav)
        try:
            self.shield_install_button.setVisible(bool(self.shield.clamav_install_info().get('supported')))
        except Exception:
            self.shield_install_button.setVisible(sys.platform.startswith('linux'))
        shield_row.addWidget(self.shield_install_button)
        self.shield_shared_button=QPushButton('Shared ClamAV service…')
        self.shield_shared_button.setAutoDefault(False)
        self.shield_shared_button.setToolTip('Start the system ClamAV daemon (clamd) with administrator approval so scans share '
                                             'one in-memory database instead of loading about 1 GiB per scan.')
        self.shield_shared_button.clicked.connect(self.enable_shared_clamav)
        shield_row.addWidget(self.shield_shared_button)
        shield_box_layout.addWidget(shield_holder)
        layout.addWidget(self.shield_box)
        self._refresh_shield_status()
        self.recall=QCheckBox('Remember partial torrent folders on this device')
        self.recall.setToolTip('Stores folder paths locally until completion. Uncheck to forget all paths. No magnet links are stored.')
        self.recall.setChecked(self.settings.value('partialRecall',False,type=bool))
        self.recall.toggled.connect(self.recall_changed)
        layout.addWidget(self.recall)
        def flag_setting(key,default=True):
            if self.settings.contains('torrent'+key):return self.settings.value('torrent'+key,default,type=bool)
            return self.settings.value('torrentDiscovery',False if key in ('Lsd','Utp') else default,type=bool)
        discovery_holder=QWidget()
        discovery_holder.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Minimum)
        discovery=FlowLayout(discovery_holder,spacing=8)
        self.discovery_boxes={}
        for key,label,tip in [('Upnp','UPnP','Ask the router to open a port with UPnP. Uses the local network only.'),
                              ('Natpmp','NAT-PMP','Ask the router to open a port with NAT-PMP. Uses the local network only.'),
                              ('Lsd','Local peer discovery','Find peers on the same local network. Off by default: it tells devices on your LAN that a torrent is running.'),
                              ('Utp','µTP (UDP)','Also use uTP over UDP. Off by default: uTP cut this host\u2019s measured speed to about half. TCP works with almost all peers.'),
                              ('Ipv6','IPv6 listening','Listen on IPv4 and IPv6. Peers can see your public IPv6 address.')]:
            box=QCheckBox(label)
            box.setToolTip(tip)
            box.setChecked(flag_setting(key))
            box.toggled.connect(self.options_changed)
            self.discovery_boxes[key]=box
            discovery.addWidget(box)
        layout.addWidget(discovery_holder)
        limits_holder=QWidget()
        limits_holder.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Minimum)
        limits_row=FlowLayout(limits_holder,spacing=12)
        def limit_pair(title):
            pair=QWidget()
            row=QHBoxLayout(pair)
            row.setContentsMargins(0,0,0,0)
            row.setSpacing(6)
            row.addWidget(QLabel(title))
            spin=QSpinBox()
            spin.setRange(0,1000000)
            spin.setSuffix(' KiB/s')
            spin.setSpecialValueText('Unlimited')
            row.addWidget(spin)
            return pair,spin
        down_pair,self.down_limit=limit_pair('Download limit')
        self.down_limit.setValue(self.settings.value('torrentDownLimit',0,type=int))
        self.down_limit.valueChanged.connect(self.options_changed)
        up_pair,self.up_limit=limit_pair('Upload limit')
        self.up_limit.setValue(self.settings.value('torrentUpLimit',0,type=int))
        self.up_limit.valueChanged.connect(self.options_changed)
        limits_row.addWidget(down_pair)
        limits_row.addWidget(up_pair)
        layout.addWidget(limits_holder)
        interface_row=QGridLayout()
        interface_row.setColumnStretch(1,1)
        interface_row.setHorizontalSpacing(8)
        interface_row.addWidget(QLabel('Network interface'),0,0)
        self.interface=QComboBox()
        self.interface.setToolTip('Bind torrent traffic to this adapter. Select a VPN adapter to keep torrent traffic on the VPN. This is a binding, not a kill switch.')
        for label,ip in interface_choices():self.interface.addItem(label,ip)
        saved_iface=self.settings.value('torrentInterface','')
        index=self.interface.findData(saved_iface)
        self.interface.setCurrentIndex(index if index>=0 else 0)
        self.interface.currentIndexChanged.connect(self.options_changed)
        interface_row.addWidget(self.interface,0,1)
        layout.addLayout(interface_row)
        self.option_note=QLabel('Discovery and interface changes apply after all current torrents finish. Speed limits apply now.')
        self.option_note.setWordWrap(True)
        self.option_note.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
        layout.addWidget(self.option_note)
        self.tree=QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setMinimumHeight(170)
        self.tree.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.tree.setHeaderLabels(['Download','Status','Progress','Speed','Time left','Upload','Seeds / peers','Ratio','Health','Shield'])
        self.tree.setColumnWidth(0,200)
        self.tree.setColumnWidth(1,120)
        self.tree.setColumnWidth(9,150)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.context_menu)
        layout.addWidget(self.tree,1)
        self.graph=SpeedGraph()
        layout.addWidget(self.graph)
        buttons([(name,lambda a=name:self.action(a)) for name in ('Pause','Resume','Stop','Delete','Open folder','Files…')])
        buttons([('Resume from folder…',self.resume_disk),('Clear finished',self.clear_done)])
        footer=QLabel('Closing this panel keeps transfers running. Quitting Aevora stops them and keeps partial torrent files.')
        footer.setWordWrap(True)
        layout.addWidget(footer)
        layout.addStretch(0)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.setInterval(500)
        self.auto_signature_timer=QTimer(self)
        self.auto_signature_timer.setSingleShot(True)
        self.auto_signature_timer.timeout.connect(self.auto_update_signatures)
        self.auto_signature_timer.start(30000)

    def _update_vpn_summary(self,text,color='#dce9f1'):
        if not text.startswith(' • Server:'):
            self._last_vpn_short=text
        if getattr(self,'_failure_unprotected',False):
            state=getattr(self.vpn_controller,'state','')
            if state=='ERROR':
                display=('Unprotected — VPN protection failed; downloads continue without VPN '
                         '(public IP exposed)')
            else:
                display=('Unprotected — VPN reconnecting; downloads continue without VPN protection '
                         '(public IP exposed)')
            self.vpn_summary.setText(display)
            self.vpn_summary.setStyleSheet('QLabel{color:#ffb4a8;font-weight:700;font-size:13px;}')
            return
        display=text
        backend_getter=getattr(self.vpn_controller,'backend',None)
        backend=''
        if callable(backend_getter):
            try:backend=backend_getter()
            except Exception:backend=''
        if (self.vpn_controller.state=='PROTECTED' and backend=='riseup-app'):
            st=getattr(self.vpn_controller,'status',{}) or {}
            location=st.get('location') or ''
            server=st.get('server') or st.get('gateway_host') or ''
            ip=st.get('gateway_ip') or ''
            if location or server:
                detail=location or 'Unknown location'
                if server:detail+=' ('+server+(', '+ip if ip else '')+')'
                display=(getattr(self,'_last_vpn_short',text) or text)+' • Server: '+detail
        self.vpn_summary.setText(display)
        self.vpn_summary.setStyleSheet('QLabel{color:%s;font-weight:700;font-size:13px;}' % color)

    def open_vpn_settings(self):
        self.vpn.refresh()
        self.vpn_dialog.show()
        self.vpn_dialog.raise_()
        self.vpn_dialog.activateWindow()
    def session_options(self):
        s=self.settings
        def flag(key,default=True):
            if s.contains('torrent'+key):return s.value('torrent'+key,default,type=bool)
            return s.value('torrentDiscovery',default,type=bool)
        return dict(upnp=flag('Upnp'),natpmp=flag('Natpmp'),lsd=flag('Lsd'),ipv6=flag('Ipv6'),
                    utp=flag('Utp'),
                    interface=self.interface.currentData() or '',
                    download_limit=self.down_limit.value(),upload_limit=self.up_limit.value())
    def options_changed(self,*_):
        s=self.settings
        for key,box in self.discovery_boxes.items():s.setValue('torrent'+key,box.isChecked())
        s.setValue('torrentInterface',self.interface.currentData() or '')
        s.setValue('torrentDownLimit',self.down_limit.value())
        s.setValue('torrentUpLimit',self.up_limit.value())
        s.sync()
        if self.session is not None:
            limits=self.session_options()
            self.session.apply_settings({'download_rate_limit':limits['download_limit']*1024,
                                         'upload_rate_limit':limits['upload_limit']*1024})
            if not any(k=='peer' for k,_,_,_ in self.jobs.values()):
                self.session=None
                self.option_note.setText('Connection options saved.')
            else:
                self.option_note.setText('Speed limits applied. Other connection option changes apply after all current torrents finish.')
        else:
            self.option_note.setText('Connection options saved for the next torrent.')
    def select_files(self):
        key=id(self.tree.currentItem())
        if key not in self.jobs:return
        kind,h,row,folder=self.jobs[key]
        if kind!='peer' or not h:return
        try:
            if not h.status().has_metadata:
                QMessageBox.information(self,'Choose files','Wait until the torrent metadata has loaded, then try again.')
                return
            ti=h.torrent_info()
        except Exception as exc:
            QMessageBox.warning(self,'Choose files',str(exc)[:200])
            return
        current=list(h.file_priorities())
        d=QDialog(self)
        d.setWindowTitle('Choose files to download')
        d.resize(620,420)
        box=QVBoxLayout(d)
        box.addWidget(QLabel('Checked files download. Unchecked files are skipped.'))
        files=QTreeWidget()
        files.setHeaderLabels(['File','Size','Downloaded'])
        files.setRootIsDecorated(False)
        fs=ti.files()
        for i in range(ti.num_files()):
            item=QTreeWidgetItem([fs.file_path(i),'%.1f MiB'%(fs.file_size(i)/1048576),'%.0f%%'%(100*fs.file_progress(i))])
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0,Qt.CheckState.Checked if i<len(current) and current[i] else Qt.CheckState.Unchecked)
            item.setData(0,Qt.ItemDataRole.UserRole,i)
            files.addTopLevelItem(item)
        box.addWidget(files,1)
        ok=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        ok.accepted.connect(d.accept)
        ok.rejected.connect(d.reject)
        box.addWidget(ok)
        if d.exec():
            priorities=[4 if files.topLevelItem(i).checkState(0)==Qt.CheckState.Checked else 0 for i in range(files.topLevelItemCount())]
            try:
                h.prioritize_files(priorities)
                self.option_note.setText('File selection updated.')
            except Exception as exc:
                QMessageBox.warning(self,'Choose files',str(exc)[:200])
    def recall_changed(self,on):
        self.settings.setValue('partialRecall',on)
        if not on:self.settings.remove('partialFolders')
        else:
            for kind,h,row,folder in self.jobs.values():
                if kind=='peer':self.remember_folder(folder)
        self.settings.sync()
    def remember_folder(self,folder):
        if self.settings.value('partialRecall',False,type=bool):
            self.settings.setValue('partialFolders/'+Path(folder).name[:23],str(folder))
            self.settings.sync()
    def remembered(self,p):
        if not self.settings.value('partialRecall',False,type=bool):return ''
        key='partialFolders/'+torrent_prefix(p)
        path=self.settings.value(key,'')
        if not path:return ''
        try:return check_partial(p,path)
        except (OSError,ValueError):return ''
    def clear_done(self):
        for key,(kind,h,row,folder) in list(self.jobs.items()):
            if kind=='done':
                self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(row))
                del self.jobs[key]
    def resume_disk(self):
        choice=QMessageBox.question(self,'Resume torrent','Use the original magnet link? Choose No to open the original .torrent file.',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No|QMessageBox.StandardButton.Cancel)
        if choice==QMessageBox.StandardButton.Cancel:return
        if choice==QMessageBox.StandardButton.Yes:
            source,ok=QInputDialog.getText(self,'Resume torrent','Original magnet link')
            if not ok or not source.strip():return
            source=source.strip()
        else:
            f=QFileDialog.getOpenFileName(self,'Original torrent','','Torrent files (*.torrent)')[0]
            if not f:return
            source=Path(f)
        try:
            p=parameters(source)
            folder=self.remembered(p)
            if folder:
                answer=QMessageBox.question(self,'Saved partial torrent','Use this folder?\n'+folder.replace('<','‹')+'\nChoose No to browse instead.',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No|QMessageBox.StandardButton.Cancel)
                if answer==QMessageBox.StandardButton.Cancel:return
                if answer==QMessageBox.StandardButton.No:folder=''
            if not folder:folder=QFileDialog.getExistingDirectory(self,'Select the existing '+torrent_prefix(p)+'… folder',QSettings('Aegis','Browser').value('torrents/folder',''))
            if not folder:return
            if QMessageBox.question(self,'Resume torrent','Recheck files and resume sharing pieces? Peers may see your IP. Incomplete pieces can be overwritten.',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)!=QMessageBox.StandardButton.Yes:return
            self.start(p,folder,p.ti.name() if p.ti else p.name or 'Resuming',resume=True,source=source)
        except Exception as ex:QMessageBox.warning(self,'Resume failed',str(ex)[:210].replace('<','‹'))
    def panel(self):
        self.show()
        self.raise_()
        self.activateWindow()
    def configure_folder(self):
        picker=FolderPicker(self)
        picker.keep.setChecked(True)
        picker.exec()
    def pick(self):
        name=QFileDialog.getOpenFileName(self,'Open torrent','','Torrent files (*.torrent)')[0]
        if name:self.offer(Path(name))
    def paste(self):
        link,ok=QInputDialog.getText(self,'New torrent','Magnet link')
        if ok and link.strip():self.offer(link.strip())
    def offer(self,source):
        self.panel()
        try:
            p=parameters(source)
            name=p.ti.name() if p.ti else p.name or 'Magnet download'
            size=(' • %.2f GiB'%(p.ti.total_size()/1024**3)) if p.ti else ' • size unknown'
            protected=self.vpn_controller.protected_mode()
            warning=('Protected mode: Aevora will connect the torrent VPN helper and run this torrent in an isolated, kill-switched network namespace before downloading. '
                     'If protection cannot be established, the torrent will not start.' if protected else
                     'UNPROTECTED MODE: peers can see your network IP. Aevora may upload pieces while downloading. Browser privacy settings do not hide this traffic.')
            if QMessageBox.question(self,'Start torrent?', 'Download via BitTorrent?\n'+name[:150].replace('<','‹')+size+
                '\n\n'+warning+'\n\nSelect a parent folder next. Files stay on disk.',
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)!=QMessageBox.StandardButton.Yes:return
            picker=FolderPicker(self,p.ti.total_size() if p.ti else 0)
            if picker.exec():self.start(p,picker.folder,name,source=source)
        except Exception as exc:
            QMessageBox.warning(self,'Cannot start torrent',str(exc)[:300].replace('<','‹'))
    def _session_kind(self):
        return getattr(self,'session_kind',None)

    def _protected_session(self):
        return self.session is not None and self._session_kind() in ('helper','privado-app','riseup-app')

    def _has_peer_jobs(self):
        return any(k=='peer' for k,_,_,_ in self.jobs.values())

    def start(self,p,folder,name,resume=False,source=None):
        protected=self.vpn_controller.protected_mode()
        if protected:
            if source is None:
                raise VpnError('The original magnet link or .torrent file is needed for protected torrents.')
            if getattr(self,'_failure_unprotected',False):
                self._check_vpn()
            if getattr(self,'_failure_unprotected',False):
                raise VpnError('VPN protection is reconnecting. Continue mode is active for current '
                               'downloads; wait for Protected status before starting another torrent.')
            backend=getattr(self.vpn_controller,'backend',None)
            backend=backend() if callable(backend) else 'wireguard'
            kind=self._session_kind()
            if kind in ('unprotected','helper') and self.session is not None and self._has_peer_jobs():
                if kind=='unprotected':
                    raise VpnError('Finish or cancel active unprotected torrents before enabling VPN protection.')
                raise VpnError('Finish or cancel active WireGuard-helper torrents before changing VPN protection method.')
            if kind=='privado-app' and self.session is not None and self._has_peer_jobs() and backend!='privado-app':
                raise VpnError('Finish or cancel active PrivadoVPN-protected torrents before changing VPN protection method.')
            if kind=='riseup-app' and self.session is not None and self._has_peer_jobs() and backend!='riseup-app':
                raise VpnError('Finish or cancel active RiseupVPN-protected torrents before changing VPN protection method.')
            self.vpn_controller.ensure_protected(self)
            active=getattr(self.vpn_controller,'active_backend',None)
            if active is None:
                active=backend
            if active=='privado-app':
                getter=getattr(self.vpn_controller,'app_adapter_ip',None)
                adapter_ip=getter() if callable(getter) else ''
                if not adapter_ip:
                    raise VpnError('PrivadoVPN adapter address is not available. Torrent was not started.')
                if self.session is not None and kind!='privado-app':
                    if self._has_peer_jobs():
                        raise VpnError('Finish or cancel active torrents before switching to PrivadoVPN app protection.')
                    self.session=None; self.session_kind=None; self.app_adapter_ip=''
                if self.session is not None and kind=='privado-app' and self.app_adapter_ip!=adapter_ip:
                    if self._has_peer_jobs():
                        raise VpnError('PrivadoVPN adapter changed while torrents are active. Finish or cancel them first.')
                    self.session=None; self.session_kind=None; self.app_adapter_ip=''
                if self.session is None:
                    opts=self.session_options()
                    strict=dict(opts)
                    strict.update(upnp=False,natpmp=False,lsd=False,ipv6=False,interface=adapter_ip)
                    self.session=make_session(**strict)
                    self.session_kind='privado-app'
                    self.app_adapter_ip=adapter_ip
                    self.session.apply_settings({'download_rate_limit':opts['download_limit']*1024,
                                                 'upload_rate_limit':opts['upload_limit']*1024})
                    self.option_note.setText('PrivadoVPN app protection active: torrent traffic is bound only to the PrivadoVPN adapter.')
                p.save_path=check_partial(p,folder) if resume else mkdtemp(prefix=torrent_prefix(p),dir=folder)
                try:
                    h=self.session.add_torrent(p)
                    h.set_max_connections(100)
                    h.set_max_uploads(4)
                except Exception:
                    try:
                        if not resume:Path(p.save_path).rmdir()
                    except OSError:pass
                    if not self._has_peer_jobs():
                        self.session=None; self.session_kind=None; self.app_adapter_ip=''
                    raise
                self.track('peer',h,name,p.save_path,source=source)
                self.remember_folder(p.save_path)
                return h
            if active=='riseup-app':
                if self.session is not None and kind!='riseup-app':
                    if self._has_peer_jobs():
                        raise VpnError('Finish or cancel active torrents before switching to RiseupVPN app protection.')
                    self.session=None; self.session_kind=None; self.app_adapter_ip=''
                isolated_worker = getattr(self.vpn_controller, 'uses_worker_session', lambda: False)()
                if isolated_worker:
                    if self.session is not None and not getattr(self.session, 'remote', False):
                        if self._has_peer_jobs():
                            raise VpnError('Finish or cancel active torrents before switching to isolated RiseupVPN protection.')
                        self.session=None; self.session_kind=None; self.app_adapter_ip=''
                    if self.session is None or self.session_kind != 'riseup-app':
                        self.session=self.vpn_controller.open_worker_session()
                        self.session_kind='riseup-app'
                        self.app_adapter_ip=''
                        limits=self.session_options()
                        self.session.apply_settings({'download_rate_limit':limits['download_limit']*1024,
                                                     'upload_rate_limit':limits['upload_limit']*1024})
                        self.option_note.setText('RiseupVPN isolated namespace protection active: torrent traffic runs in the tunnel-bound worker inside the kill-switched namespace.')
                    p.save_path=check_partial(p,folder) if resume else mkdtemp(prefix=torrent_prefix(p),dir=folder)
                    try:
                        source_type='magnet' if isinstance(source,str) else 'torrent'
                        h=self.session.add_remote(source,source_type,p.save_path)
                    except Exception:
                        try:
                            if not resume:Path(p.save_path).rmdir()
                        except OSError:pass
                        raise
                    self.track('peer',h,name,p.save_path,source=source)
                    self.remember_folder(p.save_path)
                    return h
                if self.session is None:
                    opts=self.session_options()
                    strict=dict(opts)
                    strict.update(upnp=False,natpmp=False,lsd=False,ipv6=False,interface='')
                    self.session=make_session(**strict)
                    self.session_kind='riseup-app'
                    self.app_adapter_ip=''
                    self.session.apply_settings({'download_rate_limit':opts['download_limit']*1024,
                                                 'upload_rate_limit':opts['upload_limit']*1024})
                    self.option_note.setText('RiseupVPN app protection active: RiseupVPN tunnel and host firewall/kill switch are verified.')
                p.save_path=check_partial(p,folder) if resume else mkdtemp(prefix=torrent_prefix(p),dir=folder)
                try:
                    h=self.session.add_torrent(p)
                    h.set_max_connections(100)
                    h.set_max_uploads(4)
                except Exception:
                    try:
                        if not resume:Path(p.save_path).rmdir()
                    except OSError:pass
                    if not self._has_peer_jobs():
                        self.session=None; self.session_kind=None; self.app_adapter_ip=''
                    raise
                self.track('peer',h,name,p.save_path,source=source)
                self.remember_folder(p.save_path)
                return h
            if self.session is not None and kind!='helper' and self._has_peer_jobs():
                raise VpnError('Finish or cancel active torrents before enabling the WireGuard helper.')
            if self.session is not None and kind in ('privado-app','riseup-app') and not self._has_peer_jobs():
                self.session=None; self.session_kind=None; self.app_adapter_ip=''
            if self.session is None or not getattr(self.session,'remote',False):
                self.session=self.vpn_controller.open_worker_session()
                self.session_kind='helper'
                limits=self.session_options()
                self.session.apply_settings({'download_rate_limit':limits['download_limit']*1024,
                                             'upload_rate_limit':limits['upload_limit']*1024})
            p.save_path=check_partial(p,folder) if resume else mkdtemp(prefix=torrent_prefix(p),dir=folder)
            try:
                source_type='magnet' if isinstance(source,str) else 'torrent'
                h=self.session.add_remote(source,source_type,p.save_path)
            except Exception:
                try:
                    if not resume:Path(p.save_path).rmdir()
                except OSError:pass
                raise
            self.track('peer',h,name,p.save_path,source=source)
            self.remember_folder(p.save_path)
            return h
        if self.session is not None and self._protected_session():
            if self._has_peer_jobs():
                raise VpnError('Finish or cancel active VPN-protected torrents before switching to unprotected mode.')
            self.session=None; self.session_kind=None; self.app_adapter_ip=''
        elif self.session is not None and getattr(self.session,'remote',False):
            if self._has_peer_jobs():
                raise VpnError('Finish or cancel active VPN-protected torrents before switching to unprotected mode.')
            self.session=None; self.session_kind=None
        p.save_path=check_partial(p,folder) if resume else mkdtemp(prefix=torrent_prefix(p),dir=folder)
        if self.session is None:
            self.session=make_session(**self.session_options())
            self.session_kind='unprotected'
            self.app_adapter_ip=''
        try:
            h=self.session.add_torrent(p)
            # Match qBittorrent's per-torrent connection and upload limits.
            h.set_max_connections(100)
            h.set_max_uploads(4)
        except Exception:
            try:
                if not resume:Path(p.save_path).rmdir()
            except OSError:pass
            if not any(j[0]=='peer' for j in self.jobs.values()):
                self.session=None; self.session_kind=None
            raise
        self.track('peer',h,name,p.save_path,source=source)
        self.remember_folder(p.save_path)
        return h
    def track(self,kind,h,name,folder,source=None):
        row=QTreeWidgetItem(self.tree,[name,'Starting','—','—','—','—','—','—','—','—'])
        row.setToolTip(0,str(folder))
        self.tree.setCurrentItem(row)
        key=id(row)
        self.jobs[key]=(kind,h,row,folder)
        if kind=='peer':initial_dht_nudge(h)
        if source is not None:self.resume_sources[key]=source
        self.timer.start()
    def _guard_redirect_chain(self):
        guard=getattr(self.parent(),'guard',None)
        trail=getattr(guard,'recent_navigation',None)
        if not trail:return []
        now=time.monotonic()
        try:
            return [url for when,url in list(trail) if now-when<=15.0][-12:]
        except Exception:
            return []
    def download(self,r):
        raw_name=r.suggestedFileName()
        name=safe_filename(raw_name) or 'download'
        dest=QFileDialog.getSaveFileName(self.parent(),'Save download',str(Path(r.downloadDirectory())/name))[0]
        if not dest:r.cancel();return
        path=Path(dest)
        try:
            raw_mime=r.mimeType()
            mime=raw_mime if isinstance(raw_mime,str) else ''
        except Exception:
            mime=''
        torrent=name.lower().endswith('.torrent') or mime.split(';')[0].strip().lower()=='application/x-bittorrent'
        source_url=''
        try:
            raw_url=r.url()
            if isinstance(raw_url,QUrl):source_url=raw_url.toString()
            elif isinstance(raw_url,str):source_url=raw_url
        except Exception:
            source_url=''
        warnings=[]
        if self.shield.is_enabled():
            check=self.shield.check_download_url(source_url,raw_name,mime,self._guard_redirect_chain())
            if not check.get('allowed'):
                QMessageBox.warning(self.parent(),'Download blocked',check.get('reason') or 'Download Shield blocked this download.')
                r.cancel();return
            warnings=check.get('warnings') or []
            try:
                stage_dir,stage_path=self.shield.stage_target(path)
            except OSError as exc:
                QMessageBox.warning(self.parent(),'Download Shield','Download Shield could not create a secure staging folder: '+str(exc)[:160])
                r.cancel();return
            r.setDownloadDirectory(str(stage_dir))
            r.setDownloadFileName(stage_path.name)
        else:
            stage_dir=stage_path=None
            r.setDownloadDirectory(str(path.parent))
            r.setDownloadFileName(path.name)
        r.accept()
        kind='metadata' if torrent else 'web'
        self.track(kind,r,path.name,path.parent)
        key=id(self.tree.currentItem())
        if stage_path is not None:
            self.staged[key]={'dest':path,'stage':stage_path,'stage_dir':stage_dir,'warnings':warnings,
                              'source_url':source_url,'raw_name':raw_name,'kind':kind}
        if torrent:self.panel()
        else:self.indicator()
    def indicator(self,result=None):
        button=getattr(self,'arrow',None)
        if button is None:return
        files=[h for kind,h,_,_ in self.jobs.values() if kind=='web']
        if not files:
            if result:
                button.display({'Complete':'done','Canceled':'cancel'}.get(result,'error'),'Download '+result.lower())
            return
        if self.active_web_scans and result is None:
            button.display('busy','Download Shield scanning '+str(len(self.active_web_scans))+' download'+('' if len(self.active_web_scans)==1 else 's'))
            return
        try:
            done=sum(max(0,h.receivedBytes()) for h in files)
            sizes=[h.totalBytes() for h in files]
            paused=sum(h.isPaused() for h in files)
        except RuntimeError:return
        note=str(len(files))+(' download' if len(files)==1 else ' downloads')
        if paused:note+=' • '+str(paused)+' paused'
        if min(sizes)>0:
            value=min(1.0,done/sum(sizes))
            note+=' • '+str(int(100*value))+'%'
        else:
            value='busy'
            note+=' • %.1f MiB received'%(done/1048576)
        button.display('paused' if paused==len(files) else value,note)
    def finish(self,key,status):
        kind,h,row,folder=self.jobs[key]
        if kind=='peer':
            self.recovery_states.pop(id(h),None)
            if self.session is not None:self.session.remove_torrent(h)
            keyname='partialFolders/'+Path(folder).name[:23]
            if status in ('Complete','Canceled') and self.settings.value(keyname,'')==str(folder):
                self.settings.remove(keyname)
            if status=='Complete':self.resume_sources.pop(key,None)
        if kind in ('web','metadata') and status in ('Canceled','Stopped','Deleted'):
            staged=self.staged.pop(key,None)
            if staged:
                try:shutil.rmtree(staged.get('stage_dir'),ignore_errors=True)
                except Exception:pass
        row.setText(4,'—')
        self.jobs[key]=('done',None,row,folder)
        row.setText(1,status)
        row.setText(3,'—')
        for column in (5,6,7,8):row.setText(column,'—')
        if status=='Complete':row.setText(2,'100%')
        if not any(j[0]=='peer' for j in self.jobs.values()):
            protected=self._protected_session()
            was_fallback=self._failure_unprotected
            self.session=None
            self.session_kind=None
            self.app_adapter_ip=''
            self._vpn_paused_ids.clear()
            if was_fallback:
                self._failure_unprotected=False
                self._fallback_resume_keys.clear()
                self._vpn_outage_handled=False
                self._fallback_error=''
                if self.vpn_controller.auto_disconnect():
                    self.vpn_controller.disconnect()
            elif protected and self.vpn_controller.auto_disconnect():
                self.vpn_controller.disconnect()
        if kind=='web':self.indicator(status)
        if all(j[0]=='done' for j in self.jobs.values()) and not self.pending_scan_keys:self.timer.stop()
    def _start_web_scan(self,key,h,row,folder,kind):
        staged=self.staged.get(key)
        if not staged or not staged['stage'].is_file():return False
        source=staged.get('source_url','')
        if len(source)>4096:source=source[:4096]
        rid=self.shield.submit_web(staged['stage'],staged['dest'],staged.get('raw_name') or row.text(0),source,'',staged.get('warnings'),kind)
        self.active_web_scans[key]=rid
        self.key_records[key]=rid
        self.scan_rows[rid]=row
        self.pending_scan_keys.add(key)
        row.setText(1,SCANNING)
        row.setText(9,SCANNING)
        row.setToolTip(9,'Download Shield is scanning the staged file')
        self.timer.start()
        self.indicator()
        return True
    def _start_torrent_scan(self,key,row,folder,name):
        if key in self.active_torrent_scans:return self.active_torrent_scans[key]
        rid=self.shield.submit_torrent(folder,name)
        self.active_torrent_scans[key]=rid
        self.key_records[key]=rid
        self.scan_rows[rid]=row
        self.pending_scan_keys.add(key)
        row.setText(9,SCANNING)
        row.setToolTip(9,'Download Shield is scanning completed torrent files')
        self.timer.start()
        return rid
    def _update_row_shield(self,row,rec):
        status=rec.get('status') or UNAVAILABLE
        row.setText(9,status)
        details=rec.get('reason') or ''
        if rec.get('restored_to'):details+=' • Restored to '+rec['restored_to']
        if rec.get('sha256'):details+=' • SHA-256 '+rec['sha256'][:16]+'…'
        if rec.get('source_host'):details+=' • From '+rec['source_host']
        if rec.get('scanner'):details+=' • '+rec['scanner']
        row.setToolTip(9,details.strip(' •') or status)
        try:
            from PyQt6.QtGui import QColor
            colors={CLEAN:'#67e2c5',THREAT:'#f06960',SUSPICIOUS:'#e6a439',UNAVAILABLE:'#e6a439',SCANNING:'#8ac7db'}
            row.setForeground(9,QColor(colors.get(status,'#e6f3f8')))
        except Exception:pass
    def _shield_updated(self,rid):
        try:rec=self.shield.record(rid)
        except Exception:return
        if not rec:return
        row=self.scan_rows.get(rid)
        if row is not None:
            try:self._update_row_shield(row,rec)
            except RuntimeError:pass
        if rec.get('status') in TERMINAL:
            key=next((k for k,r in list(self.key_records.items()) if r==rid),None)
            if key is not None:
                self.pending_scan_keys.discard(key)
                if self.active_web_scans.get(key)==rid:self._finalize_web_scan(key,rid,rec)
                elif self.active_torrent_scans.get(key)==rid:self._finalize_torrent_scan(key,rid,rec)
            if all(j[0]=='done' for j in self.jobs.values()) and not self.pending_scan_keys:self.timer.stop()
        elif rec.get('status')==SCANNING and row is not None:
            try:row.setText(9,SCANNING)
            except RuntimeError:pass
        if getattr(self,'shield_dialog',None) is not None:
            try:self.shield_dialog.refresh()
            except RuntimeError:self.shield_dialog=None
    def _finalize_web_scan(self,key,rid,rec):
        self.active_web_scans.pop(key,None)
        self.staged.pop(key,None)
        if key not in self.jobs:return
        kind,h,row,folder=self.jobs[key]
        if rec.get('status')==CLEAN:
            self.finish(key,'Complete')
            self._update_row_shield(row,rec)
            if rec.get('kind')=='metadata' and rec.get('final_path'):
                QTimer.singleShot(0,lambda p=Path(rec['final_path']):self.offer(p))
        else:
            self.finish(key,rec.get('status') or UNAVAILABLE)
            row.setToolTip(1,rec.get('reason') or rec.get('status') or '')
            self._update_row_shield(row,rec)
    def _finalize_torrent_scan(self,key,rid,rec):
        self.active_torrent_scans.pop(key,None)
        row=self.scan_rows.get(rid)
        if row is not None:
            self._update_row_shield(row,rec)
            try:
                if rec.get('status')==CLEAN:row.setToolTip(1,'Scan complete: No Threats Detected')
                else:row.setToolTip(1,'Transfer complete. Download Shield: '+str(rec.get('status'))+' — '+(rec.get('reason') or '')[:180])
            except RuntimeError:pass
        self.indicator()
    def open_shield_manager(self):
        dlg=getattr(self,'shield_dialog',None)
        if dlg is not None:
            try:
                dlg.refresh();dlg.show();dlg.raise_();dlg.activateWindow();return
            except RuntimeError:self.shield_dialog=None
        parent=self.parent() if isinstance(self.parent(),QDialog) or hasattr(self.parent(),'menuBar') else self
        self.shield_dialog=ShieldManagerDialog(parent,self.shield,self)
        self.shield_dialog.show()
        self.shield_dialog.raise_()
        self.shield_dialog.activateWindow()
    def _refresh_shield_status(self):
        try:
            auto='automatic updates: on' if self.shield.auto_update_enabled() else 'automatic updates: off'
            self.shield_status.setText('Scanner: '+self.shield.signature_summary()+' • '+auto)
            shared=self.shield.shared_clamav_service_info()
            self.shield_shared_button.setVisible(bool(shared.get('supported')))
            if self.shield.shared_service_running():self.shield_shared_button.setEnabled(False)
            elif shared.get('available'):self.shield_shared_button.setEnabled(True)
            else:self.shield_shared_button.setEnabled(False)
        except Exception:
            try:self.shield_status.setText('Scanner: status unavailable')
            except RuntimeError:pass
    def _confirm_signature_admin_update(self):
        if not self.shield.signature_update_needs_admin():return True
        if not shutil.which('pkexec'):
            QMessageBox.information(self,'Update malware signatures',
                'The system ClamAV database needs administrator rights, but pkexec was not found.\n\n'
                'Run "sudo freshclam" in a terminal or enable clamav-freshclam.service.')
            return False
        return QMessageBox.question(self,'Administrator approval for signature update',
            'The ClamAV signature database is owned by the system and needs administrator approval to update.\n\n'
            'Aevora will run only this fixed command:\n    pkexec freshclam --quiet\n\n'
            'Your desktop will ask for administrator approval. Aevora never reads or stores a password. '+
            'Continue?',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes
    def update_signatures(self,*args):
        elevate=self.shield.signature_update_needs_admin()
        if elevate and not self._confirm_signature_admin_update():return False
        if self.shield.update_signatures(manual=True,elevate=elevate):
            self.shield_summary.setText('Download Shield: updating malware signatures in the background'+
                (' with administrator approval…' if elevate else '…'))
            self.shield_update_button.setEnabled(False)
            return True
        return False
    def enable_shared_clamav(self,*args):
        info=self.shield.shared_clamav_service_info()
        if not info.get('supported'):
            QMessageBox.information(self,'Shared ClamAV service',info.get('note') or 'Shared ClamAV service setup is not available.')
            return False
        if not info.get('available'):
            QMessageBox.information(self,'Shared ClamAV service',info.get('note') or 'Shared ClamAV service is already running.')
            return False
        answer=QMessageBox.question(self,'Enable shared ClamAV service?',
            'Start the system ClamAV daemon so all scans share one database in memory instead of loading about 1 GiB for each scan?\n\n'
            +str(info.get('display') or '')+'\n\nYour desktop will ask for administrator approval. Aevora runs only this fixed systemctl command.',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:return False
        if self.shield.start_shared_clamav(manual=True):
            self.shield_shared_button.setEnabled(False)
            self.shield_summary.setText('Download Shield: starting the shared ClamAV service with administrator approval…')
            return True
        return False
    def _signature_status(self,result):
        self._last_signature_result=dict(result) if isinstance(result,dict) else {'message':str(result)}
        try:self.shield_update_button.setEnabled(True)
        except RuntimeError:pass
        msg=(result or {}).get('message','') if isinstance(result,dict) else str(result)
        try:
            if msg:self.shield_summary.setText('Download Shield: '+msg)
            info=self.shield.clamav_install_info()
            self.shield_install_button.setVisible(bool(info.get('supported')))
        except RuntimeError:pass
        self._refresh_shield_status()
    def install_clamav(self,*args):
        info=self.shield.clamav_install_info()
        if not info.get('supported'):
            QMessageBox.information(self,'Install ClamAV',info.get('note') or 'ClamAV installation is not available on this system.')
            return False
        if not info.get('available'):
            QMessageBox.information(self,'Install ClamAV',(info.get('note') or 'Administrator approval is needed.')+'\n\nRun this command in a terminal:\n'+str(info.get('display') or ''))
            return False
        answer=QMessageBox.question(self,'Install ClamAV?',
            'Install ClamAV with your system package manager?\n\n'+str(info.get('display') or '')+'\n\nYour desktop will ask for administrator approval. Aevora runs only this fixed package command; a password is never read or stored by Aevora.',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:return False
        if self.shield.install_clamav(manual=True):
            self.shield_install_button.setEnabled(False)
            self.shield_summary.setText('Download Shield: installing ClamAV in the background with administrator approval…')
            return True
        return False
    def _install_status(self,result):
        try:self.shield_install_button.setEnabled(True)
        except RuntimeError:pass
        msg=(result or {}).get('message','') if isinstance(result,dict) else str(result)
        try:
            if msg:self.shield_summary.setText('Download Shield: '+msg)
            info=self.shield.clamav_install_info()
            self.shield_install_button.setVisible(bool(info.get('supported')))
        except RuntimeError:pass
        self._refresh_shield_status()
        dlg=getattr(self,'shield_dialog',None)
        if dlg is not None:
            try:dlg.install_finished(result)
            except RuntimeError:self.shield_dialog=None
    def auto_update_signatures(self):
        try:
            if not self.shield.is_enabled() or not self.shield.auto_update_enabled():return
            today=time.strftime('%Y-%m-%d')
            if self.settings.value('shieldLastUpdateCheck','')==today:return
            self.settings.setValue('shieldLastUpdateCheck',today)
            self.settings.sync()
            needs_admin=self.shield.signature_update_needs_admin()
            if needs_admin:
                interactive=False
                try:
                    from PyQt6.QtWidgets import QApplication
                    interactive=(QApplication.platformName()!='offscreen' and self.window().isVisible())
                except Exception:interactive=False
                if interactive and shutil.which('pkexec') and self._confirm_signature_admin_update():
                    self.shield.update_signatures(manual=True,elevate=True)
                    self.shield_summary.setText('Download Shield: updating malware signatures in the background with administrator approval…')
                    self.shield_update_button.setEnabled(False)
                    return
                # Background runs never elevate silently. Record the real status so
                # Settings/Downloads show that administrator approval is needed.
                self.shield.update_signatures(manual=False)
                return
            self.shield.update_signatures(manual=False)
        except Exception:pass
    def open_download(self,key):
        rid=self.key_records.get(key)
        if not rid:
            QMessageBox.information(self,'Download Shield','No scan record exists for this item. Download it again to have it scanned.')
            return False
        return self.open_record(self.shield.record(rid))
    def open_record(self,rec):
        if not rec:return False
        status=rec.get('status')
        if status!=CLEAN:
            QMessageBox.warning(self,'Download Shield','Opening is blocked while the scan status is: '+str(status)+'.\n\n'+(rec.get('reason') or '')+'\n\nUse Shield manager to rescan, restore or delete the file.')
            self.open_shield_manager()
            return False
        if rec.get('kind') in ('web','metadata'):
            p=Path(rec.get('final_path') or '')
            if p.is_file():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
                return True
            QMessageBox.information(self,'Download Shield','The scanned file is no longer at its saved location.')
            return False
        if rec.get('kind')=='torrent':
            folder=Path(rec.get('folder') or rec.get('dest') or '')
            if not folder.is_dir():
                QMessageBox.information(self,'Download Shield','The torrent folder is no longer available.')
                return False
            files=[p for p in sorted(folder.rglob('*')) if p.is_file() and not p.is_symlink() and not any(part.startswith('.') for part in p.relative_to(folder).parts)]
            target=files[0] if len(files)==1 else folder
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
            return True
        return False
    def context_menu(self,pos):
        item=self.tree.itemAt(pos)
        if item is None:return None
        self.tree.setCurrentItem(item)
        menu=QMenu(self)
        for label in ('Pause','Resume','Stop','Delete'):
            menu.addAction(label,lambda a=label:self.action(a))
        menu.addSeparator()
        for label in ('Open folder','Files…'):
            menu.addAction(label,lambda a=label:self.action(a))
        menu.exec(self.tree.viewport().mapToGlobal(pos))
        return menu
    def _stop_torrent(self,key):
        kind,h,row,folder=self.jobs[key]
        if kind!='peer' or not h:return False
        try:
            self.finish(key,'Stopped')
        except (RuntimeError,RemoteError) as exc:
            QMessageBox.warning(self,'Stop torrent',str(exc)[:200])
            return False
        row.setToolTip(1,'Stopped. Partial files remain. Use Resume or Resume from folder.')
        return True
    def _resume_stopped(self,key):
        source=self.resume_sources.get(key)
        if source is None:
            self.resume_disk()
            return None
        kind,h,row,folder=self.jobs[key]
        try:
            p=parameters(source)
            handle=self.start(p,folder,row.text(0) or 'Torrent',resume=True,source=source)
        except Exception as exc:
            QMessageBox.warning(self,'Resume torrent',str(exc)[:210].replace('<','‹'))
            return None
        index=self.tree.indexOfTopLevelItem(row)
        if index>=0:self.tree.takeTopLevelItem(index)
        self.jobs.pop(key,None)
        self.resume_sources.pop(key,None)
        return handle
    def _ask_delete(self,folder):
        d=QMessageBox(self)
        d.setWindowTitle('Delete torrent')
        d.setText('Remove this torrent from Aevora?')
        d.setInformativeText('Partial files are kept unless you choose to delete them.\nFolder: '+str(folder).replace('<','‹'))
        only=d.addButton('Remove torrent only',QMessageBox.ButtonRole.AcceptRole)
        both=d.addButton('Remove torrent and files…',QMessageBox.ButtonRole.DestructiveRole)
        cancel=d.addButton(QMessageBox.StandardButton.Cancel)
        d.setDefaultButton(cancel)
        d.exec()
        clicked=d.clickedButton()
        if clicked is only:return 'only'
        if clicked is both:return 'files'
        return None
    def _confirm_delete(self,folder):
        answer=QMessageBox.question(self,'Delete downloaded files',
            'Delete downloaded files in this folder?\n'+str(folder).replace('<','‹')+'\n\nThis cannot be undone.',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        return answer==QMessageBox.StandardButton.Yes
    def delete_current(self,key=None):
        if key is None:key=id(self.tree.currentItem())
        if key not in self.jobs:return False
        kind,h,row,folder=self.jobs[key]
        is_torrent=kind=='peer' or (kind=='done' and bool(re.match(r'^Aegis-[0-9a-f]{16}-',Path(folder).name)))
        if not is_torrent:return False
        choice=self._ask_delete(folder)
        if choice is None:return False
        if choice=='files' and not self._confirm_delete(folder):return False
        if kind=='peer':
            try:self.finish(key,'Deleted')
            except (RuntimeError,RemoteError) as exc:QMessageBox.warning(self,'Delete torrent',str(exc)[:200])
        deleted=True
        if choice=='files':
            try:safe_delete_folder(folder)
            except (OSError,ValueError) as exc:
                deleted=False
                QMessageBox.warning(self,'Delete downloaded files',str(exc)[:240])
            else:
                keyname='partialFolders/'+Path(folder).name[:23]
                if self.settings.value(keyname,'')==str(folder):self.settings.remove(keyname)
        index=self.tree.indexOfTopLevelItem(row)
        if index>=0:self.tree.takeTopLevelItem(index)
        self.jobs.pop(key,None)
        self.resume_sources.pop(key,None)
        if not any(j[0]=='peer' for j in self.jobs.values()):self.timer.stop()
        return deleted
    def action(self,a):
        key=id(self.tree.currentItem())
        if key not in self.jobs:return
        kind,h,row,folder=self.jobs[key]
        if a=='Open file':return self.open_download(key)
        if a=='Open folder':QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)));return
        if a=='Files…':self.select_files();return
        if a=='Delete':return self.delete_current(key)
        if a in ('Stop','Cancel'):
            if kind=='peer':return self._stop_torrent(key)
            if key in self.active_web_scans:
                QMessageBox.information(self,'Download Shield','Wait for the Download Shield scan to finish before closing this item.')
                return
            if h:h.cancel()
            self.finish(key,'Canceled')
            return
        if not h:
            if a=='Resume':
                if key in self.resume_sources:return self._resume_stopped(key)
                self.resume_disk()
            return
        if a=='Pause':
            if kind=='peer':h.pause()
        else:
            protected=self._protected_session() or (self.session is not None and getattr(self.session,'remote',False))
            if protected and self.vpn_controller.state!='PROTECTED':
                self.option_note.setText('VPN protection is not ready. Torrents stay paused until it is restored.')
                return
            h.resume()
    def _maybe_recover_torrent(self,handle,status):
        """Local-session auto-recovery. Isolated workers recover themselves."""
        if self.session is None or getattr(self.session,'remote',False) or isinstance(handle,RemoteHandle):
            return []
        now=time.monotonic()
        state=self.recovery_states.get(id(handle))
        if state is None:
            state=new_recovery_state(now)
            self.recovery_states[id(handle)]=state
        if not recovery_due(status,state,now):
            return []
        return recover_torrent(handle,self.session,status,state,now)
    def _failure_policy_continue(self):
        getter=getattr(self.vpn_controller,'failure_mode',None)
        if not callable(getter):
            return False
        try:
            return getter()=='continue'
        except Exception:
            return False

    def _uses_isolated_worker(self):
        getter=getattr(self.vpn_controller,'uses_worker_session',None)
        if callable(getter):
            try:
                return bool(getter())
            except Exception:
                return False
        return bool(getattr(getattr(self.vpn_controller,'riseup',None),'isolated',False))

    def _migrate_to_unprotected_fallback(self,state=''):
        """Move active peer jobs to a host session after VPN loss with consent."""
        if self._failure_unprotected or not self._uses_isolated_worker():
            return False
        jobs=[(key,kind,h,row,folder) for key,(kind,h,row,folder) in list(self.jobs.items())
              if kind=='peer' and h is not None]
        if not jobs:
            return False
        prepared=[]
        for key,kind,h,row,folder in jobs:
            source=self.resume_sources.get(key)
            if source is None:
                self._fallback_error='the original torrent source is unavailable'
                return False
            try:
                p=parameters(source)
                save_path=check_partial(p,folder)
                paused=bool(h.status().paused) and id(h) not in self._vpn_paused_ids
            except Exception as exc:
                self._fallback_error=str(exc)[:140]
                return False
            prepared.append((key,h,row,folder,source,p,save_path,paused))
        old_session=self.session
        local=None
        added=[]
        try:
            opts=self.session_options()
            local=make_session(**opts)
            for key,h,row,folder,source,p,save_path,paused in prepared:
                p2=parameters(source)
                p2.save_path=save_path
                nh=local.add_torrent(p2)
                nh.set_max_connections(100)
                nh.set_max_uploads(4)
                try:nh.pause()
                except Exception:pass
                added.append((key,nh,row,folder,paused))
            local.apply_settings({'download_rate_limit':opts['download_limit']*1024,
                                  'upload_rate_limit':opts['upload_limit']*1024})
            # Remove the old handles without deleting files. The local handles are
            # paused, so only one session can own each torrent at a time.
            for key,h,row,folder,source,p,save_path,paused in prepared:
                try:
                    if not paused:h.pause()
                except Exception:pass
                try:
                    old_session.remove_torrent(h)
                except Exception:pass
            active=set()
            for key,nh,row,folder,paused in added:
                self.jobs[key]=('peer',nh,row,folder)
                if not paused:
                    try:
                        nh.resume()
                        active.add(key)
                    except Exception:pass
            self.session=local
            self.session_kind='unprotected'
            self.app_adapter_ip=''
            self._failure_unprotected=True
            self._fallback_resume_keys=active
            self._vpn_paused_ids.clear()
            self._vpn_outage_handled=True
            self._fallback_error=''
            self._fallback_retry_at=0.0
            self.option_note.setText('RECONNECTING / UNPROTECTED: VPN protection lost. Continue mode is active: torrents resumed WITHOUT VPN protection and your public IP is exposed. Partial files preserved. Protected mode restores automatically when the VPN reconnects.')
            self._update_vpn_summary('Unprotected — VPN reconnecting; downloads continue without VPN protection (public IP exposed)','#ffb4a8')
            return True
        except Exception as exc:
            if local is not None:
                for key,nh,row,folder,paused in added:
                    try:local.remove_torrent(nh)
                    except Exception:pass
            self._fallback_error=str(exc)[:140]
            return False

    def _restore_protected_from_fallback(self):
        """Move fallback downloads back into the verified isolated worker."""
        if not self._failure_unprotected:
            return True
        jobs=[(key,kind,h,row,folder) for key,(kind,h,row,folder) in list(self.jobs.items())
              if kind=='peer' and h is not None]
        local=self.session
        if not jobs or local is None or self._session_kind()!='unprotected':
            self._failure_unprotected=False
            self._fallback_resume_keys.clear()
            return True
        prepared=[]
        for key,kind,h,row,folder in jobs:
            source=self.resume_sources.get(key)
            if source is None:
                return False
            try:
                p=parameters(source)
                save_path=check_partial(p,folder)
                paused=bool(h.status().paused)
            except Exception:
                return False
            prepared.append((key,h,row,folder,source,p,save_path,paused))
        for key,h,row,folder,source,p,save_path,paused in prepared:
            try:h.pause()
            except Exception:pass
        try:
            remote=self.vpn_controller.open_worker_session()
        except Exception as exc:
            for key,h,row,folder,source,p,save_path,paused in prepared:
                if not paused:
                    try:h.resume()
                    except Exception:pass
            self.option_note.setText('VPN reconnected, but the isolated torrent worker is not ready; downloads continue temporarily without VPN protection. Protected restore will retry automatically.')
            return False
        added=[]
        try:
            for key,h,row,folder,source,p,save_path,paused in prepared:
                source_type='magnet' if isinstance(source,str) else 'torrent'
                nh=remote.add_remote(source,source_type,save_path)
                if paused:
                    try:nh.pause()
                    except Exception:pass
                added.append((key,nh,row,folder,paused))
            for key,h,row,folder,source,p,save_path,paused in prepared:
                try:local.remove_torrent(h)
                except Exception:pass
            for key,nh,row,folder,paused in added:
                self.jobs[key]=('peer',nh,row,folder)
            opts=self.session_options()
            remote.apply_settings({'download_rate_limit':opts['download_limit']*1024,
                                   'upload_rate_limit':opts['upload_limit']*1024})
            self.session=remote
            self.session_kind='riseup-app'
            self._failure_unprotected=False
            self._fallback_resume_keys.clear()
            self._vpn_paused_ids.clear()
            self._vpn_outage_handled=True
            self._fallback_error=''
            st=getattr(self.vpn_controller,'status',{}) or {}
            server=st.get('location') or st.get('server') or ''
            self.option_note.setText('VPN protection restored'+((' on '+server) if server else '')+'. Torrents moved back to the isolated VPN kill-switched worker; partial files preserved.')
            self._update_vpn_summary('Protected — VPN and kill switch active','#9ff0c0')
            return True
        except Exception as exc:
            for key,nh,row,folder,paused in added:
                try:remote.remove_torrent(nh)
                except Exception:pass
            for key,h,row,folder,source,p,save_path,paused in prepared:
                if not paused:
                    try:h.resume()
                    except Exception:pass
            self.option_note.setText('VPN reconnected, but moving torrents back to the protected worker failed (%s). Downloads continue temporarily without VPN protection and restore will retry.' % str(exc)[:140])
            self._update_vpn_summary('Unprotected — VPN restored but protected restore is retrying (public IP exposed)','#ffb4a8')
            return False

    def _set_vpn_wait_note(self,state,kind):
        if state=='SWITCHING':
            self.option_note.setText('Switching RiseupVPN server inside the isolated namespace. Torrents paused; partial files are kept and they resume after the new tunnel and worker are verified.')
        elif kind=='privado-app':
            self.option_note.setText('PrivadoVPN protection is not ready. Torrents paused; they resume only after protection is restored.')
        elif kind=='riseup-app':
            text='RiseupVPN protection is not ready. Torrents paused; they resume only after protection is restored.'
            if self._failure_policy_continue() and self._fallback_error:
                text+=' Continue-without-VPN could not start: '+self._fallback_error
            self.option_note.setText(text)
        else:
            self.option_note.setText('VPN protection is not ready. Torrents paused; they resume only after protection is restored.')

    def _show_unprotected_fallback(self,state):
        self._update_vpn_summary('Unprotected — VPN reconnecting; downloads continue without VPN protection (public IP exposed)','#ffb4a8')
        if state=='ERROR':
            self.option_note.setText('UNPROTECTED: VPN protection failed. Continue mode is active: downloads continue WITHOUT VPN protection and your public IP is exposed. Partial files preserved. Protected mode restores when VPN reconnects.')
        else:
            self.option_note.setText('RECONNECTING / UNPROTECTED: VPN protection lost. Continue mode is active: downloads continue WITHOUT VPN protection and your public IP is exposed. Partial files preserved. Protected mode restores automatically when the VPN reconnects.')

    def _check_vpn(self):
        self.vpn_controller.poll_status()
        state=self.vpn_controller.state
        if self._failure_unprotected:
            if state=='PROTECTED':
                if self._restore_protected_from_fallback():
                    self._last_vpn_state=state
                    return
            self._show_unprotected_fallback(state)
            self._last_vpn_state=state
            return
        protected=self._protected_session() or (self.session is not None and getattr(self.session,'remote',False))
        if protected:
            kind=self._session_kind()
            if state=='ERROR':
                for key,(k,h,row,folder) in list(self.jobs.items()):
                    if k=='peer':
                        self.finish(key,'Error')
                        row.setToolTip(1,'VPN protection failed. Torrent stopped; partial files remain.')
                self.option_note.setText('VPN protection failed. Torrents stopped; partial files remain.')
                self.session=None; self.session_kind=None; self.app_adapter_ip=''
                self._vpn_paused_ids.clear()
                self._vpn_outage_handled=False
                self._failure_unprotected=False
                self._fallback_resume_keys.clear()
            elif state!='PROTECTED':
                first_outage=self._last_vpn_state=='PROTECTED' or not self._vpn_outage_handled
                if first_outage:
                    self._vpn_outage_handled=True
                    self._fallback_error=''
                    self._fallback_retry_at=0.0
                if (self._failure_policy_continue() and
                        time.monotonic()>=self._fallback_retry_at):
                    if self._migrate_to_unprotected_fallback(state):
                        self._last_vpn_state=state
                        return
                    self._fallback_retry_at=time.monotonic()+2.0
                if first_outage:
                    for key,(k,h,row,folder) in list(self.jobs.items()):
                        if k!='peer':continue
                        try:
                            if not h.status().paused:
                                h.pause()
                                self._vpn_paused_ids.add(id(h))
                        except Exception:pass
                self._set_vpn_wait_note(state,kind)
            elif self._last_vpn_state!='PROTECTED' and self._last_vpn_state in ('RECONNECTING','AUTH_FAILED','CONNECTING','SWITCHING'):
                for key,(k,h,row,folder) in list(self.jobs.items()):
                    if k=='peer' and id(h) in self._vpn_paused_ids:
                        try:h.resume()
                        except Exception:pass
                self._vpn_paused_ids.clear()
                self._vpn_outage_handled=False
                self._fallback_error=''
                self._fallback_retry_at=0.0
                st=getattr(self.vpn_controller,'status',{}) or {}
                server=st.get('location') or st.get('server') or ''
                self.option_note.setText('VPN protection restored'+((' on '+server) if server else '')+'. Torrents resumed; partial files preserved.')
                if kind == 'privado-app':
                    self._update_vpn_summary('Protected — PrivadoVPN app connected; torrents bound to its adapter (not an OS kill switch)','#9ff0c0')
                else:
                    self._update_vpn_summary('Protected — VPN and kill switch active','#9ff0c0')
            elif state=='PROTECTED':
                self._vpn_outage_handled=False
        self._last_vpn_state=state
    def refresh(self):
        self._check_vpn()
        health={'active_torrents':0,'rate_bps':0,'seeds':0,'peers':0}
        for key,(kind,h,row,folder) in list(self.jobs.items()):
            if kind=='done':continue
            if key in self.active_web_scans:continue
            try:
                if kind=='peer':
                    s=h.status()
                    if s.errc.value():self.finish(key,'Error');row.setToolTip(1,s.errc.message());continue
                    if s.is_seeding or s.is_finished:
                        if key not in self.active_torrent_scans:
                            self._start_torrent_scan(key,row,folder,s.name or row.text(0))
                        self.finish(key,'Complete')
                        continue
                    self._maybe_recover_torrent(h,s)
                    if s.name:row.setText(0,s.name)
                    row.setText(1,'Paused' if s.paused else 'Downloading' if s.has_metadata else 'Finding peers')
                    row.setText(2,'%.1f%%'%(100*s.progress))
                    row.setText(3,format_speed(s.download_rate))
                    left=max(0,s.total_wanted-s.total_wanted_done)
                    rate=s.download_payload_rate
                    seconds=left//rate if rate else 0
                    row.setText(4,('%dh %02dm'%(seconds//3600,seconds//60%60) if seconds>=3600 else '%dm %02ds'%(seconds//60,seconds%60)) if left and rate and not s.paused else '—')
                    row.setText(5,format_speed(s.upload_rate))
                    row.setText(6,'%d / %d'%(s.num_seeds,s.num_peers))
                    ratio=s.all_time_upload/max(1,s.all_time_download)
                    row.setText(7,'%.2f'%ratio)
                    row.setToolTip(7,'Downloaded %.1f MiB • Uploaded %.1f MiB'%(s.all_time_download/1048576,s.all_time_upload/1048576))
                    row.setText(8,'Good' if s.num_complete>=5 else 'OK' if s.num_complete>=1 else 'Limited' if s.num_peers>0 else 'Searching')
                    if not s.paused:
                        health['active_torrents']+=1
                        health['rate_bps']+=max(0,int(getattr(s,'download_rate',0) or 0))
                        health['seeds']+=max(0,int(getattr(s,'num_seeds',0) or 0))
                        health['peers']+=max(0,int(getattr(s,'num_peers',0) or 0))
                elif h.state()==h.DownloadState.DownloadInterrupted and h.isPaused():
                    row.setText(1,'Interrupted')
                    row.setToolTip(1,h.interruptReasonString())
                elif h.isFinished():
                    ok=h.state()==h.DownloadState.DownloadCompleted
                    staged=self.staged.get(key)
                    if ok and self.shield.is_enabled() and staged and staged['stage'].is_file() and kind in ('web','metadata'):
                        if self._start_web_scan(key,h,row,folder,kind):continue
                    self.finish(key,'Complete' if ok else 'Stopped')
                    if ok and kind=='metadata':
                        path=Path(folder)/h.downloadFileName()
                        QTimer.singleShot(0,lambda p=path:self.offer(p))
                else:
                    row.setText(1,'Paused' if h.isPaused() else 'Downloading')
                    row.setText(2,'%.1f%%'%(100*h.receivedBytes()/h.totalBytes()) if h.totalBytes()>0 else '%d KiB'%(h.receivedBytes()//1024))
            except (RuntimeError,RemoteError) as exc:
                self.finish(key,'Stopped')
                row.setToolTip(1,str(exc)[:180])
        handle=None
        current=self.tree.currentItem()
        if current is not None and id(current) in self.jobs and self.jobs[id(current)][0]=='peer':
            handle=self.jobs[id(current)][1]
        if handle is None:
            handle=next((h for kind,h,_,_ in self.jobs.values() if kind=='peer'),None)
        if handle is not None:
            try:
                s=handle.status()
                self.graph.add(s.download_rate,s.upload_rate)
            except RuntimeError:pass
        if (self._session_kind()=='riseup-app' and
                getattr(getattr(self.vpn_controller,'riseup',None),'isolated',False)):
            try:self.vpn_controller.riseup.report_health(health)
            except Exception:pass
        self.indicator()
    def shutdown(self):
        kind=self._session_kind()
        remote=self.session is not None and (kind=='helper' or getattr(self.session,'remote',False))
        app_active=(getattr(self.vpn_controller,'active_backend',None) in ('privado-app','riseup-app') or
                    getattr(getattr(self.vpn_controller,'privado',None),'is_active',lambda:False)() or
                    getattr(getattr(self.vpn_controller,'riseup',None),'is_active',lambda:False)() or
                    getattr(getattr(self.vpn_controller,'riseup',None),'is_owned',lambda:False)())
        if not self.timer.isActive():
            if remote and self.session is not None:
                self.session.shutdown();self.session=None;self.session_kind=None
            elif app_active and self.session is not None:
                self.session=None;self.session_kind=None;self.app_adapter_ip=''
            if self.vpn_controller.process is not None or app_active:
                self.vpn_controller.shutdown()
            self.vpn.shutdown()
            return True
        if QMessageBox.question(self.parent(),'Quit Aevora?','Stop all downloads? Partial torrent files will remain. To resume a torrent later, keep the original link or .torrent file and use Resume from folder.',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return False
        self.timer.stop()
        if remote and self.session is not None:
            self.session.shutdown()
        else:
            for kind,h,_,_ in self.jobs.values():
                if kind=='peer' and self.session is not None:self.session.remove_torrent(h)
                elif h and kind!='peer':h.cancel()
        self.jobs.clear()
        self.session=None
        self.session_kind=None
        self.app_adapter_ip=''
        self.vpn_controller.shutdown()
        self.vpn.shutdown()
        return True

class ShieldManagerDialog(QDialog):
    """Readable scan history, quarantine controls and signature updates."""
    def __init__(self,parent,shield,owner=None):
        super().__init__(parent)
        self.shield=shield
        self.owner=owner
        self._last_result=None
        self._last_install=None
        self.setWindowTitle('Aevora • Download Shield')
        self.setMinimumSize(700,440)
        self.resize(1040,640)
        self.setStyleSheet("""
        QDialog{background:#101d26}
        QLabel{color:#e6f3f8;font:13px sans-serif;font-weight:normal}
        QCheckBox{color:#e6f3f8;font:13px sans-serif;spacing:6px;background:transparent;padding:2px}
        QPushButton{background:#203441;color:#eff8ff;padding:7px 10px;border:1px solid transparent;border-radius:6px;font:13px sans-serif}
        QPushButton:hover{background:#325565}
        QPushButton:disabled{color:#8aa0ae;background:#182a35}
        QTreeWidget,QTreeWidget::item{color:#eff8ff;background:#142832;alternate-background-color:#182e3b;font:13px sans-serif}
        QHeaderView::section{background:#203441;color:#cfe6f2;padding:5px;border:none;border-right:1px solid #101d26}
        """)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(12,12,12,12)
        layout.setSpacing(8)
        self.scanner_label=QLabel('Scanner: checking…')
        self.scanner_label.setWordWrap(True)
        layout.addWidget(self.scanner_label)
        self.result_label=QLabel('Files and hashes stay on this device. Nothing is uploaded.')
        self.result_label.setWordWrap(True)
        layout.addWidget(self.result_label)
        self.quarantine_only=QCheckBox('Show quarantined items only')
        self.quarantine_only.toggled.connect(lambda *_:self.refresh())
        layout.addWidget(self.quarantine_only)
        self.tree=QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(['File','Status','Details','Size','Date'])
        self.tree.setColumnWidth(0,210)
        self.tree.setColumnWidth(1,140)
        self.tree.setColumnWidth(3,80)
        self.tree.setColumnWidth(4,150)
        header=self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.SingleSelection)
        layout.addWidget(self.tree,1)
        buttons=QHBoxLayout()
        def button(label,fn):
            b=QPushButton(label)
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            buttons.addWidget(b)
            return b
        self.open_button=button('Open file',self.open_selected)
        self.rescan_button=button('Rescan',self.rescan_selected)
        self.restore_button=button('Restore…',self.restore_selected)
        self.delete_button=button('Delete',self.delete_selected)
        self.update_button=button('Update signatures',self.update_signatures)
        self.install_button=button('Install ClamAV…',self.install_clamav)
        self.shared_button=button('Shared ClamAV service…',self.enable_shared_clamav)
        self.shared_button.setToolTip('Start the system ClamAV daemon with administrator approval to share one in-memory database.')
        self.install_button.setToolTip('Install the system ClamAV package with administrator approval.')
        buttons.addStretch(1)
        close=button('Close',self.reject)
        layout.addLayout(buttons)
        shield.updated.connect(self._shield_updated)
        shield.signature_status.connect(self.signature_finished)
        shield.install_status.connect(self.install_finished)
        self.refresh()

    def _shield_updated(self,rid):
        try:self.refresh()
        except RuntimeError:pass

    def refresh(self):
        selected=None
        current=self.tree.currentItem()
        if current is not None:selected=current.data(0,Qt.ItemDataRole.UserRole)
        self.tree.clear()
        only_quarantine=self.quarantine_only.isChecked()
        for rec in self.shield.records():
            has_quarantine=bool(rec.get('quarantine_path') or rec.get('quarantined_files'))
            if only_quarantine and not has_quarantine:continue
            details=rec.get('reason') or ''
            if rec.get('restored_to'):details+=' • Restored to '+rec['restored_to']
            if rec.get('source_host'):details+=' • From '+rec['source_host']
            if rec.get('sha256'):details+=' • SHA-256 '+rec['sha256'][:16]+'…'
            if rec.get('findings'):details+=' • Detections: '+str(len(rec['findings']))
            size=rec.get('size') or 0
            if size>=1048576:size_text='%.1f MiB'%(size/1048576)
            elif size>=1024:size_text='%.1f KiB'%(size/1024)
            elif size:size_text=str(size)+' B'
            else:size_text='—'
            item=QTreeWidgetItem([rec.get('name','download'),rec.get('status',''),details.strip(' •'),size_text,
                                  time.strftime('%Y-%m-%d %H:%M',time.localtime(rec.get('created') or time.time()))])
            item.setData(0,Qt.ItemDataRole.UserRole,rec.get('id'))
            item.setToolTip(2,details.strip(' •'))
            try:
                from PyQt6.QtGui import QColor
                colors={CLEAN:'#67e2c5',THREAT:'#f06960',SUSPICIOUS:'#e6a439',UNAVAILABLE:'#e6a439',SCANNING:'#8ac7db'}
                item.setForeground(1,QColor(colors.get(rec.get('status'),'#e6f3f8')))
            except Exception:pass
            self.tree.addTopLevelItem(item)
            if selected and rec.get('id')==selected:self.tree.setCurrentItem(item)
        try:
            info=self.shield.signature_info()
            self.scanner_label.setText('Scanner: '+self.shield.signature_summary()+
                (' • automatic updates: on' if self.shield.auto_update_enabled() else ' • automatic updates: off'))
            if info.get('update_running'):self.update_button.setEnabled(False)
            elif self._last_result is None:self.update_button.setEnabled(True)
            install=self.shield.clamav_install_info()
            self.install_button.setVisible(bool(install.get('supported')))
            if self.shield.install_running():self.install_button.setEnabled(False)
            elif not self._last_install:self.install_button.setEnabled(True)
            shared=self.shield.shared_clamav_service_info()
            self.shared_button.setVisible(bool(shared.get('supported')))
            if self.shield.shared_service_running():self.shared_button.setEnabled(False)
            elif shared.get('available'):self.shared_button.setEnabled(True)
            else:self.shared_button.setEnabled(False)
        except Exception:
            self.scanner_label.setText('Scanner: status unavailable')
        counts=self.shield.summary()
        quarantine_count=counts.get('quarantined',0)
        if self._last_result is None:
            self.result_label.setText('Files and hashes stay on this device. Nothing is uploaded. Quarantined items: '+str(quarantine_count))

    def _selected_record(self):
        item=self.tree.currentItem()
        if item is None:
            QMessageBox.information(self,'Download Shield','Select an item first.')
            return None
        rid=item.data(0,Qt.ItemDataRole.UserRole)
        rec=self.shield.record(rid) if rid else None
        if not rec:QMessageBox.information(self,'Download Shield','This item is no longer available.')
        return rec

    def open_selected(self):
        rec=self._selected_record()
        if not rec:return False
        if rec.get('status')!=CLEAN:
            QMessageBox.warning(self,'Download Shield','Opening is blocked while the scan status is: '+str(rec.get('status'))+'.\n\n'+(rec.get('reason') or '')+'\n\nUse Restore to save it explicitly, Rescan, or Delete it.')
            return False
        if self.owner is not None:
            return self.owner.open_record(rec)
        QMessageBox.information(self,'Download Shield','Open is available from the Downloads window.')
        return False

    def rescan_selected(self):
        rec=self._selected_record()
        if not rec:return False
        self.shield.rescan(rec['id'])
        self.refresh()
        return True

    def restore_selected(self):
        rec=self._selected_record()
        if not rec:return False
        has_quarantine=bool(rec.get('quarantine_path') or rec.get('quarantined_files'))
        if not has_quarantine:
            QMessageBox.information(self,'Download Shield','Nothing to restore. Only files held in quarantine can be restored.')
            return False
        answer=QMessageBox.question(self,'Restore from quarantine?',
            'Restoring saves this file outside quarantine without a clean scan.\n\nStatus: '+str(rec.get('status'))+'\n'+
            (('Reason: '+rec.get('reason')+'\n\n') if rec.get('reason') else '')+
            'Only continue if you trust the source and accept the risk.',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:return False
        path=self.shield.restore(rec['id'])
        self.refresh()
        if path:QMessageBox.information(self,'Restored','Saved to:\n'+path)
        else:QMessageBox.warning(self,'Restore failed','The quarantined file could not be restored.')
        return bool(path)

    def delete_selected(self):
        rec=self._selected_record()
        if not rec:return False
        has_quarantine=bool(rec.get('quarantine_path') or rec.get('quarantined_files'))
        if has_quarantine:
            answer=QMessageBox.question(self,'Delete quarantined files?',
                'Delete the quarantined file(s) permanently? This cannot be undone.',
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        else:
            answer=QMessageBox.question(self,'Remove scan record?',
                'Remove this scan record? Downloaded files are not deleted.',
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:return False
        self.shield.delete(rec['id'])
        self.refresh()
        return True

    def _confirm_admin_update(self):
        if not self.shield.signature_update_needs_admin():return True
        if not shutil.which('pkexec'):
            QMessageBox.information(self,'Update malware signatures',
                'The system ClamAV database needs administrator rights, but pkexec was not found.\n\n'
                'Run "sudo freshclam" or enable clamav-freshclam.service.')
            return False
        return QMessageBox.question(self,'Administrator approval for signature update',
            'The ClamAV signature database is owned by the system and needs administrator approval to update.\n\n'
            'Aevora will run only: pkexec freshclam --quiet\n\nYour desktop will ask for administrator approval. Continue?',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes
    def update_signatures(self):
        elevate=self.shield.signature_update_needs_admin()
        if elevate and not self._confirm_admin_update():return False
        if self.shield.update_signatures(manual=True,elevate=elevate):
            self.update_button.setEnabled(False)
            self.scanner_label.setText('Scanner: updating malware signatures in the background'+
                (' with administrator approval…' if elevate else '…'))
            return True
        return False
    def enable_shared_clamav(self):
        info=self.shield.shared_clamav_service_info()
        if not info.get('supported'):
            QMessageBox.information(self,'Shared ClamAV service',info.get('note') or 'Shared ClamAV service setup is not available.')
            return False
        if not info.get('available'):
            QMessageBox.information(self,'Shared ClamAV service',info.get('note') or 'Shared ClamAV service is already running.')
            return False
        answer=QMessageBox.question(self,'Enable shared ClamAV service?',
            'Start the system ClamAV daemon so all scans share one database in memory instead of loading about 1 GiB per scan?\n\n'
            +str(info.get('display') or '')+'\n\nYour desktop will ask for administrator approval.',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:return False
        if self.shield.start_shared_clamav(manual=True):
            self.shared_button.setEnabled(False)
            self.scanner_label.setText('Scanner: starting the shared ClamAV service with administrator approval…')
            return True
        return False

    def signature_finished(self,result):
        self._last_result=result if isinstance(result,dict) else {'message':str(result)}
        try:
            self.result_label.setText(self._last_result.get('message') or 'Signature update finished')
            self.update_button.setEnabled(True)
            self.refresh()
        except RuntimeError:pass

    def install_clamav(self):
        info=self.shield.clamav_install_info()
        if not info.get('supported'):
            QMessageBox.information(self,'Install ClamAV',info.get('note') or 'ClamAV installation is not available on this system.')
            return False
        if not info.get('available'):
            QMessageBox.information(self,'Install ClamAV',(info.get('note') or 'Administrator approval is needed.')+'\n\nRun this command in a terminal:\n'+str(info.get('display') or ''))
            return False
        answer=QMessageBox.question(self,'Install ClamAV?',
            'Install ClamAV with your system package manager?\n\n'+str(info.get('display') or '')+'\n\nYour desktop will ask for administrator approval. Aevora runs only this fixed package command; a password is never read or stored by Aevora.',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:return False
        if self.shield.install_clamav(manual=True):
            self.install_button.setEnabled(False)
            self.scanner_label.setText('Scanner: installing ClamAV in the background with administrator approval…')
            return True
        return False

    def install_finished(self,result):
        self._last_install=result if isinstance(result,dict) else {'message':str(result)}
        try:
            self.result_label.setText(self._last_install.get('message') or 'ClamAV installation finished')
            self.install_button.setEnabled(True)
            self.refresh()
        except RuntimeError:pass
