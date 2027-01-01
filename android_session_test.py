"""Verify Android session restoration never saves or restores private sessions."""
import pathlib,subprocess,tempfile
s=pathlib.Path('Main.java').read_text()
def grab(start,end):
    a=s.index(start); b=s.index(end,a)
    return s[a:b]
pause=grab(' @Override protected void onPause(){',' @Override public void onTrimMemory(')
state=grab(' protected void onSaveInstanceState(Bundle out){',' String startupPage(Bundle state){')
startup=grab(' String startupPage(Bundle state){',' public void onCreate(')
migrate=grab(' void migrateStartupHome(){',' LinearLayout browser;')
code="""import java.util.*;
class AndroidSessionTest {
 static class Bundle {
  HashMap<String,String> values=new HashMap<>();
  void putString(String k,String v){values.put(k,v);}
  String getString(String k){return values.get(k);}
 }
 static class Prefs {
  HashMap<String,Object> values=new HashMap<>();
  boolean contains(String k){return values.containsKey(k);}
  boolean getBoolean(String k,boolean d){Object v=values.get(k);return v instanceof Boolean?(Boolean)v:d;}
  String getString(String k,String d){Object v=values.get(k);return v instanceof String?(String)v:d;}
  Editor edit(){return new Editor(this);}
  static class Editor {
   Prefs p; Editor(Prefs p){this.p=p;}
   Editor putString(String k,String v){p.values.put(k,v);return this;}
   Editor putBoolean(String k,boolean v){p.values.put(k,v);return this;}
   Editor remove(String k){p.values.remove(k);return this;}
   void apply(){}
  }
 }
 static class Web {String url;Web(String u){url=u;}String getUrl(){return url;}}
 static class Passwords {void lock(){} void pauseNow(){} static void onActivityPause(Object a){}}
 static class CookieManager {static CookieManager getInstance(){return new CookieManager();}void flush(){}}
 static class Timer {void removeCallbacks(Runnable r){}}
 static class Base {void onSaveInstanceState(Bundle b){}void onPause(){}}
 static class Test extends Base {
  Prefs store=new Prefs();Passwords passwords;CookieManager cm;
  Timer timer=new Timer();Runnable loginCheck=()->{};Web web;boolean clearing,sites;
  String pendingLink;String savedUrl;
  boolean keepSites(){return sites;}
  boolean isFinishing(){return false;}
  static String recoverable(String url){return url==null?null:(url.startsWith("https://")?url:null);}
  Object getIntent(){return null;}
  String incoming(Object o){return null;}
  """+pause+"\n"+state+"\n"+startup+"\n"+migrate+"""
 }
 static Bundle bundle(String key,String value){Bundle b=new Bundle();b.putString(key,value);return b;}
 public static void main(String[] args){
  Test t=new Test();
  // Private (Strict) mode never saves session data.
  t.sites=false;t.store.values.put("restoreSession",true);t.web=new Web("https://private.example/a");
  t.onPause();
  if(t.store.values.containsKey("sessionPage"))throw new AssertionError("private page saved onPause");
  Bundle out=new Bundle();t.onSaveInstanceState(out);
  if(out.getString("resumePage")!=null)throw new AssertionError("private page saved in state");
  t.store.values.put("sessionPage","https://private.example/a");
  if(t.startupPage(null)!=null)throw new AssertionError("private page restored");
  if(t.startupPage(bundle("resumePage","https://private.example/a"))!=null)throw new AssertionError("private state restored");
  // Saved session saves and restores when enabled.
  t.sites=true;t.store.values.put("restoreSession",true);t.web=new Web("https://saved.example/a");
  t.onPause();
  if(!"https://saved.example/a".equals(t.store.values.get("sessionPage")))throw new AssertionError("saved page missing");
  Bundle savedOut=new Bundle();t.onSaveInstanceState(savedOut);
  if(!"https://saved.example/a".equals(savedOut.getString("resumePage")))throw new AssertionError("saved state missing");
  if(!"https://saved.example/a".equals(t.startupPage(null)))throw new AssertionError("saved page not restored");
  if(!"https://saved.example/a".equals(t.startupPage(savedOut)))throw new AssertionError("saved state not restored");
  // Disabled restoration clears saved page.
  t.store.values.put("restoreSession",false);t.onPause();
  if(t.store.values.containsKey("sessionPage"))throw new AssertionError("session data kept while disabled");
  if(t.startupPage(null)!=null)throw new AssertionError("page restored while disabled");
  // Legacy profile with startup=false loads the homepage once after upgrade.
  t.store.values.put("startup",false);
  t.migrateStartupHome();
  if(!t.store.getBoolean("startup",false))throw new AssertionError("legacy startup not migrated");
  if(!t.store.contains("startupHomeRC14"))throw new AssertionError("migration marker missing");
  t.store.values.put("startup",false);
  t.migrateStartupHome();
  if(t.store.getBoolean("startup",true))throw new AssertionError("later startup choice overwritten");
  System.out.println("Android private-session and restore checks passed");
 }
}
"""
with tempfile.TemporaryDirectory() as t:
    p=pathlib.Path(t)/'AndroidSessionTest.java'
    p.write_text(code)
    subprocess.run(['java','-ea',str(p)],check=True)
