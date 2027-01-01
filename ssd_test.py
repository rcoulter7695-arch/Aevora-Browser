from transfers import *
from PyQt6.QtWidgets import QApplication
import time,tempfile,libtorrent as lt,os,sys
if not os.path.isdir('/dev/shm'):
    print('SKIP: secondary-drive test needs a separate Linux mount (/dev/shm is absent on this host)')
    sys.exit(0)
app=QApplication([])
with tempfile.TemporaryDirectory() as td:
    root=Path(td)
    f=root/'example.bin'
    f.write_bytes(os.urandom(512*1024))
    fs=lt.file_storage()
    lt.add_files(fs,str(f))
    t=lt.create_torrent(fs)
    lt.set_piece_hashes(t,td)
    meta=root/'test.torrent'
    meta.write_bytes(lt.bencode(t.generate()))
    seed=make_session(True)
    p=parameters(meta)
    p.save_path=td
    sh=seed.add_torrent(p)
    link=lt.make_magnet_uri(sh)
    target=tempfile.TemporaryDirectory(dir='/dev/shm',prefix='SSD test ')
    prefs=QSettings(str(root/'settings.ini'),QSettings.Format.IniFormat)
    for source in (meta,link):
        w=Transfers(None)
        # RC16: normal torrents require explicit Unprotected mode; these low-level fixtures opt out.
        w.vpn_controller.protected_mode=lambda:False
        w.session=make_session(True)
        picker=FolderPicker(w,settings=prefs)
        if source==meta:
            picker.path.setText(target.name)
            picker.keep.setChecked(True)
        assert picker.path.text()==target.name
        picker.accept()
        assert picker.result()==1
        h=w.start(parameters(source),picker.folder,'demo')
        w.action('Pause')
        w.refresh()
        w.action('Resume')
        time.sleep(.6)
        print(sh.status().state,seed.listen_port(),h.status().state,flush=True)
        h.connect_peer(('127.0.0.1',seed.listen_port()))
        for i in range(300):
            time.sleep(.05)
            w.refresh()
            if not w.timer.isActive():break
        row=w.tree.currentItem()
        print(row.text(1),row.toolTip(1),row.text(2),flush=True)
        assert row.text(1)=='Complete' and w.session is None
        assert Path(row.toolTip(0)).parent==Path(target.name)
        assert (Path(row.toolTip(0))/f.name).read_bytes()==f.read_bytes()
    print('Both local transfers passed')

    target.cleanup()
    for path,expected in [(target.name,''),(td,'/missing-mount')]:
        try: destination_folder(path,expected)
        except ValueError:pass
        else:raise AssertionError('Unavailable path accepted')
    print('Folder tests passed')
