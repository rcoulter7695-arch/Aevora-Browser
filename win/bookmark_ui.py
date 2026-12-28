# Copyright © 2026 Randall Coulter — GPL-3.0
import json, zlib, hashlib

def shortcut_id(url):
    return hashlib.sha256(url.encode()).hexdigest()
from PyQt6.QtCore import Qt,QSize,QRect,QUrl
from PyQt6.QtGui import QIcon,QPixmap,QPainter,QColor,QFont,QFontMetrics,QShortcut,QKeySequence
from PyQt6.QtWidgets import (QMenu,QToolBar,QDialog,QVBoxLayout,QHBoxLayout,QLabel,
    QLineEdit,QPushButton,QListWidget,QListWidgetItem,QMessageBox,QInputDialog,
    QStyledItemDelegate,QStyle,QApplication)

def host(url):
    return QUrl(url).host().removeprefix('www.')

def safe(url):
    u=QUrl(url,QUrl.ParsingMode.StrictMode)
    return u.isValid() and u.scheme()=='https' and bool(u.host()) and not u.userInfo()

def title(s):
    return ' '.join(s.split())

def tile(domain):
    colors=['#146960','#3555a0','#7c467c','#9b512c','#4a478f','#24637b']
    p=QPixmap(64,64)
    p.fill(Qt.GlobalColor.transparent)
    a=QPainter(p)
    a.setRenderHint(QPainter.RenderHint.Antialiasing)
    a.setPen(Qt.PenStyle.NoPen)
    a.setBrush(QColor(colors[zlib.crc32(domain.encode())%len(colors)]))
    a.drawRoundedRect(0,0,64,64,17,17)
    f=QFont('sans-serif');f.setPixelSize(36);f.setBold(True)
    a.setFont(f);a.setPen(QColor('#ffffff'))
    a.drawText(p.rect(),Qt.AlignmentFlag.AlignCenter,domain[:1].upper())
    a.end()
    return QIcon(p)

