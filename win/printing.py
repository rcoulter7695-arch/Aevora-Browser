# Copyright © 2026 Randall Coulter — GPL-3.0
"""Desktop printing with preview, PDF output and native printer support.

QtWebEngine renders the page to PDF with the selected paper size,
orientation, margins, page ranges, scale and background graphics.  The
print preview and physical printer output use that rendered PDF.  Nothing
is printed without the user pressing Print or Save as PDF in the dialog.
Temporary overlay files are deleted immediately after use, including in
private sessions.
"""
import io, json, os, re, shutil, tempfile
from pathlib import Path
from PyQt6.QtCore import (QMarginsF, QRectF, QSize, Qt, QTimer, QUrl)
from PyQt6.QtGui import (QColor, QFont, QImage, QPageLayout, QPageRanges,
    QPageSize, QPainter, QPdfWriter, QKeySequence)
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
    QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMenu,
    QMessageBox, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)
from PyQt6.QtPrintSupport import QPrinter, QPrinterInfo
from PyQt6.QtWebEngineWidgets import QWebEngineView

PAGE_SIZES = [
    ('A4', QPageSize.PageSizeId.A4),
    ('Letter', QPageSize.PageSizeId.Letter),
    ('Legal', QPageSize.PageSizeId.Legal),
    ('A3', QPageSize.PageSizeId.A3),
    ('A5', QPageSize.PageSizeId.A5),
    ('B5', QPageSize.PageSizeId.B5),
    ('Tabloid', QPageSize.PageSizeId.Tabloid),
]
PRINTABLE_SCHEMES = ('https', 'http', 'file', 'data', 'blob', 'about')


def build_layout(size_id, landscape=False, margin_mm=10):
    orientation = QPageLayout.Orientation.Landscape if landscape else QPageLayout.Orientation.Portrait
    m = max(0.0, min(40.0, float(margin_mm)))
    layout = QPageLayout(QPageSize(size_id), orientation, QMarginsF(m, m, m, m), QPageLayout.Unit.Millimeter)
    if not layout.isValid():
        raise ValueError('The margins are too large for this paper size.')
    return layout


def parse_page_ranges(text):
    """Return QPageRanges, or None for all pages. Raises ValueError."""
    raw = (text or '').strip().lower()
    if not raw or raw in ('all', 'all pages'):
        return None
    ranges = QPageRanges()
    for token in re.split(r'[\s,;]+', raw):
        if not token:
            continue
        if not re.fullmatch(r'\d+(?:-\d+)?', token):
            raise ValueError('Use page numbers and ranges like 1-3,5.')
        if '-' in token:
            a, b = (int(x) for x in token.split('-', 1))
        else:
            a = b = int(token)
        if a < 1 or b < 1 or b < a:
            raise ValueError('Page numbers must start at 1 and ranges must go up.')
        ranges.addRange(a, b)
    if ranges.isEmpty():
        raise ValueError('Enter at least one page or choose All pages.')
    return ranges


def selected_pages(ranges, total):
    if total < 1:
        return []
    if ranges is None:
        return list(range(1, total + 1))
    pages = [n for n in range(1, total + 1) if ranges.contains(n)]
    if not pages:
        raise ValueError('The page range is outside this document.')
    return pages


def print_css(scale=100, background=True, grayscale=False):
    rules = []
    if scale != 100:
        rules.append('html { zoom: %.4f !important; }' % (max(10, min(400, scale)) / 100.0))
    if background:
        rules.append('* { -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }')
    else:
        rules.append('* { -webkit-print-color-adjust: economy !important; print-color-adjust: economy !important; }')
        rules.append('*, *::before, *::after { background: transparent !important; box-shadow: none !important; }')
    if grayscale:
        rules.append('html { filter: grayscale(100%) !important; }')
    return '@media print { ' + ' '.join(rules) + ' }'


def _css_script(scale=100, background=True, grayscale=False):
    css = print_css(scale, background, grayscale)
    return ("(function(){var id='__aevora_print_style';var s=document.getElementById(id);"
            "if(!s){s=document.createElement('style');s.id=id;"
            "(document.head||document.documentElement).appendChild(s);}"
            "s.textContent=%s;})()") % json.dumps(css)


def remove_print_css(view):
    try:
        view.page().runJavaScript(
            "(function(){var s=document.getElementById('__aevora_print_style');if(s)s.remove();})()")
    except Exception:
        pass


