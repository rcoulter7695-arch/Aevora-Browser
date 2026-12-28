from transfers import *
from PyQt6.QtWidgets import QApplication
import time,tempfile,libtorrent as lt,os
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
    for source in (meta,link):
        w=Transfers(None)
        # RC16: normal torrents require explicit Unprotected mode; these low-level fixtures opt out.
        w.vpn_controller.protected_mode=lambda:False
        w.settings=QSettings(td+"/recall.ini",QSettings.Format.IniFormat)
        w.recall_changed(True)
        w.session=make_session(True)
        params=parameters(source)
        partial=Path(tempfile.mkdtemp(prefix=torrent_prefix(params),dir=td))
        (partial/f.name).write_bytes(f.read_bytes()[:262144])
        try:check_partial(params,td)
        except ValueError:pass
        else:raise AssertionError('unknown folder accepted')
        h=w.start(params,str(partial),'demo',resume=True)
        assert w.remembered(parameters(source))==str(partial)
        w.recall_changed(False)
        assert not w.remembered(parameters(source))
        w.recall_changed(True)
        assert w.remembered(parameters(source))==str(partial)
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
        assert not w.remembered(parameters(source))
        assert (Path(row.toolTip(0))/f.name).read_bytes()==f.read_bytes()
    print('Both local transfers passed')
