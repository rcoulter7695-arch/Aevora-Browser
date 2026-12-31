# Copyright 2026 Randall Coulter, GPL-3.0
from pathlib import Path
from tempfile import mkdtemp
from PyQt6.QtCore import QTimer,QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QPushButton,QTreeWidget,
    QTreeWidgetItem,QInputDialog,QFileDialog,QMessageBox,QLabel,QWidget,QSpinBox,
    QScrollArea,QGroupBox,QGridLayout,QFrame,QSizePolicy)

from PyQt6.QtCore import QStorageInfo,QSettings,QStandardPaths,Qt,QPointF
from PyQt6.QtWidgets import QComboBox,QLineEdit,QCheckBox,QDialogButtonBox,QMenu
from vpn import VpnController, VpnPanel, FlowLayout, VpnError, WorkerSession, RemoteError
from tempfile import TemporaryDirectory
from collections import deque
import os, re, shutil, sys

def format_speed(bytes_per_second):
    """Format a byte rate with one shared unit rule for tables and graphs."""
    try:
        rate=max(0.0,float(bytes_per_second or 0))
    except (TypeError,ValueError):
        rate=0.0
    if rate>=1_000_000:
        return '%.2f MB/s' % (rate/1_000_000)
    return '%.1f KB/s' % (rate/1_000)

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
        """)
        self.session=None
        self.session_kind=None
        self.app_adapter_ip=''
        self.jobs={}
        self.resume_sources={}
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
        self.tree.setHeaderLabels(['Download','Status','Progress','Speed','Time left','Upload','Seeds / peers','Ratio','Health'])
        self.tree.setColumnWidth(0,200)
        self.tree.setColumnWidth(1,120)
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

    def _update_vpn_summary(self,text,color='#dce9f1'):
        self.vpn_summary.setText(text)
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
        row=QTreeWidgetItem(self.tree,[name,'Starting','—','—','—','—','—','—','—'])
        row.setToolTip(0,str(folder))
        self.tree.setCurrentItem(row)
        key=id(row)
        self.jobs[key]=(kind,h,row,folder)
        if source is not None:self.resume_sources[key]=source
        self.timer.start()
    def download(self,r):
        name=Path(r.suggestedFileName()).name or 'download'
        dest=QFileDialog.getSaveFileName(self.parent(),'Save download',str(Path(r.downloadDirectory())/name))[0]
        if not dest:r.cancel();return
        path=Path(dest)
        torrent=name.lower().endswith('.torrent') or r.mimeType().split(';')[0].strip().lower()=='application/x-bittorrent'
        r.setDownloadDirectory(str(path.parent))
        r.setDownloadFileName(path.name)
        r.accept()
        self.track('metadata' if torrent else 'web',r,path.name,path.parent)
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
            if self.session is not None:self.session.remove_torrent(h)
            keyname='partialFolders/'+Path(folder).name[:23]
            if status in ('Complete','Canceled') and self.settings.value(keyname,'')==str(folder):
                self.settings.remove(keyname)
            if status=='Complete':self.resume_sources.pop(key,None)
        row.setText(4,'—')
        self.jobs[key]=('done',None,row,folder)
        row.setText(1,status)
        row.setText(3,'—')
        for column in (5,6,7,8):row.setText(column,'—')
        if status=='Complete':row.setText(2,'100%')
        if not any(j[0]=='peer' for j in self.jobs.values()):
            protected=self._protected_session()
            self.session=None
            self.session_kind=None
            self.app_adapter_ip=''
            self._vpn_paused_ids.clear()
            if protected and self.vpn_controller.auto_disconnect():
                self.vpn_controller.disconnect()
        if kind=='web':self.indicator(status)
        if all(j[0]=='done' for j in self.jobs.values()):self.timer.stop()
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
        if a=='Open folder':QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)));return
        if a=='Files…':self.select_files();return
        if a=='Delete':return self.delete_current(key)
        if a in ('Stop','Cancel'):
            if kind=='peer':return self._stop_torrent(key)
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
    def _check_vpn(self):
        self.vpn_controller.poll_status()
        state=self.vpn_controller.state
        protected=self._protected_session() or (self.session is not None and getattr(self.session,'remote',False))
        if protected:
            kind=self._session_kind()
            if self._last_vpn_state=='PROTECTED' and state!='PROTECTED':
                if state=='ERROR':
                    for key,(k,h,row,folder) in list(self.jobs.items()):
                        if k=='peer':
                            self.finish(key,'Error')
                            row.setToolTip(1,'VPN protection failed. Torrent stopped; partial files remain.')
                    self.option_note.setText('VPN protection failed. Torrents stopped; partial files remain.')
                    self.session=None; self.session_kind=None; self.app_adapter_ip=''
                else:
                    for key,(k,h,row,folder) in list(self.jobs.items()):
                        if k!='peer':continue
                        try:
                            if not h.status().paused:
                                h.pause()
                                self._vpn_paused_ids.add(id(h))
                        except Exception:pass
                    if kind=='privado-app':
                        self.option_note.setText('PrivadoVPN protection is not ready. Torrents paused; they resume only after protection is restored.')
                    elif kind=='riseup-app':
                        self.option_note.setText('RiseupVPN protection is not ready. Torrents paused; they resume only after protection is restored.')
                    else:
                        self.option_note.setText('VPN protection is not ready. Torrents paused; they resume only after protection is restored.')
            elif state=='PROTECTED' and self._last_vpn_state!='PROTECTED' and self._last_vpn_state in ('RECONNECTING','AUTH_FAILED','CONNECTING'):
                for key,(k,h,row,folder) in list(self.jobs.items()):
                    if k=='peer' and id(h) in self._vpn_paused_ids:
                        try:h.resume()
                        except Exception:pass
                self._vpn_paused_ids.clear()
                self.option_note.setText('VPN protection restored. Torrents resumed.')
        self._last_vpn_state=state
    def refresh(self):
        self._check_vpn()
        for key,(kind,h,row,folder) in list(self.jobs.items()):
            if kind=='done':continue
            try:
                if kind=='peer':
                    s=h.status()
                    if s.errc.value():self.finish(key,'Error');row.setToolTip(1,s.errc.message());continue
                    if s.is_seeding or s.is_finished:self.finish(key,'Complete');continue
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
                elif h.state()==h.DownloadState.DownloadInterrupted and h.isPaused():
                    row.setText(1,'Interrupted')
                    row.setToolTip(1,h.interruptReasonString())
                elif h.isFinished():
                    ok=h.state()==h.DownloadState.DownloadCompleted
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