def generate_pdf(view, layout, ranges=None, scale=100, background=True,
                 grayscale=False, callback=None, css=True):
    """Render the current page to PDF bytes. callback(bytes) is always called once."""
    done = {'called': False}

    def finish(data):
        if done['called']:
            return
        done['called'] = True
        remove_print_css(view)
        if callback is not None:
            callback(bytes(data) if data is not None else b'')

    def start():
        try:
            fallback = QTimer()
            fallback.setSingleShot(True)
            fallback.timeout.connect(lambda: finish(b'') if not done['called'] else None)
            fallback.start(12000)

            def got(data):
                fallback.stop()
                finish(data)

            try:
                if ranges is None:
                    view.page().printToPdf(got, layout)
                else:
                    view.page().printToPdf(got, layout, ranges)
            except Exception:
                fallback.stop()
                finish(b'')

        except Exception:
            finish(b'')

    if not css:
        start()
        return
    try:
        view.page().runJavaScript(_css_script(scale, background, grayscale), 1, lambda _result: start())
    except Exception:
        start()


def render_pdf_pages(pdf_bytes, scale=1.2, only=None):
    import pypdfium2
    images = []
    pdf = pypdfium2.PdfDocument(pdf_bytes)
    try:
        count = len(pdf)
        wanted = range(count) if only is None else [i for i in only if 0 <= i < count]
        for i in wanted:
            page = pdf[i]
            bitmap = page.render(scale=scale)
            try:
                if bitmap.mode == 'BGRA':
                    fmt = QImage.Format.Format_BGRA8888
                elif bitmap.mode == 'BGR':
                    fmt = QImage.Format.Format_BGR888
                else:
                    fmt = QImage.Format.Format_RGBA8888
                image = QImage(bitmap.buffer, bitmap.width, bitmap.height,
                               bitmap.stride, fmt).copy()
            finally:
                bitmap.close()
            images.append(image)
    finally:
        pdf.close()
    return images


def page_count(pdf_bytes):
    if not pdf_bytes or not pdf_bytes.startswith(b'%PDF'):
        return 0
    from pypdf import PdfReader
    try:
        return len(PdfReader(io.BytesIO(pdf_bytes)).pages)
    except Exception:
        return 0


def add_headers_footers(pdf_bytes, title, url, layout):
    """Overlay title, date, URL and page numbers in the page margins."""
    if not pdf_bytes:
        return pdf_bytes
    try:
        from pypdf import PdfReader, PdfWriter
    except Exception:
        return pdf_bytes
    from datetime import datetime
    title = re.sub(r'[\x00-\x1f]+', ' ', title or '').strip() or 'Aevora Browser'
    url = re.sub(r'[\x00-\x1f]+', ' ', url or '').strip()
    if len(title) > 90:
        title = title[:89] + '…'
    if len(url) > 110:
        url = url[:109] + '…'
    date_text = datetime.now().strftime('%Y-%m-%d')
    reader = PdfReader(io.BytesIO(pdf_bytes))
    total = len(reader.pages)
    writer = PdfWriter(clone_from=reader)
    with tempfile.TemporaryDirectory(prefix='aevora-print-') as folder:
        for index, page in enumerate(writer.pages):
            overlay_path = os.path.join(folder, 'overlay-%d.pdf' % index)
            writer_device = QPdfWriter(overlay_path)
            writer_device.setPageLayout(QPageLayout(
                layout.pageSize(), layout.orientation(),
                QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter))
            writer_device.setResolution(72)
            painter = QPainter()
            if not painter.begin(writer_device):
                raise OSError('Could not prepare header and footer overlay.')
            try:
                painter.setFont(QFont('Sans Serif', 8))
                painter.setPen(QColor(95, 108, 118))
                width = writer_device.width()
                height = writer_device.height()
                margin = 18
                painter.drawText(QRectF(margin, 10, width - 2 * margin, 16),
                                 int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                                 title)
                painter.drawText(QRectF(margin, 10, width - 2 * margin, 16),
                                 int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                                 date_text)
                painter.drawText(QRectF(margin, height - 26, width - 2 * margin, 16),
                                 int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                                 url)
                painter.drawText(QRectF(margin, height - 26, width - 2 * margin, 16),
                                 int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                                 'Page %d of %d' % (index + 1, total))
            finally:
                painter.end()
            overlay = PdfReader(overlay_path)
            page.merge_page(overlay.pages[0])
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def paint_pdf_to_printer(pdf_bytes, printer, grayscale=False, render_scale=2.4):
    """Draw each PDF page onto a configured QPrinter. Returns page count."""
    import pypdfium2
    if not pdf_bytes.startswith(b'%PDF'):
        raise ValueError('The print data is empty or invalid.')
    pdf = pypdfium2.PdfDocument(pdf_bytes)
    count = len(pdf)
    if count < 1:
        pdf.close()
        raise ValueError('There are no pages to print.')
    painter = QPainter()
    if not painter.begin(printer):
        pdf.close()
        raise OSError('Could not start the printer. Check the printer connection.')
    try:
        for index in range(count):
            if index:
                if not printer.newPage():
                    raise OSError('The printer stopped before the next page.')
            page = pdf[index]
            try:
                bitmap = page.render(scale=render_scale)
                try:
                    if bitmap.mode == 'BGRA':
                        fmt = QImage.Format.Format_BGRA8888
                    elif bitmap.mode == 'BGR':
                        fmt = QImage.Format.Format_BGR888
                    else:
                        fmt = QImage.Format.Format_RGBA8888
                    image = QImage(bitmap.buffer, bitmap.width, bitmap.height,
                                   bitmap.stride, fmt).copy()
                finally:
                    bitmap.close()
            finally:
                page.close()
            if image.isNull():
                raise OSError('The page could not be rendered for printing.')
            if grayscale and image.format() != QImage.Format.Format_Grayscale8:
                image = image.convertToFormat(QImage.Format.Format_Grayscale8)
            target = QRectF(painter.viewport())
            scale = min(target.width() / max(1, image.width()),
                        target.height() / max(1, image.height()))
            w, h = image.width() * scale, image.height() * scale
            dest = QRectF(target.x() + (target.width() - w) / 2,
                          target.y() + (target.height() - h) / 2, w, h)
            painter.drawImage(dest, image)
    finally:
        painter.end()
        pdf.close()
    return count