class Row(QStyledItemDelegate):
    def sizeHint(self,opt,index):return QSize(100,50)
    def paint(self,p,opt,index):
        p.save()
        r=opt.rect
        selected=opt.state & QStyle.StateFlag.State_Selected
        hover=opt.state & QStyle.StateFlag.State_MouseOver
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#214944' if selected else '#213543' if hover else '#14232f'))
        p.drawRoundedRect(r.adjusted(1,1,-1,-1),7,7)
        if selected:p.fillRect(r.left()+3,r.top()+12,3,26,QColor('#60dec1'))
        domain=host(index.data(Qt.ItemDataRole.UserRole))
        tile(domain).paint(p,QRect(r.left()+16,r.top()+11,28,28))
        f=QFont(opt.font);f.setPixelSize(14);f.setWeight(QFont.Weight.Medium)
        p.setFont(f)
        width=max(0,r.width()-76)
        side=min(222,width//3)
        p.setPen(QColor('#f1f6fa'))
        p.drawText(r.adjusted(56,0,-side-30,0),Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,
                   QFontMetrics(f).elidedText(index.data(),Qt.TextElideMode.ElideRight,max(0,width-side-12)))
        f.setPixelSize(12);p.setFont(f);p.setPen(QColor('#a9c3d0'))
        p.drawText(r.adjusted(r.width()-side-16,0,-16,0),Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignRight,
                   QFontMetrics(f).elidedText(domain,Qt.TextElideMode.ElideMiddle,side))
        p.restore()

class BookmarkUI:
    def init_bookmarks(self,button):
        self.bmenu=QMenu(self)
        self.bmenu.setToolTipsVisible(True)
        self.bmenu.setStyleSheet("""
          QMenu{background:#182834;color:#eef5f9;border:1px solid #39505d;padding:6px;font:14px sans-serif}
          QMenu::item{padding:9px 22px 9px 32px;border-radius:5px}
          QMenu::item:selected{background:#28544e;color:#adffeb}
          QMenu::item:disabled{color:#98b1be}
          QMenu::separator{height:1px;background:#344854;margin:5px 8px}
        """)
        button.setMenu(self.bmenu)
        button.setStyleSheet('QPushButton{padding-right:22px} QPushButton::menu-indicator{subcontrol-position:right center;right:6px}')
        self.bmenu.aboutToShow.connect(self.fill_menu)
        self.addToolBarBreak()
        self.shelf=QToolBar('Bookmarks bar',self)
        self.shelf.setMovable(False)
        self.shelf.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.shelf.customContextMenuRequested.connect(lambda _:self.edit_quick())
        self.shelf.setStyleSheet('QToolBar{padding:1px 4px;spacing:3px;background:#101d26} QToolButton{color:#ddeaf2;padding:2px 5px;font-size:12px;border-radius:5px} QToolButton:hover{background:#264356}')
        self.shelf.setIconSize(QSize(16,16))
        self.shelf.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(self.shelf)
        for key,func in [('Ctrl+Shift+B',self.toggle_shelf),('Ctrl+Shift+D',self.star_all)]:
            QShortcut(QKeySequence(key),self).activated.connect(func)
        self.refresh_shelf()
    def toggle_shelf(self):
        self.prefs.setValue('bookmarkBar',not self.prefs.value('bookmarkBar',False,type=bool))
        self.prefs.sync()
        self.refresh_shelf()
    def quick_items(self):
        marks=self.saved()
        if not self.prefs.contains('quickAccessV1'):
            return {u:marks[u] for u in reversed(marks) if safe(u)}
        try:
            pins=json.loads(self.prefs.value('quickAccessV1'))
            if not isinstance(pins,dict):return {}
        except (ValueError,TypeError):return {}
        by_id={shortcut_id(u):u for u in marks}
        result={}
        for key,alias in pins.items():
            url=by_id.get(key)
            if url and safe(url):
                result[url]=alias if isinstance(alias,str) and alias else marks[url]
        return result
    def save_quick(self,items):
        marks=self.saved()
        pins={shortcut_id(u):name if name!=marks[u] else '' for u,name in items.items() if u in marks and safe(u)}
        self.prefs.setValue('quickAccessV1',json.dumps(pins))
        self.prefs.sync()
        self.refresh_shelf()
    def quick_current(self):
        url=bytes(self.view().url().toEncoded()).decode()
        if not safe(url):
            self.statusBar().showMessage('Open an HTTPS page first.',3000)
            return
        items=self.quick_items()
        if not self.prefs.contains('quickAccessV1'):items=dict(list(items.items())[:20])
        if url not in self.saved():self.star()
        name=self.saved().get(url)
        if not name:return
        items={url:items.get(url,name),**items}
        self.save_quick(items)
        self.statusBar().showMessage('Added to the top of Quick access',2500)
    def edit_quick(self):
        from PyQt6.QtWidgets import QAbstractItemView
        d=QDialog(self)
        d.setWindowTitle('Edit Quick access')
        area=self.screen().availableGeometry()
        d.resize(min(760,int(area.width()*.92)),min(530,int(area.height()*.83)))
        layout=QVBoxLayout(d)
        note=QLabel('Choose bookmarks on the left. Drag shortcuts on the right to reorder them. Removing a shortcut keeps its bookmark.')
        note.setWordWrap(True)
        layout.addWidget(note)
        columns=QHBoxLayout()
        layout.addLayout(columns,1)
        left=QVBoxLayout();right=QVBoxLayout()
        columns.addLayout(left,1);columns.addLayout(right,1)
        search=QLineEdit();search.setPlaceholderText('Search saved bookmarks')
        left.addWidget(search)
        library=QListWidget();library.setObjectName('library')
        left.addWidget(library)
        count=QLabel()
        right.addWidget(count)
        pins=QListWidget();pins.setObjectName('shortcuts')
        pins.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        right.addWidget(pins)
        role=Qt.ItemDataRole.UserRole
        marks=self.saved()
        def item(url,label):
            row=QListWidgetItem(title(label))
            row.setData(role,url)
            row.setToolTip(url)
            row.setSizeHint(QSize(0,30))
            return row
        def chosen():
            return {pins.item(i).data(role):pins.item(i).text() for i in range(pins.count())}
        def populate():
            selected=chosen()
            count.setText('Quick access  ·  '+str(len(selected)))
            library.clear()
            term=search.text().casefold().strip()
            for u,label in marks.items():
                if u not in selected and safe(u) and term in (label+' '+u).casefold():
                    library.addItem(item(u,label))
            library.setCurrentRow(0)
        def add():
            row=library.currentItem()
            if row is None:return
            pins.insertItem(0,item(row.data(role),row.text()))
            pins.setCurrentRow(0)
            pins.scrollToTop()
            populate()
        def remove():
            i=pins.currentRow()
            if i>=0:pins.takeItem(i);populate()
        def move(delta):
            i=pins.currentRow()
            if i>=0 and 0<=i+delta<pins.count():
                row=pins.takeItem(i)
                pins.insertItem(i+delta,row)
                pins.setCurrentRow(i+delta)
        def rename():
            row=pins.currentItem()
            if row is None:return
            name,ok=QInputDialog.getText(d,'Rename shortcut','Quick access name',text=row.text())
            if ok and title(name):row.setText(title(name))
        def save():
            self.save_quick(chosen())
            d.accept()
        def reset():
            if QMessageBox.question(d,'Restore recent bookmarks','Replace your shortcuts with recent bookmarks?')==QMessageBox.StandardButton.Yes:
                self.prefs.remove('quickAccessV1')
                self.prefs.sync()
                self.refresh_shelf()
                d.accept()
        def button(box,label,fn):
            b=QPushButton(label);b.setAutoDefault(False)
            b.clicked.connect(lambda _:fn())
            box.addWidget(b)
        button(left,'Add to Quick access',add)
        actions=QHBoxLayout();right.addLayout(actions)
        for label,fn in [('Up',lambda:move(-1)),('Down',lambda:move(1)),('Rename',rename),('Remove',remove)]:button(actions,label,fn)
        footer=QHBoxLayout();layout.addLayout(footer)
        button(footer,'Restore recent bookmarks',reset)
        footer.addStretch()
        button(footer,'Cancel',d.reject)
        button(footer,'Save',save)
        for u,label in self.quick_items().items():
            if pins.count()>=20 and not self.prefs.contains('quickAccessV1'):break
            pins.addItem(item(u,label))
        pins.setCurrentRow(0)
        populate()
        search.textChanged.connect(populate)
        search.returnPressed.connect(add)
        library.itemDoubleClicked.connect(lambda *_:add())
        pins.itemDoubleClicked.connect(lambda *_:rename())
        search.setFocus()
        d.exec()
    def quick_links(self,parent,n,width):
        urls=list(self.quick_items().items())
        custom=self.prefs.contains('quickAccessV1')
        if not custom:urls=urls[:n]
        target=parent
        for i,(url,name) in enumerate(urls):
            if i==n and parent is self.bmenu:
                target=parent.addMenu('More shortcuts')
                target.setToolTipsVisible(True)
            text=target.fontMetrics().elidedText(title(name),Qt.TextElideMode.ElideRight,width)
            act=target.addAction(getattr(self,"icons",{}).get(QUrl(url).host()) or tile(host(url)),text.replace('&','&&'))
            act.setToolTip(url)
            act.triggered.connect(lambda checked=False,u=url:self.view().setUrl(QUrl(u)))
        return len(urls)
    def refresh_shelf(self):
        on=self.prefs.value('bookmarkBar',False,type=bool)
        self.shelf.setVisible(on)
        for act in self.shelf.actions():
            self.shelf.removeAction(act)
            act.deleteLater()
        if on:
            self.shelf.addAction('All bookmarks',self.bookmarks)
            self.shelf.addSeparator()
            self.quick_links(self.shelf,20,145)
    def fill_menu(self):
        m=self.bmenu
        m.clear()
        m.addAction('Print…\tCtrl+P',self.print_current)
        m.addSeparator()
        m.addAction('Bookmark this tab…\tCtrl+D',self.star)
        m.addAction('Bookmark all tabs…\tCtrl+Shift+D',self.star_all)
        m.addSeparator()
        toggle=m.addAction('Show bookmarks bar\tCtrl+Shift+B')
        toggle.setCheckable(True)
        toggle.setChecked(self.prefs.value('bookmarkBar',False,type=bool))
        toggle.triggered.connect(lambda checked:self.toggle_shelf())
        m.addAction('Bookmark manager\tCtrl+Shift+O',self.bookmarks)
        m.addAction('Import bookmarks…',self.import_dialog)
        m.addSeparator()
        m.addAction('Add this tab to Quick access',self.quick_current)
        m.addAction('Edit Quick access…',self.edit_quick)
        m.addSeparator()
        m.addAction('Quick access').setEnabled(False)
        if not self.quick_links(m,7,265):m.addAction('Add a shortcut to get started').setEnabled(False)
    def star_all(self):
        marks=self.saved()
        pending={}
        for i in range(self.tabs.count()):
            page=self.tabs.widget(i)
            url=bytes(page.url().toEncoded()).decode()
            if safe(url) and url not in marks:pending[url]=page.title() or host(url)
        if not pending:
            self.statusBar().showMessage('No new web pages to bookmark.',4000)
            return
        if QMessageBox.question(self,'Bookmark all tabs',f'Save {len(pending)} new bookmarks on this device?')==QMessageBox.StandardButton.Yes:
            marks.update(pending)
            self.store_marks(marks)
    def store_marks(self,marks):
        self.prefs.setValue('marks',json.dumps(marks))
        self.prefs.sync()
        self.refresh_shelf()
    def bookmarks(self):
        d=QDialog(self)
        d.setWindowTitle('Bookmark manager')
        d.resize(min(770,self.screen().availableGeometry().width()-50),min(585,self.screen().availableGeometry().height()-80))
        d.setStyleSheet("""
          QListWidget{background:#14232f;border:1px solid #273d4b;border-radius:10px;padding:5px;outline:0}
          QScrollBar:vertical{background:transparent;width:9px}
          QScrollBar::handle:vertical{background:#456070;border-radius:4px;min-height:25px}
          QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0}
          QPushButton:disabled{color:#83949e}
          QPushButton#Open:enabled{background:#69e4c6;color:#0b2525;font-weight:bold;padding:9px 19px}
          QPushButton#Open:hover{background:#9af7df}
          QPushButton#Delete:enabled{color:#ffaca9}
        """)
        layout=QVBoxLayout(d);layout.setContentsMargins(20,18,20,18);layout.setSpacing(12)
        header=QHBoxLayout();layout.addLayout(header)
        name=QLabel('Bookmarks');name.setStyleSheet('font:bold 22px sans-serif;color:#f2f8fc')
        count=QLabel()
        header.addWidget(name);header.addWidget(count);header.addStretch()
        imp=QPushButton('Import…');header.addWidget(imp)
        search=QLineEdit()
        search.setPlaceholderText('Search by name or web address')
        search.setClearButtonEnabled(True)
        layout.addWidget(search)
        from PyQt6.QtWidgets import QComboBox,QAbstractItemView
        folders=json.loads(self.prefs.value('bookmarkFolders','{}'))
        line=QHBoxLayout();layout.addLayout(line)
        group=QComboBox();group.addItems(['All bookmarks','Unfiled']+sorted(set(folders.values())))
        line.addWidget(group,1)
        move=QPushButton('Move to folder…');line.addWidget(move)
        items=QListWidget()
        items.setUniformItemSizes(True)
        items.setItemDelegate(Row(items))
        items.setMouseTracking(True)
        items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(items,1)
        address=QLineEdit()
        address.setReadOnly(True)
        address.setStyleSheet('color:#afc7d6;background:transparent;font:13px sans-serif;padding:2px')
        layout.addWidget(address)
        controls=QHBoxLayout();layout.addLayout(controls)
        buttons={}
        def selected():
            row=items.currentItem()
            return row.data(Qt.ItemDataRole.UserRole) if row else None
        def selection():
            url=selected()
            address.setText(url or '')
            address.setCursorPosition(0)
            address.setToolTip(url or '')
            for b in buttons.values():b.setEnabled(bool(url))
        def populate(prefer=None):
            marks=self.saved()
            needle=search.text().strip().casefold()
            items.setUpdatesEnabled(False);items.clear()
            pick=0
            items.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove if not needle and group.currentIndex()==0 else QAbstractItemView.DragDropMode.NoDragDrop)
            for url,text in marks.items():
                if group.currentIndex()==1 and url in folders:continue
                if group.currentIndex()>1 and folders.get(url)!=group.currentText():continue
                if all(word in (text+' '+url+' '+folders.get(url,'')).casefold() for word in needle.split()) and safe(url):
                    row=QListWidgetItem(title(text))
                    row.setData(Qt.ItemDataRole.UserRole,url)
                    row.setToolTip(url)
                    if url==prefer:pick=items.count()
                    items.addItem(row)
            count.setText(str(items.count()) if not needle else f'{items.count()} of {len(marks)}')
            items.setCurrentRow(pick)
            items.setUpdatesEnabled(True)
            address.setPlaceholderText('No matches. Try another search.' if marks else 'Use Ctrl+D to save a page or import your bookmarks.')
            selection()
        def file_item():
            url=selected()
            if not url:return
            name,ok=QInputDialog.getItem(d,'Move bookmark','Select or type a folder',['Unfiled']+sorted(set(folders.values())),0,True)
            if not ok or not name.strip():return
            name=name.strip()[:80]
            if name=='All bookmarks':return
            if name=='Unfiled':folders.pop(url,None)
            else:folders[url]=name
            self.prefs.setValue('bookmarkFolders',json.dumps(folders))
            if group.findText(name)<0:group.addItem(name)
            populate(url)
        def reorder(*_):
            marks=self.saved()
            keys=[items.item(i).data(Qt.ItemDataRole.UserRole) for i in range(items.count())]
            if len(keys)==len(marks) and set(keys)==set(marks):self.store_marks({url:marks[url] for url in keys})
        items.model().rowsMoved.connect(reorder)
        group.currentIndexChanged.connect(lambda _:populate())
        move.clicked.connect(file_item)
        def action(mode):
            url=selected()
            if not url:return
            if mode in ('Open','New tab'):
                d.accept()
                (self.new(False) if mode=='New tab' else self.view()).setUrl(QUrl(url))
                return
            if mode=='Copy link':
                QApplication.clipboard().setText(url)
                return
            if mode=='Rename':
                value,ok=QInputDialog.getText(d,'Rename bookmark','Name',text=self.saved().get(url,''))
                if not ok or not value.strip():return
            elif QMessageBox.question(d,'Delete bookmark','Remove this bookmark from your collection?')!=QMessageBox.StandardButton.Yes:return
            marks=self.saved()
            if mode=='Rename' and url in marks:marks[url]=value.strip()
            elif mode=='Delete':
                marks.pop(url,None);folders.pop(url,None)
                self.prefs.setValue('bookmarkFolders',json.dumps(folders))
            self.store_marks(marks)
            populate(url)
        for mode in ['Rename','Copy link','Delete','New tab','Open']:
            if mode=='New tab':controls.addStretch()
            b=QPushButton(mode);b.setObjectName(mode);b.setAutoDefault(False)
            b.clicked.connect(lambda checked,m=mode:action(m))
            buttons[mode]=b;controls.addWidget(b)
        def refresh_import():
            self.import_dialog()
            search.clear()
            populate()
        imp.setAutoDefault(False)
        imp.clicked.connect(refresh_import)
        items.currentItemChanged.connect(lambda *_:selection())
        items.itemActivated.connect(lambda row:action('Open'))
        search.textChanged.connect(lambda _:populate())
        search.returnPressed.connect(lambda:action('Open'))
        QShortcut(QKeySequence('Ctrl+F'),d).activated.connect(search.setFocus)
        populate()
        search.setFocus()
        d.exec()
