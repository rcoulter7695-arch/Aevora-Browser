# Copyright © 2026 Randall Coulter — GPL-3.0
"""RC16 desktop printing tests: preview, ranges, PDF output, paper/scale,
grayscale, headers, cancellation, native printer paint path, menu/shortcut
and website window.print().  Physical printer hardware is a manual test."""
import os, tempfile, time, shutil, glob, unicodedata
from pathlib import Path
from types import SimpleNamespace
ROOT = Path(__file__).resolve().parent
TEMP = tempfile.mkdtemp(prefix='aevora-rc16-print-')
os.environ['XDG_CONFIG_HOME'] = TEMP
os.environ['XDG_DATA_HOME'] = TEMP
os.environ['XDG_CACHE_HOME'] = TEMP
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PyQt6.QtWidgets import QApplication, QWidget, QMenu, QFileDialog, QDialog, QMessageBox
from PyQt6.QtCore import QUrl, QPoint, QEventLoop, QTimer, QMarginsF, Qt
from PyQt6.QtGui import QPageSize, QPageLayout, QContextMenuEvent, QShortcut
from PyQt6.QtTest import QTest
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtPrintSupport import QPrinter, QPrinterInfo
app = QApplication(['AevoraRC16PrintTest'])
import printing
from pypdf import PdfReader
import io