def duplex_supported(printer_name):
    if not printer_name:
        return False
    info = QPrinterInfo.printerInfo(printer_name)
    if info.isNull():
        return False
    modes = list(info.supportedDuplexModes())
    return QPrinter.DuplexMode.DuplexLongSide in modes or QPrinter.DuplexMode.DuplexShortSide in modes


def print_pdf_to_printer(pdf_bytes, printer_name, copies=1, grayscale=False,
                         duplex=0, layout=None):
    info = QPrinterInfo.printerInfo(printer_name)
    if info.isNull():
        raise ValueError('The selected printer is not available.')
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setPrinterName(printer_name)
    if layout is not None:
        full = QPageLayout(layout.pageSize(), layout.orientation(),
                           QMarginsF(0, 0, 0, 0), layout.units())
        printer.setPageLayout(full)
    printer.setCopyCount(max(1, int(copies)))
    printer.setColorMode(QPrinter.ColorMode.GrayScale if grayscale else QPrinter.ColorMode.Color)
    modes = list(info.supportedDuplexModes())
    target = {1: QPrinter.DuplexMode.DuplexLongSide,
              2: QPrinter.DuplexMode.DuplexShortSide}.get(int(duplex))
    if target is not None and target in modes:
        printer.setDuplex(target)
    return paint_pdf_to_printer(pdf_bytes, printer, grayscale=grayscale)


def add_print_to_menu(menu, callback):
    for action in list(menu.actions()):
        if action.text().strip().lower().startswith('print'):
            menu.removeAction(action)
    if menu.actions():
        menu.addSeparator()
    action = menu.addAction('Print…\tCtrl+P')
    action.triggered.connect(lambda checked=False: callback())
    return action


