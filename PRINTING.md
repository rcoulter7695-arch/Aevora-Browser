# Printing in RC16

Updated: 2026-12-28

RC16 adds desktop and Android printing. No page is sent to a printer or PDF
file without the user pressing Print or Save as PDF in a dialog.

## Desktop (Linux x86-64, Windows x64)

Implementation: `desktop/printing.py`, integrated in `desktop/aegis.py` and
`desktop/bookmark_ui.py`.

### Entry points

- Main browser menu: **Print…** (added through `add_print_to_menu`).
- Keyboard: **Ctrl+P** while the browser window is active.
- Web page right-click: **Print…** (custom `AevoraView` context menu).
- Website **Print** buttons and `window.print()` calls (Qt WebEngine print
  request handling calls the same print dialog).
- Only the current page is printed; private sessions use the same in-memory
  path and leave no print temp files.

### Dialog and options

- **Print preview** rendered from the exact PDF that will be printed/saved,
  with page navigation and page count.
- **Printer list** from the OS (`QPrinterInfo.availablePrinterNames()`),
  when printers are installed. The default printer is selected when present.
- **Save as PDF** output with a file chooser.
- **Physical printing** to the selected printer.
- **Copies** (1–99).
- **Page ranges** (for example `1-3,5`; validated and clamped to page count).
- **Orientation**: portrait/landscape.
- **Paper size**: A4, Letter, Legal, A3, A5, B5, Tabloid.
- **Margins**: configurable in millimetres.
- **Scale**: percentage (50–200%).
- **Background graphics** on/off.
- **Color / grayscale** (for printer output; Save as PDF stays color).
- **Duplex**: off, long edge, short edge; enabled only when the selected
  printer reports duplex support.
- **Headers and footers** on/off, with page title, URL and page number.
- **Safe cancel**: Cancel/dialog close stops any pending render, ignores stale
  preview/final callbacks, and removes all temporary overlay files. A print
  job already handed to the OS spooler cannot always be recalled by the app.

### How it renders

- Qt WebEngine `printToPdf` renders the page with paper size, orientation,
  margins, ranges, scale and injected print CSS for background/grayscale.
- `pypdfium2` renders preview images and paints each PDF page to a configured
  `QPrinter` at high resolution (2.4x) for physical output.
- `pypdf` adds optional header/footer overlays and handles page selection.
- Temporary files are created inside per-dialog temp directories and deleted
  on finish, error, cancel and dialog close. No temporary PDF is kept after
  Save as PDF or physical print completes.

### Desktop verification and limits

`rc16_printing_test.py` passed on 2026-12-28 (offscreen, packaged Python
3.12.10 runtime). It covers option validation, page ranges, preview, PDF
generation, orientation, paper sizes, scale, background on/off, grayscale,
headers/footers, cancel, main-menu entry, Ctrl+P shortcut, `window.print()`
and right-click menu wiring. The packaged AppImage offscreen self-test also
passes.

The offscreen test host has no configured physical printers, so the actual
hardware print path (printer selection, spooler, duplex hardware, copies on a
physical device, ink/toner output) was **not** hardware-tested. CUPS is
supplied by the OS when installed; Aevora uses Qt PrintSupport and does not
bundle or replace CUPS. The Windows installer includes `pypdf` and
`pypdfium2` (including `pypdfium2_raw/pdfium.dll`), but Windows printing was
not manually tested in this session (the installer was validated under Wine
for install/upgrade/uninstall only).

## Android

Implementation: `Main.java` (`printFilter`, `requestPrint`, `printPage`, menu
item, JS bridge) integrated with the existing WebView menus.

- Bottom menu **Print** opens Android's native print framework via
  `PrintManager.print(...)` and `WebView.createPrintDocumentAdapter(title)`.
- The native framework supplies printer discovery, preview, paper/size/color
  options, copies, page ranges where supported, physical printing and
  **Save as PDF**.
- A JS hook on the top frame replaces `window.print()` with
  `window.AevoraPrint.request()` when the bridge is present, so website Print
  buttons and `window.print()` open the same native print dialog. Duplicate
  requests within 1.5 s are throttled to avoid stacked dialogs. If the bridge
  fails, the original `window.print()` is attempted.
- Printing is guarded while the activity is finishing/destroyed or the WebView
  is null; failures show a Toast instead of crashing. Background/print
  handoff follows Android's print framework lifecycle.

Android build compilation (`javac`, `d8`, `aapt2`, `zipalign`) passed for the
RC16 unsigned aligned APK. Android device print testing (native preview,
physical printer, Save as PDF, cancel, background stability) is **pending**
because the production APK signing password was not available and no Android
device test was run in this session. `android_session_test.py` also passes
after updating its `Passwords` fixture for the new pause hooks.