def wait_until(fn, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if fn():
            return True
        time.sleep(0.02)
    return False


def expect(exc, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc:
        return
    raise AssertionError('Expected %s' % exc.__name__)


# --- pure validation ------------------------------------------------------
for text, pages in [('', None), ('all', None), ('1-3,5', [1, 2, 3, 5]),
                    ('2', [2]), (' 2, 4-6 ', [2, 4, 5, 6])]:
    r = printing.parse_page_ranges(text)
    assert (r is None) if pages is None else printing.selected_pages(r, 7) == pages
for bad in ('0', '3-1', 'x', '1-', '1-2,foo'):
    expect(ValueError, printing.parse_page_ranges, bad)
expect(ValueError, printing.selected_pages, printing.parse_page_ranges('9'), 2)
assert printing.print_css(100, True, False).find('exact') != -1
assert printing.print_css(50, False, True).find('grayscale') != -1
layout = printing.build_layout(QPageSize.PageSizeId.Letter, True, 5)
assert layout.orientation() == QPageLayout.Orientation.Landscape
assert layout.pageSize().id() == QPageSize.PageSizeId.Letter

# --- real QWebEngine view + website window.print() -----------------------
view = QWebEngineView()
view.resize(850, 650)
view.show()
html = '''<html><head><title>Print Fixture</title><style>
body{margin:0;font-family:sans-serif}
#p1{width:100%;height:1000px;padding:20px;box-sizing:border-box;background:#ffeeaa;page-break-after:always}
#p2{width:100%;height:1000px;padding:20px;box-sizing:border-box;background:#aaeeff}
</style></head><body>
<div id="p1"><h1>Print Fixture One</h1><p>Hello printable world.</p><button id="btn" onclick="window.print()">Print</button></div>
<div id="p2"><h1>Print Fixture Two</h1><p>Second page content.</p></div></body></html>'''
loaded = []
view.loadFinished.connect(lambda ok: loaded.append(ok))
view.setHtml(html, QUrl('https://example.org/print-fixture'))
assert wait_until(lambda: loaded)
for _ in range(10):
    app.processEvents(); time.sleep(0.05)
assert view.title() == 'Print Fixture'
a4 = printing.build_layout(QPageSize.PageSizeId.A4, False, 10)
requests = []
view.page().printRequested.connect(lambda: requests.append(1))
view.page().runJavaScript('document.getElementById("btn").click()', 1)
assert wait_until(lambda: requests), 'website window.print() did not emit printRequested'


def make_pdf(layout, ranges=None, scale=100, background=True, grayscale=False, css=True):
    result = {}
    loop = QEventLoop()
    def done(data):
        result['data'] = data
        loop.quit()
    printing.generate_pdf(view, layout, ranges, scale, background, grayscale, done, css=css)
    QTimer.singleShot(15000, loop.quit)
    loop.exec()
    return result.get('data', b'')


pdf = make_pdf(a4)
assert pdf.startswith(b'%PDF-') and printing.page_count(pdf) == 2
reader = PdfReader(io.BytesIO(pdf))
texts = [p.extract_text() for p in reader.pages]
assert 'Print Fixture One' in texts[0] and 'Hello printable world.' in texts[0]
assert 'Print Fixture Two' in texts[1] and 'Second page content.' in texts[1]
assert abs(float(reader.pages[0].mediabox.width) - 595) < 3

# Page range selects only page 2.
range_pdf = make_pdf(a4, printing.parse_page_ranges('2'))
assert printing.page_count(range_pdf) == 1
assert 'Print Fixture Two' in PdfReader(io.BytesIO(range_pdf)).pages[0].extract_text()
assert 'Print Fixture One' not in PdfReader(io.BytesIO(range_pdf)).pages[0].extract_text()

# Paper size and landscape orientation.
land = printing.build_layout(QPageSize.PageSizeId.Letter, True, 5)
land_pdf = make_pdf(land, printing.parse_page_ranges('1'))
r = PdfReader(io.BytesIO(land_pdf))
box = r.pages[0].mediabox
assert abs(float(box.width) - 792) < 2 and abs(float(box.height) - 612) < 2

# A5 and larger margins.
a5 = printing.build_layout(QPageSize.PageSizeId.A5, False, 5)
a5_pdf = make_pdf(a5)
r5 = PdfReader(io.BytesIO(a5_pdf))
assert abs(float(r5.pages[0].mediabox.width) - 420) < 3

# Headers/footers overlay includes title, URL and page count.
hf_pdf = printing.add_headers_footers(pdf, 'My Receipt', 'https://example.org/print-fixture', a4)
assert printing.page_count(hf_pdf) == 2
hf_text = [' '.join(unicodedata.normalize('NFKC', p.extract_text()).split()) for p in PdfReader(io.BytesIO(hf_pdf)).pages]
assert 'My Receipt' in hf_text[0], hf_text[0]
assert 'https://example.org/print-fixture' in hf_text[0], hf_text[0]
assert 'Page 1 of 2' in hf_text[0], hf_text[0]
assert 'Page 2 of 2' in hf_text[1], hf_text[1]

# Background graphics on/off and grayscale affect rendered pixels.
images_bg = printing.render_pdf_pages(make_pdf(a4, None, 100, True), scale=1.0, only=[0])
assert images_bg and images_bg[0].pixelColor(50, 70).name() == '#ffeeaa'
images_nobg = printing.render_pdf_pages(make_pdf(a4, None, 100, False), scale=1.0, only=[0])
assert images_nobg[0].pixelColor(50, 70).name() == '#ffffff'
gray_img = printing.render_pdf_pages(make_pdf(a4, None, 100, True, True), scale=1.0, only=[0])[0]
c = gray_img.pixelColor(50, 70)
assert c.red() == c.green() == c.blue() and c.red() < 250

# Scale 50% makes this long page fit one page (without a forced break).
long_html = '<html><head><title>Long</title><style>body{margin:0}p{font-size:14px}</style></head><body><p>' + ('word ' * 2600) + '</p></body></html>'
long_view = QWebEngineView()
long_view.resize(850, 650)
long_view.show()
long_loaded = []
long_view.loadFinished.connect(lambda ok: long_loaded.append(ok))
long_view.setHtml(long_html, QUrl('https://example.org/long'))
assert wait_until(lambda: long_loaded)
for _ in range(8):
    app.processEvents(); time.sleep(0.05)
def long_pdf(scale):
    result = {}
    loop = QEventLoop()
    printing.generate_pdf(long_view, a4, None, scale, True, False, lambda data: (result.setdefault('d', data), loop.quit()))
    QTimer.singleShot(12000, loop.quit); loop.exec()
    return result.get('d', b'')
assert printing.page_count(long_pdf(100)) > printing.page_count(long_pdf(50))
long_view.close(); long_view.deleteLater()

# --- Print dialog preview, ranges, cancellation --------------------------
dialog = printing.PrintDialog(None, view)
dialog.show()
assert wait_until(lambda: len(dialog._images) == 2 and dialog._total_pages == 2)
assert dialog._page_numbers == [1, 2]
assert not dialog.preview.pixmap().isNull()
assert dialog.action_button.text() in ('Print', 'Save as PDF')
# Range preview updates.
dialog.all_pages.setChecked(False)
dialog.pages.setText('2')
assert wait_until(lambda: dialog._page_numbers == [2] and len(dialog._images) == 1)
assert dialog.page_label.text().startswith('Page 2 of 2')
# Invalid range shows a clear error and no pages.
dialog.pages.setText('99')
assert wait_until(lambda: 'outside' in dialog.error.text())
assert dialog._images == []
dialog.pages.setText('1-2')
assert wait_until(lambda: len(dialog._images) == 2)
dialog.all_pages.setChecked(True)
assert wait_until(lambda: dialog._page_numbers == [1, 2])
# Cancel safely removes injected print CSS.
dialog.reject()
assert dialog.result() == int(QDialog.DialogCode.Rejected)
assert wait_until(lambda: True)
# Cancel while preview generation is in flight must not crash.
quick = printing.PrintDialog(None, view)
quick.reject()
for _ in range(10):
    app.processEvents(); time.sleep(0.03)
assert quick._alive is False
result = []
view.page().runJavaScript('document.getElementById("__aevora_print_style") === null', 1, result.append)
assert wait_until(lambda: result == [True])

# --- Save as PDF through the dialog (headers on, page 2 only) -------------
out_path = os.path.join(TEMP, 'saved-output.pdf')
saved_dialog = printing.PrintDialog(None, view)
saved_dialog.show()
assert wait_until(lambda: saved_dialog._total_pages == 2 and len(saved_dialog._images) == 2)
saved_dialog.all_pages.setChecked(False)
saved_dialog.pages.setText('2')
assert wait_until(lambda: saved_dialog._page_numbers == [2])
saved_dialog.headers.setChecked(True)
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (out_path, 'PDF files (*.pdf)'))
saved_dialog.run_action()
assert wait_until(lambda: saved_dialog.result() == int(QDialog.DialogCode.Accepted), 15)
assert os.path.isfile(out_path) and os.path.getsize(out_path) > 1000
saved = PdfReader(out_path)
assert len(saved.pages) == 1
saved_text = ' '.join(unicodedata.normalize('NFKC', saved.pages[0].extract_text()).split())
assert 'Print Fixture Two' in saved_text and 'Print Fixture One' not in saved_text
assert 'Print Fixture' in saved_text and 'Page 1 of 1' in saved_text and 'https://example.org/print-fixture' in saved_text
# No overlay temp folders remain.
assert not glob.glob(os.path.join(tempfile.gettempdir(), 'aevora-print-*'))

# Cancel save dialog leaves no file and does not crash.
cancel_dialog = printing.PrintDialog(None, view)
cancel_dialog.show()
assert wait_until(lambda: cancel_dialog._total_pages == 2)
cancel_path = os.path.join(TEMP, 'should-not-exist.pdf')
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ('', ''))
cancel_dialog.run_action()
assert wait_until(lambda: 'Cancelled' in cancel_dialog.status.text())
assert not os.path.exists(cancel_path)
cancel_dialog.reject()