class AevoraView(QWebEngineView):
    """Web view with Print in its right-click menu."""
    def __init__(self, window, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.aevora_window = window

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        if menu is None:
            super().contextMenuEvent(event)
            return
        add_print_to_menu(menu, lambda: self.aevora_window.print_current(self))
        menu.exec(event.globalPos())
        menu.deleteLater()
        event.accept()


class PrintDialog(QDialog):
    def __init__(self, parent, view):
        super().__init__(parent)
        self.setWindowTitle('Print')
        self.resize(980, 690)
        self.view = view
        self._alive = True
        self._busy = False
        self._full_pdf = b''
        self._total_pages = 0
        self._images = []
        self._page_numbers = []
        self._index = 0
        self._token = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(220)
        self._timer.timeout.connect(self.refresh_preview)
        self._setup_ui()
        self._update_action()
        self._update_duplex()
        self.refresh_preview()
        self.finished.connect(self._cleanup)

    def _setup_ui(self):
        root = QHBoxLayout(self)
        left = QVBoxLayout()
        right = QVBoxLayout()
        root.addLayout(left, 0)
        root.addLayout(right, 1)
        form = QFormLayout()
        left.addLayout(form)
        self.printer = QComboBox()
        self.printer.addItem('Save as PDF', '')
        default_name = QPrinterInfo.defaultPrinterName()
        for name in QPrinterInfo.availablePrinterNames():
            self.printer.addItem(name, name)
        if default_name:
            i = self.printer.findData(default_name)
            if i >= 0:
                self.printer.setCurrentIndex(i)
        form.addRow('Printer', self.printer)
        self.copies = QSpinBox()
        self.copies.setRange(1, 99)
        self.copies.setValue(1)
        form.addRow('Copies', self.copies)
        self.all_pages = QCheckBox('All pages')
        self.all_pages.setChecked(True)
        form.addRow(self.all_pages)
        self.pages = QLineEdit()
        self.pages.setPlaceholderText('e.g. 1-3,5')
        self.pages.setEnabled(False)
        form.addRow('Pages', self.pages)
        self.page_info = QLabel('Loading preview…')
        form.addRow('', self.page_info)
        self.orientation = QComboBox()
        self.orientation.addItem('Portrait', False)
        self.orientation.addItem('Landscape', True)
        form.addRow('Orientation', self.orientation)
        self.paper = QComboBox()
        for name, size_id in PAGE_SIZES:
            self.paper.addItem(name, size_id)
        default_info = QPrinterInfo.printerInfo(default_name) if default_name else QPrinterInfo()
        default_size = ''
        try:
            if not default_info.isNull():
                default_size = default_info.defaultPageSize().name()
        except Exception:
            default_size = ''
        found = False
        for i in range(self.paper.count()):
            if default_size and self.paper.itemText(i).lower() in default_size.lower().split():
                self.paper.setCurrentIndex(i)
                found = True
                break
        if not found and default_size and 'letter' in default_size.lower():
            self.paper.setCurrentIndex(1)
        form.addRow('Paper size', self.paper)
        self.margins = QSpinBox()
        self.margins.setRange(0, 40)
        self.margins.setValue(10)
        self.margins.setSuffix(' mm')
        form.addRow('Margins', self.margins)
        self.scale = QSpinBox()
        self.scale.setRange(30, 200)
        self.scale.setValue(100)
        self.scale.setSuffix(' %')
        form.addRow('Scale', self.scale)
        self.color = QComboBox()
        self.color.addItem('Color', False)
        self.color.addItem('Grayscale', True)
        form.addRow('Color', self.color)
        self.duplex = QComboBox()
        self.duplex.addItem('One-sided', 0)
        self.duplex.addItem('Double-sided (long edge)', 1)
        self.duplex.addItem('Double-sided (short edge)', 2)
        form.addRow('Sides', self.duplex)
        self.background = QCheckBox('Print background graphics')
        self.background.setChecked(True)
        form.addRow(self.background)
        self.headers = QCheckBox('Headers and footers')
        self.headers.setChecked(True)
        form.addRow(self.headers)
        self.error = QLabel('')
        self.error.setWordWrap(True)
        left.addWidget(self.error)
        left.addStretch(1)
        nav = QHBoxLayout()
        self.prev = QPushButton('◀')
        self.next = QPushButton('▶')
        self.prev.setToolTip('Previous preview page')
        self.next.setToolTip('Next preview page')
        self.page_label = QLabel('Page 0 of 0')
        nav.addWidget(self.prev)
        nav.addWidget(self.page_label)
        nav.addWidget(self.next)
        nav.addStretch(1)
        right.addLayout(nav)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview = QLabel('Preparing preview…')
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet('QLabel{color:#dce9f1;background:#0b151e;}')
        self.scroll.setWidget(self.preview)
        right.addWidget(self.scroll, 1)
        actions = QHBoxLayout()
        self.status = QLabel('Preview updates when options change.')
        self.status.setWordWrap(True)
        actions.addWidget(self.status, 1)
        self.cancel = QPushButton('Cancel')
        self.action_button = QPushButton('Print')
        actions.addWidget(self.cancel)
        actions.addWidget(self.action_button)
        right.addLayout(actions)
        self.all_pages.toggled.connect(self._pages_toggled)
        for w in (self.printer, self.orientation, self.paper, self.color):
            w.currentIndexChanged.connect(self._changed)
        for w in (self.copies, self.margins, self.scale):
            w.valueChanged.connect(self._changed)
        for w in (self.background, self.headers):
            w.toggled.connect(self._changed)
        self.duplex.currentIndexChanged.connect(self._changed)
        self.pages.textChanged.connect(self._changed)
        self.prev.clicked.connect(lambda: self._step(-1))
        self.next.clicked.connect(lambda: self._step(1))
        self.cancel.clicked.connect(self.reject)
        self.action_button.clicked.connect(self.run_action)
        try:
            self.preview.mouseDoubleClickEvent = lambda event: self._fit_preview()
        except Exception:
            pass

    def _pages_toggled(self, checked):
        self.pages.setEnabled(not checked)
        self._changed()

    def _changed(self, *args):
        self._update_action()
        self._update_duplex()
        self._timer.start()

    def _update_action(self):
        name = self.printer.currentData()
        self.action_button.setText('Save as PDF' if not name else 'Print')
        self.copies.setEnabled(bool(name) or True)
        if not self._busy:
            self.action_button.setEnabled(True)

    def _update_duplex(self):
        name = self.printer.currentData()
        supported = duplex_supported(name) if name else False
        if not name:
            self.duplex.setCurrentIndex(0)
            self.duplex.setEnabled(False)
            self.duplex.setToolTip('Double-sided printing depends on a physical printer.')
        else:
            self.duplex.setEnabled(supported)
            if not supported:
                self.duplex.setCurrentIndex(0)
            self.duplex.setToolTip('' if supported else 'This printer does not report double-sided printing.')

    def options(self):
        size_id = self.paper.currentData()
        layout = build_layout(size_id, bool(self.orientation.currentData()), self.margins.value())
        ranges = None if self.all_pages.isChecked() else parse_page_ranges(self.pages.text())
        return {
            'layout': layout,
            'ranges': ranges,
            'scale': self.scale.value(),
            'background': self.background.isChecked(),
            'grayscale': bool(self.color.currentData()),
            'headers': self.headers.isChecked(),
            'printer': self.printer.currentData() or '',
            'copies': self.copies.value(),
            'duplex': self.duplex.currentData() or 0,
        }

    def refresh_preview(self):
        if not self._alive:
            return
        self._token += 1
        token = self._token
        try:
            opts = self.options()
        except ValueError as exc:
            self.error.setText(str(exc))
            self._images = []
            self._page_numbers = []
            self.preview.setText('Preview unavailable')
            self.page_label.setText('Page 0 of 0')
            return
        self.error.setText('')
        self.page_info.setText('Rendering preview…')
        generate_pdf(self.view, opts['layout'], None, opts['scale'],
                     opts['background'], opts['grayscale'],
                     callback=lambda data: self._preview_ready(token, data, opts))

    def _preview_ready(self, token, data, opts):
        if not self._alive or token != self._token:
            return
        if not data.startswith(b'%PDF'):
            self.error.setText('Print preview could not be created for this page.')
            self.page_info.setText('Preview unavailable')
            return
        self._full_pdf = data
        self._total_pages = page_count(data)
        try:
            numbers = selected_pages(opts['ranges'], self._total_pages)
        except ValueError as exc:
            self.error.setText(str(exc))
            self._images = []
            self._page_numbers = []
            self.preview.setText('Preview unavailable')
            self.page_label.setText('Page 0 of 0')
            self.page_info.setText('Total pages: %d' % self._total_pages)
            return
        self._page_numbers = numbers
        self._index = 0
        try:
            self._images = render_pdf_pages(data, scale=1.15, only=[n - 1 for n in numbers])
        except Exception:
            self._images = []
        self.page_info.setText('Total pages: %d • previewing %d' % (self._total_pages, len(numbers)))
        if not self._images:
            self.preview.setText('Preview could not be rendered.')
        else:
            self._show_page()

    def _show_page(self):
        if not self._images:
            self.page_label.setText('Page 0 of 0')
            return
        self._index = max(0, min(self._index, len(self._images) - 1))
        image = self._images[self._index]
        width = max(260, self.scroll.viewport().width() - 30)
        pixmap = self._pixmap(image, width)
        self.preview.setPixmap(pixmap)
        self.page_label.setText('Page %d of %d' % (self._page_numbers[self._index], self._page_numbers[-1]) +
                                (' • %d selected' % len(self._page_numbers)))

    @staticmethod
    def _pixmap(image, width):
        from PyQt6.QtGui import QPixmap
        return QPixmap.fromImage(image).scaledToWidth(
            width, Qt.TransformationMode.SmoothTransformation)

    def _fit_preview(self):
        self._show_page()

    def _step(self, delta):
        if not self._images:
            return
        self._index = max(0, min(len(self._images) - 1, self._index + delta))
        self._show_page()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._images:
            QTimer.singleShot(50, self._show_page)

    def run_action(self):
        if self._busy or not self._alive:
            return
        try:
            opts = self.options()
            if self._total_pages:
                selected_pages(opts['ranges'], self._total_pages)
        except ValueError as exc:
            QMessageBox.warning(self, 'Print', str(exc))
            return
        if not opts['printer'] and not self._images and self._total_pages == 0 and not self._full_pdf:
            pass
        self._busy = True
        self.action_button.setEnabled(False)
        self.cancel.setEnabled(True)
        self.status.setText('Preparing print data…')
        generate_pdf(self.view, opts['layout'], opts['ranges'], opts['scale'],
                     opts['background'], opts['grayscale'],
                     callback=lambda data: self._final_ready(data, opts))

    def _final_ready(self, data, opts):
        if not self._alive:
            return
        if not data.startswith(b'%PDF'):
            self._busy = False
            self.status.setText('Could not prepare the print data.')
            self.action_button.setEnabled(True)
            return
        try:
            if opts['headers']:
                data = add_headers_footers(data, self.view.title(),
                                           self.view.url().toString(), opts['layout'])
            if page_count(data) < 1:
                raise ValueError('The generated PDF has no pages.')
            if not opts['printer']:
                self._save_pdf(data)
            else:
                print_pdf_to_printer(data, opts['printer'], opts['copies'],
                                     opts['grayscale'], opts['duplex'], opts['layout'])
                if self.parent() is not None and hasattr(self.parent(), 'statusBar'):
                    self.parent().statusBar().showMessage('Sent to printer: ' + opts['printer'], 6000)
                self.accept()
        except Exception as exc:
            self._busy = False
            self.action_button.setEnabled(True)
            self.status.setText('Printing failed.')
            QMessageBox.warning(self, 'Print', str(exc)[:300])

    def _save_pdf(self, data):
        title = re.sub(r'[^\w .-]+', '_', (self.view.title() or 'Aevora page')).strip() or 'Aevora page'
        title = title[:60]
        default = str(Path.home() / 'Downloads' / (title + '.pdf'))
        path, _ = QFileDialog.getSaveFileName(self, 'Save as PDF', default, 'PDF files (*.pdf)')
        if not path:
            self._busy = False
            self.status.setText('Cancelled. Nothing was saved.')
            self.action_button.setEnabled(True)
            return
        if not path.lower().endswith('.pdf'):
            path += '.pdf'
        try:
            with open(path, 'wb') as out:
                out.write(data)
        except OSError as exc:
            raise OSError('Could not save the PDF: ' + str(exc))
        self.status.setText('Saved PDF: ' + path)
        self.accept()

    def reject(self):
        if self._busy:
            self._busy = False
            self.status.setText('Cancelled.')
        self._alive = False
        self._timer.stop()
        remove_print_css(self.view)
        super().reject()

    def _cleanup(self, *args):
        self._alive = False
        self._timer.stop()
        self._images = []
        remove_print_css(self.view)


def print_page(window, view=None):
    view = view or window.view()
    if view is None:
        return
    dialog = getattr(window, '_print_dialog', None)
    if dialog is not None:
        try:
            if dialog.isVisible():
                dialog.raise_()
                dialog.activateWindow()
                return
        except RuntimeError:
            window._print_dialog = None
    url = view.url()
    if url.isValid() and url.scheme() and url.scheme() not in PRINTABLE_SCHEMES:
        QMessageBox.information(window, 'Print', 'This page cannot be printed.')
        return
    d = PrintDialog(window, view)
    window._print_dialog = d
    try:
        d.exec()
    finally:
        window._print_dialog = None
        d.deleteLater()
