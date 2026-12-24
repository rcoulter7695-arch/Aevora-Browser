import sys,ipaddress,subprocess,tempfile,pathlib,shutil,os
sys.path[:0]=['desktop','AppDir/usr/app']
required=['json.jar','zxing.jar','javacheck']
missing=[name for name in required if not pathlib.Path(name).exists()]
if missing or not shutil.which('java'):
    print('SKIP: local pair test needs Java and these test files that are not in the repository: %s (java: %s)' % (
        ', '.join(missing) or 'none missing', bool(shutil.which('java'))))
    sys.exit(0)
import segno,nearby,vault
nearby.NETS.append(ipaddress.ip_network('127.0.0.0/8'))
state={'zoom':'120','newtab':'true','link:https://desktop.example':'Desktop'}
def apply(host,local,base):
    global state
    state=vault.combine(local,base,state)
    return state
with tempfile.TemporaryDirectory() as folder:
    code=nearby.make_code('192.168.0.5')
    path=pathlib.Path(folder)/'trial.png'
    segno.make(code,micro=False,error='m').save(str(path),scale=5,border=4)
    local=code.replace('192.168.0.5','127.0.0.1')
    host=nearby.Host(local,apply)
    try:
        subprocess.run(['java','-cp',os.pathsep.join(required),'org.aegis.preview.LocalInterop',str(path)],check=True)
        assert state=={'zoom':'120','newtab':'true','images':'false','link:https://mobile.example':'Renamed'}
        before=state.copy()
        try:nearby.exchange(nearby.make_code('127.0.0.1'),{'link:https://wrong.example':'No'},None)
        except ConnectionError:pass
        else:raise AssertionError('wrong key')
        assert state==before
        assert nearby.exchange(local,{},None)==before
        assert not nearby.private('8.8.8.8')
        print('Incorrect key rejected, no mutations, desktop sync passed')
    finally:host.close()