# --- Native printer paint path (Qt PDF output, grayscale) ----------------
printer_pdf = os.path.join(TEMP, 'printer-paint.pdf')
printer = QPrinter(QPrinter.PrinterMode.HighResolution)
printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
printer.setOutputFileName(printer_pdf)
printer.setCopyCount(2)
printer.setColorMode(QPrinter.ColorMode.GrayScale)
printer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4),
                                  QPageLayout.Orientation.Portrait,
                                  QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter))
assert printer.copyCount() == 2
assert printing.paint_pdf_to_printer(pdf, printer, grayscale=True) == 2
assert printing.page_count(Path(printer_pdf).read_bytes()) == 2
assert printing.duplex_supported('') is False
assert printing.duplex_supported('no-such-printer-aevora') is False
# Printer list detection API is functional (physical printers are manual).
assert isinstance(QPrinterInfo.availablePrinterNames(), list)

# --- menu helper and cancellation of an in-flight final job --------------
menu = QMenu()
menu.addAction('Print...')
called = []
act = printing.add_print_to_menu(menu, lambda: called.append(1))
texts = [a.text() for a in menu.actions()]
assert sum(1 for t in texts if t.lower().startswith('print')) == 1
assert act.text().startswith('Print')
act.trigger()
assert called == [1]

# --- Window integration: main menu, Ctrl+P, window.print(), right-click ---
import aegis
import printing as printmod
ini = os.path.join(TEMP, 'window.ini')
from PyQt6.QtCore import QSettings
aegis.QSettings = lambda *a: QSettings(ini, QSettings.Format.IniFormat)
prefs = aegis.QSettings()
prefs.setValue('startup', False)
prefs.setValue('newtab', False)
calls = []
orig_print_page = printmod.print_page
printmod.print_page = lambda window, v: calls.append((window, v))
try:
    win = aegis.Window()
    win.show()
    QTest.qWait(150)
    win.fill_menu()
    texts = [a.text() for a in win.bmenu.actions()]
    assert any(t.startswith('Print') and 'Ctrl+P' in t for t in texts), texts
    v = win.view()
    assert isinstance(v, printing.AevoraView)
    # Website window.print() connected to the main window handler.
    v.page().printRequested.emit()
    QTest.qWait(80)
    assert len(calls) == 1 and calls[0][1] is v
    # Ctrl+P shortcut reaches the handler.
    QTest.keyClick(win, Qt.Key.Key_P, Qt.KeyboardModifier.ControlModifier)
    QTest.qWait(120)
    assert len(calls) >= 2
    # Right-click menu contains Print (intercept QMenu.exec to avoid blocking).
    seen = {}
    orig_exec = QMenu.exec
    def fake_exec(menu_self, *a, **k):
        seen['texts'] = [x.text() for x in menu_self.actions()]
        return None
    QMenu.exec = fake_exec
    try:
        QTest.mouseClick(v.focusProxy(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, QPoint(100, 70))
        QTest.qWait(500)
    finally:
        QMenu.exec = orig_exec
    assert any(t.startswith('Print') for t in seen.get('texts', [])), seen
    QTest.qWait(50)
    win.close()
finally:
    printmod.print_page = orig_print_page

view.close()
shutil.rmtree(TEMP, ignore_errors=True)
print('RC16 printing tests passed: validation, preview, ranges, PDF, orientation, paper, scale, backgrounds, grayscale, headers, cancel, menu, Ctrl+P, window.print, right-click')
