// Copyright © 2026 Randall Coulter — GPL-3.0
package org.aegis.preview;
import org.json.JSONObject;
import android.app.*;
import android.os.*;
import android.view.*;
import android.view.inputmethod.*;
import android.widget.*;
import android.webkit.*;
import android.net.Uri;
import java.io.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicInteger;

public class Main extends Activity {
 Passwords passwords;
 void openPasswords(Uri source){if(passwords==null)passwords=new Passwords(this);passwords.quickMode=0;passwords.start(source);}
 android.content.SharedPreferences store;
 static final String HOME="https://duckduckgo.com/";
 volatile boolean block=true;
 String homepage(){String h=store.getString("home","");return valid(h)?h:HOME;}
 boolean valid(String s){
   if(s==null || !safe(Uri.parse(s)))return false;
   try{java.net.URI uri=new java.net.URI(s);return uri.getHost()!=null && uri.getRawUserInfo()==null;}
   catch(Exception e){return false;}
 }
 void loadHome(){if(ready)web.loadUrl(homepage());}
 void migrateStartupHome(){
   if(store.contains("startupHomeRC14"))return;
   // Old RC13 and early RC14 profiles may keep startup=false. Load the
   // saved homepage once, then honor later user changes.
   store.edit().putBoolean("startup",true).putBoolean("startupHomeRC14",true).apply();
 }
 LinearLayout browser;
 Bookmarks manager;
 final android.util.LruCache<String,android.graphics.Bitmap> icons=new android.util.LruCache<>(96);
 void refreshBooks(){if(manager!=null&&manager.getVisibility()==View.VISIBLE)manager.refresh();}
 void quickAccess(){
   List<Shelf.Entry> links=Quick.list(store.getAll());
   String[] names=new String[links.size()+2];
   names[0]="Add current page…";names[1]="Manage bookmarks…";
   for(int i=0;i<links.size();i++){
     Shelf.Entry e=links.get(i);
     names[i+2]=e.name+"\n"+Uri.parse(e.url).getHost();
   }
   new AlertDialog.Builder(this).setTitle("Quick access").setItems(names,(box,index)->{
     if(index==0)saveLink(web.getUrl(),web.getTitle(),true);
     else if(index==1)bookmarks();
     else{
       String url=links.get(index-2).url;
       if(ready && safe(Uri.parse(url)))web.loadUrl(url);
     }
   }).setNegativeButton("Close",null).show();
 }
 void saveLink(String url,String name){saveLink(url,name,false);}
 void saveLink(String url,String name,boolean addQuick){
   if(!safe(Uri.parse(url==null?"":url))){Toast.makeText(this,"Open an HTTPS page first",0).show();return;}
   boolean editing=store.contains("link:"+url);
   LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);
   box.setPadding(dp(20),dp(10),dp(20),dp(6));
   EditText field=new EditText(this);field.setSingleLine();field.setHint("Name");
   field.setText(store.getString("link:"+url,name==null?url:name));box.addView(field);
   TextView domain=new TextView(this);domain.setText(Uri.parse(url).getHost());domain.setPadding(dp(5),0,0,dp(18));box.addView(domain);
   Spinner dest=new Spinner(this);
   List<String> groups=new ArrayList<>(new Shelf(store.getAll()).counts.keySet());
   dest.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,groups));
   dest.setSelection(Math.max(0,groups.indexOf(store.getString("place:"+url,Shelf.MOBILE))));
   box.addView(dest,-1,dp(48));
   CheckBox pin=new CheckBox(this);pin.setText("Show in Quick access");
   pin.setChecked(addQuick||store.contains("quick:"+url));box.addView(pin);
   new AlertDialog.Builder(this).setTitle(editing?"Edit bookmark":"Save bookmark").setView(box)
    .setPositiveButton("Save",(d,i)->{
     String title=field.getText().toString().trim();
     store.edit().putString("link:"+url,title.isEmpty()?url:title).putString("place:"+url,groups.get(dest.getSelectedItemPosition())).apply();
     if(!pin.isChecked())store.edit().remove("quick:"+url).apply();
     else if(addQuick||!store.contains("quick:"+url))store.edit().putLong("quick:"+url,System.currentTimeMillis()).apply();
     refreshBooks();Toast.makeText(this,"Bookmark saved",0).show();
    }).setNegativeButton("Cancel",null).show();
 }
 void chooseExport(){
   android.content.Intent pick=new android.content.Intent(android.content.Intent.ACTION_OPEN_DOCUMENT);
   pick.addCategory(android.content.Intent.CATEGORY_OPENABLE);
   pick.setType("*/*");
   pick.putExtra(android.content.Intent.EXTRA_MIME_TYPES,new String[]{"text/html","application/xhtml+xml","text/plain","application/octet-stream"});
   try{startActivityForResult(pick,104);}
   catch(android.content.ActivityNotFoundException e){Toast.makeText(this,"No file picker available",1).show();}
 }
 protected void onActivityResult(int code,int result,android.content.Intent data){
   super.onActivityResult(code,result,data);
   if(code==Release.SAVE){Release.save(this,result,data);return;}
   if(code==712){if(result==RESULT_OK&&data!=null&&data.getData()!=null&&"content".equals(data.getData().getScheme()))openPasswords(data.getData());return;}
   if(code==601){if(result==RESULT_OK&&data!=null)confirmPair(data.getStringExtra("pair"));return;}
   if(code!=104||result!=RESULT_OK||data==null||data.getData()==null)return;
   Uri file=data.getData();
   if(!"content".equals(file.getScheme()))return;
   Toast.makeText(this,"Reading bookmark export…",0).show();
   new Thread(()->{
     try(InputStream input=getContentResolver().openInputStream(file)){
       ByteArrayOutputStream out=new ByteArrayOutputStream();
       byte[] buffer=new byte[8192];
       int size;
       while((size=input.read(buffer))!=-1){
         if(out.size()+size>8000000)throw new IOException();
         out.write(buffer,0,size);
       }
       android.text.Spanned text=android.text.Html.fromHtml(out.toString("UTF-8"),android.text.Html.FROM_HTML_MODE_COMPACT);
       Map<String,String> links=new LinkedHashMap<>();
       for(android.text.style.URLSpan link:text.getSpans(0,text.length(),android.text.style.URLSpan.class)){
         String url=link.getURL().replaceFirst("(?i)^http://","https://");
         if(url.length()>16384||!valid(url))continue;
         String name=text.subSequence(text.getSpanStart(link),text.getSpanEnd(link)).toString().trim();
         links.put("link:"+url,name.isEmpty()?url:name.substring(0,Math.min(name.length(),1024)));
       }
       runOnUiThread(()->{
         if(isFinishing()||isDestroyed())return;
         for(String key:new ArrayList<String>(links.keySet()))if(store.contains(key))links.remove(key);
         if(links.isEmpty()){Toast.makeText(this,"No new supported links found",1).show();return;}
         new AlertDialog.Builder(this).setTitle("Import bookmarks")
          .setMessage("Add "+links.size()+" new links to your bookmarks? HTTP links become HTTPS. Folders are combined.")
          .setNegativeButton("Cancel",null).setPositiveButton("Import",(d,i)->{
            android.content.SharedPreferences.Editor editor=store.edit();
            for(Map.Entry<String,String> pair:links.entrySet())if(!store.contains(pair.getKey()))editor.putString(pair.getKey(),pair.getValue()).putString("place:"+pair.getKey().substring(5),Shelf.IMPORTED);
            editor.apply();refreshBooks();
            Toast.makeText(this,"Bookmarks imported",0).show();
          }).show();
       });
     }catch(Exception error){runOnUiThread(()->Toast.makeText(this,"Choose a readable HTML bookmark export under 8 MB.",1).show());}
   }).start();
 }
 void bookmarks(){
   browser.setVisibility(View.GONE);manager.setVisibility(View.VISIBLE);manager.showRoot();
 }
 volatile boolean youtube=true;
 String filterScript="",consentScript="";
 long lastPrintRequest;
 static boolean youtubeHost(String h){
   return "youtube.com".equals(h)||"www.youtube.com".equals(h)||"m.youtube.com".equals(h)||"music.youtube.com".equals(h)||"www.youtube-nocookie.com".equals(h)||"youtube-nocookie.com".equals(h);
 }
 void videoFilter(WebView w,String url){
   if(block && youtube && url!=null && !store.getBoolean("shieldOff:"+hostOf(url),false) && youtubeHost(Uri.parse(url).getHost()) && w.getSettings().getJavaScriptEnabled())
      w.evaluateJavascript(filterScript,null);
 }
 void consentFilter(WebView w,String url){
   if(!consentScript.isEmpty() && store.getBoolean("consentHide",true) && url!=null &&
      "https".equalsIgnoreCase(Uri.parse(url).getScheme()) && w.getSettings().getJavaScriptEnabled())
      w.evaluateJavascript(consentScript,null);
 }
 int privacyChoice(String key){
   Object value=store.getAll().get(key);
   if(value instanceof Integer){int n=(Integer)value;if(n>=0 && n<=2)return n;}
   return 0;
 }
 boolean keepSites(){return Boolean.TRUE.equals(store.getAll().get("rememberSites"));}
 RadioGroup options(String key,String... labels){
   RadioGroup group=new RadioGroup(this);
   for(String label:labels){
     RadioButton button=new RadioButton(this);
     button.setId(View.generateViewId());button.setText(label);group.addView(button);
   }
   group.check(group.getChildAt(privacyChoice(key)).getId());
   return group;
 }
 int selected(RadioGroup group){return Math.max(0,group.indexOfChild(group.findViewById(group.getCheckedRadioButtonId())));}

 volatile String aiRoot="";
 volatile boolean aiCompat;
 boolean verifySite(String url){
   String h=hostOf(url);
   return !h.isEmpty() && store.getBoolean("verifySite:"+h,false);
 }
 boolean verificationActive(String url){
   return verifySite(url) || AiSites.verificationHost(url) || AiSites.verificationPath(url);
 }
 boolean allowThirdParty(WebView view){
   return privacyChoice("cookieRule")==1 || (view!=null && verificationActive(view.getUrl()));
 }
 boolean storageAllowed(String url){
   return privacyChoice("cookieRule")!=2 && (keepSites() || (aiCompat&&!AiSites.root(url).isEmpty()) ||
     (store.getBoolean("loginStorage",false)&&AiSites.loginOrigin(url)) || verificationActive(url));
 }
 void siteStorage(String url){
   aiRoot=AiSites.root(url);
   boolean allow=storageAllowed(url);
   if(web.getSettings().getDomStorageEnabled()!=allow)web.getSettings().setDomStorageEnabled(allow);
 }
 void cookiePolicy(){
   int rule=privacyChoice("cookieRule");
   CookieManager jar=CookieManager.getInstance();
   jar.setAcceptCookie(rule!=2);
   jar.setAcceptThirdPartyCookies(web,allowThirdParty(web));
   aiCompat=store.getBoolean("aiCompat",false);siteStorage(web.getUrl());
 }
 @Override protected void onPause(){
   super.onPause();timer.removeCallbacks(loginCheck);
   if(passwords!=null)passwords.pauseNow();
   Passwords.onActivityPause(this);
   if(web!=null && keepSites() && !clearing)CookieManager.getInstance().flush();
   if(web!=null && !clearing){
     if(store.getBoolean("restoreSession",false) && keepSites()){
       String current=recoverable(web.getUrl());
       if(current!=null)store.edit().putString("sessionPage",current).apply();
       else store.edit().remove("sessionPage").apply();
     }else store.edit().remove("sessionPage").apply();
   }
 }
 @Override public void onTrimMemory(int level){
   super.onTrimMemory(level);
   if(level>=android.content.ComponentCallbacks2.TRIM_MEMORY_RUNNING_LOW && ui!=null)ui.previews.clear();
 }
 static final int STORAGE_REQUEST=832;
 String[] pendingDownload;
 void startDownload(String url,String agent,String disposition,String mime){
   Uri uri=Uri.parse(url);
   if(!"https".equalsIgnoreCase(uri.getScheme())||uri.getHost()==null||uri.getUserInfo()!=null){Toast.makeText(this,"Only HTTPS downloads are supported",0).show();return;}
   if(Build.VERSION.SDK_INT<29 && checkSelfPermission(android.Manifest.permission.WRITE_EXTERNAL_STORAGE)!=0){
     pendingDownload=new String[]{url,agent,disposition,mime};
     requestPermissions(new String[]{android.Manifest.permission.WRITE_EXTERNAL_STORAGE},STORAGE_REQUEST);return;
   }
   String name=URLUtil.guessFileName(url,disposition,mime).replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]","_").trim();
   if(name.isEmpty()||name.equals(".")||name.equals(".."))name="download";
   try{
     DownloadManager.Request request=new DownloadManager.Request(uri);
     if(mime!=null && !mime.trim().isEmpty())request.setMimeType(mime);
     if(agent!=null && !agent.isEmpty())request.addRequestHeader("User-Agent",agent);
     String cookie=CookieManager.getInstance().getCookie(url);
     if(cookie!=null && !cookie.isEmpty())request.addRequestHeader("Cookie",cookie);
     request.setTitle(name);request.setDescription(uri.getHost());
     request.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
     request.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS,name);
     getSystemService(DownloadManager.class).enqueue(request);
     Toast.makeText(this,"Download started: "+name,0).show();
   }catch(Exception ex){Toast.makeText(this,"Could not start the download",1).show();}
 }
 @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] grants){
   super.onRequestPermissionsResult(code,permissions,grants);
   if(code!=STORAGE_REQUEST)return;
   String[] job=pendingDownload;pendingDownload=null;
   if(job!=null && grants.length>0 && grants[0]==0)startDownload(job[0],job[1],job[2],job[3]);
   else Toast.makeText(this,"Storage permission is needed for downloads on this Android version",1).show();
 }
 void applyPrefs(){
   cookiePolicy();
   youtube=store.getBoolean("ytfilter",true);
   block=store.getBoolean("ads",true);
   for(WebView tab:tabs)configureTab(tab);


   count.setText(block?"  "+hits.get()+" blocked":"  Filters off");
 }
 byte[] pendingUpdate;
 void about(){
   new AlertDialog.Builder(this).setIcon(getApplicationInfo().icon)
     .setTitle("Aevora Browser")
     .setMessage("A New Era of Privacy\nVersion 1.0.0-rc16\n\nCreated by Randall Coulter\n© 2026 Randall Coulter\n\nPowered by Android System WebView. Uses domain filters derived from EasyList and EasyPrivacy.\n\nAevora application source is licensed under GNU GPL v3.")
     .setNegativeButton("Updates",(d,i)->{android.content.SharedPreferences p=getSharedPreferences("release",0);new AlertDialog.Builder(this).setTitle("Browser updates").setMultiChoiceItems(new String[]{"Check GitHub for updates on launch"},new boolean[]{p.getBoolean("auto",true)},(box,j,on)->p.edit().putBoolean("auto",on).apply()).setPositiveButton("Check now",(box,j)->Release.check(this,true)).setNegativeButton("Close",null).show();})
     .setPositiveButton("Close",null)
     .setNeutralButton("Copyright and licenses",(d,i)->licenses()).show();
 }
 void licenses(){
   StringBuilder text=new StringBuilder();
   for(String file:new String[]{"COPYRIGHT.txt","GPL.txt","ZXing-LICENSE.txt"}){
     try(BufferedReader reader=new BufferedReader(new InputStreamReader(getAssets().open(file),"UTF-8"))){
       String line;
       while((line=reader.readLine())!=null)text.append(line).append('\n');
       text.append('\n');
     }catch(IOException ex){text.append("Unable to read ").append(file);}
   }
   new AlertDialog.Builder(this).setTitle("Copyright and licenses").setMessage(text.toString())
    .setPositiveButton("Close",null).show();
 }
 void settings(){
   LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(18),dp(8),dp(18),dp(8));
   ScrollView scroll=new ScrollView(this);scroll.addView(box);
   Button defaults=new Button(this);defaults.setText("Make Aevora default browser…");
   defaults.setOnClickListener(v->{
     try{
       if(Build.VERSION.SDK_INT>=29){
         android.app.role.RoleManager rm=getSystemService(android.app.role.RoleManager.class);
         if(rm!=null && rm.isRoleAvailable(android.app.role.RoleManager.ROLE_BROWSER)&&!rm.isRoleHeld(android.app.role.RoleManager.ROLE_BROWSER)){
           startActivityForResult(rm.createRequestRoleIntent(android.app.role.RoleManager.ROLE_BROWSER),831);return;
         }
       }
       startActivity(new android.content.Intent(android.provider.Settings.ACTION_MANAGE_DEFAULT_APPS_SETTINGS));
     }catch(Exception ex){Toast.makeText(this,"Open Android Settings → Default apps",Toast.LENGTH_LONG).show();}
   });
   box.addView(defaults);
   TextView label=new TextView(this);label.setText("Homepage");box.addView(label);
   EditText home=new EditText(this);home.setSingleLine();home.setText(homepage());box.addView(home);
   Button reset=new Button(this);reset.setText("Restore DuckDuckGo");reset.setOnClickListener(v->home.setText(HOME));box.addView(reset);
   String[] keys={"startup","restoreSession","ads","ytfilter","consentHide","js","images","loginPrompts","clean"},titles={"Open homepage at launch","Restore previous saved-session page at launch instead of the homepage (private tabs are never saved)","Block ads and trackers","Block YouTube video ads (beta)","Hide common cookie consent banners (cosmetic only)","Allow JavaScript","Load images","Show autofill and save prompts","Remove tracking tags from pasted addresses"};
   CheckBox[] checks=new CheckBox[keys.length];
   for(int i=0;i<keys.length;i++){
     checks[i]=new CheckBox(this);checks[i].setText(titles[i]);checks[i].setChecked(store.getBoolean(keys[i],true));box.addView(checks[i]);
   }
   CheckBox previews=new CheckBox(this);previews.setText("Show page previews in tabs (memory only)");
   previews.setChecked(store.getBoolean("tabPreview",true));box.addView(previews);
   CheckBox loginStorage=new CheckBox(this);loginStorage.setText("Sign-in storage for GitHub, Google and Claude");
   loginStorage.setChecked(store.getBoolean("loginStorage",false));box.addView(loginStorage);
   CheckBox ai=new CheckBox(this);
   ai.setText("ChatGPT and Claude compatibility");
   ai.setChecked(store.getBoolean("aiCompat",false));box.addView(ai);
   TextView aiHint=new TextView(this);
   aiHint.setText("Sign-in storage allows local site data until the next strict-mode launch. AI compatibility allows selected service requests. Some analytics may load. Block all cookies still takes priority.");
   box.addView(aiHint);
   TextView privacy=new TextView(this);privacy.setText("Privacy & cookies");box.addView(privacy);
   RadioGroup mode=options("privacyMode","Strict","Standard","Custom");
   RadioGroup rule=options("cookieRule","Block third-party cookies","Allow all cookies","Block all cookies");
   CheckBox keep=new CheckBox(this);keep.setText("Remember logins and site data");
   keep.setChecked(keepSites());
   box.addView(mode);box.addView(rule);box.addView(keep);
   Runnable updateOptions=()->{
     boolean custom=selected(mode)==2;
     rule.setVisibility(custom?View.VISIBLE:View.GONE);
     keep.setVisibility(custom?View.VISIBLE:View.GONE);
   };
   mode.setOnCheckedChangeListener((g,id)->updateOptions.run());
   updateOptions.run();
   TextView hint=new TextView(this);hint.setText("Standard saves site data. Strict clears cookies and web storage on launch and when closing normally. Allow all applies to every site.");box.addView(hint);
   TextView zoom=new TextView(this);box.addView(zoom);
   SeekBar slider=new SeekBar(this);slider.setMax(15);box.addView(slider);
   slider.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){
     public void onProgressChanged(SeekBar s,int n,boolean user){zoom.setText("Text size  "+(50+n*10)+"%");}
     public void onStartTrackingTouch(SeekBar s){}
     public void onStopTrackingTouch(SeekBar s){}
   });
   slider.setProgress((store.getInt("zoom",100)-50)/10);zoom.setText("Text size  "+store.getInt("zoom",100)+"%");
   AlertDialog dialog=new AlertDialog.Builder(this).setTitle("Settings").setView(scroll).setPositiveButton("Save",null).setNegativeButton("Cancel",null).show();
   dialog.getButton(-1).setOnClickListener(v->{
     String h=home.getText().toString().trim();
     if(!valid(h)){home.setError("Enter a full HTTPS address");return;}
     android.content.SharedPreferences.Editor e=store.edit().putString("home",h).putInt("zoom",50+10*slider.getProgress());
     for(int i=0;i<keys.length;i++)e.putBoolean(keys[i],checks[i].isChecked());
     int choice=selected(mode);
     int policy=choice==2?selected(rule):0;
     boolean persist=choice==1 || (choice==2 && keep.isChecked() && policy!=2);
     e.putInt("privacyMode",choice).putInt("cookieRule",policy).putBoolean("rememberSites",persist);
     if(!persist)e.remove("sessionPage");
     boolean aiChanged=aiCompat!=ai.isChecked();
     e.putBoolean("aiCompat",ai.isChecked()).putBoolean("tabPreview",previews.isChecked()).putBoolean("loginStorage",loginStorage.isChecked());
     if(!previews.isChecked())ui.previews.clear();
     e.apply();applyPrefs();dialog.dismiss();
     if(aiChanged&&!aiRoot.isEmpty())web.reload();
     Toast.makeText(this,"Saved. Reload for content changes.",0).show();
   });
 }
 String protect(String value,boolean save)throws Exception{
   return protect(value,save,"aegis.pair.v1");
 }
 String protect(String value,boolean save,String alias)throws Exception{
   java.security.KeyStore ks=java.security.KeyStore.getInstance("AndroidKeyStore");ks.load(null);
   if(!ks.containsAlias(alias)&&save){
     javax.crypto.KeyGenerator gen=javax.crypto.KeyGenerator.getInstance("AES","AndroidKeyStore");
     gen.init(new android.security.keystore.KeyGenParameterSpec.Builder(alias,3)
       .setBlockModes("GCM").setEncryptionPaddings("NoPadding").setKeySize(256).build());
     gen.generateKey();
   }
   java.security.Key k=ks.getKey(alias,null);
   javax.crypto.Cipher c=javax.crypto.Cipher.getInstance("AES/GCM/NoPadding");
   if(save){
     c.init(javax.crypto.Cipher.ENCRYPT_MODE,k);
     return Base64.getEncoder().encodeToString(c.getIV())+":"+Base64.getEncoder().encodeToString(c.doFinal(Vault.utf(value)));
   }
   String[] parts=value.split(":");
   c.init(javax.crypto.Cipher.DECRYPT_MODE,k,new javax.crypto.spec.GCMParameterSpec(128,Base64.getDecoder().decode(parts[0])));
   return new String(c.doFinal(Base64.getDecoder().decode(parts[1])),"UTF-8");
 }
 void confirmPair(String code){
   try{
     Local peer=Local.from(code);
     new AlertDialog.Builder(this).setTitle("Join "+peer.server+"?")
       .setMessage("Only pair with your own desktop. Bookmarks and browser settings will merge. Changes and deletions will sync while both devices are active.")
       .setPositiveButton("Join and sync",(d,i)->{
         try{
           String secret=protect(code,true);
           store.edit().putString("pairSecret",secret).apply();
           generation++;session=peer;syncState="Paired";sync(null,null);
         }catch(Exception error){Toast.makeText(this,"Cannot store pairing key.",1).show();}
       }).setNegativeButton("Cancel",null).show();
   }catch(Exception ex){Toast.makeText(this,"Invalid Aevora pairing code",1).show();}
 }
 void localDialog(){
   if(session!=null&&!(session instanceof Local)){Toast.makeText(this,"Sign out of server sync first.",1).show();return;}
   if(syncing){Toast.makeText(this,"Sync in progress",0).show();return;}
   AlertDialog.Builder prompt=new AlertDialog.Builder(this).setTitle("Aevora • Local sync");
   if(store.contains("pairSecret")){
     prompt.setMessage(syncState+"\n"+(session==null?"Leave and pair again.":"Desktop at "+session.server+" • checks every 30 seconds while active."))
       .setNeutralButton("Leave group",(d,i)->{
         generation++;session=null;syncState="Signed out";
         store.edit().remove("pairSecret").remove("pairBase").apply();
       }).setNegativeButton("Close",null);
     if(session!=null)prompt.setPositiveButton("Sync now",(d,i)->sync(null,null));
     prompt.show();return;
   }
   EditText value=new EditText(this);value.setHint("Private code (optional)");value.setInputType(129);
   value.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
   prompt.setMessage("On your desktop open Settings → Local sync → Create sync group. Connect both devices to the same home network.")
    .setView(value).setPositiveButton("Scan QR",(d,i)->startActivityForResult(new android.content.Intent(this,Scan.class),601))
    .setNeutralButton("Use code",(d,i)->confirmPair(value.getText().toString().trim()))
    .setNegativeButton("Cancel",null).show();
 }
 Vault session;
 int generation;
 boolean syncing=false;
 String syncState="Signed out";
 final Handler timer=new Handler(Looper.getMainLooper());
 final Runnable poll=new Runnable(){
   public void run(){if(session!=null && hasWindowFocus())sync(null,session instanceof Local?"automatic":null);timer.postDelayed(this,30000);}
 };
 JSONObject snapshot()throws Exception{
   JSONObject values=new JSONObject();
   values.put("home",homepage()).put("zoom",Integer.toString(store.getInt("zoom",100)));
   for(String k:new String[]{"startup","ads","js","images"})values.put(k,Boolean.toString(store.getBoolean(k,true)));
   for(Map.Entry<String,?> e:store.getAll().entrySet())if(e.getKey().startsWith("link:"))values.put(e.getKey(),e.getValue());
   return values;
 }
 void account(){
   if(store.contains("pairSecret")){localDialog();return;}
   AlertDialog.Builder prompt=new AlertDialog.Builder(this).setTitle("Account and sync");
   if(session!=null){
     prompt.setMessage(session.user+"\n"+session.server+"\n"+syncState+"\nSync runs every 30 seconds while active.")
       .setPositiveButton("Sync now",(d,i)->sync(null,null)).setNegativeButton("Close",null)
       .setNeutralButton("Sign out",(d,i)->{session=null;generation++;syncState="Signed out";Toast.makeText(this,"Local data kept",0).show();}).show();return;
   }
   if(syncing){Toast.makeText(this,"Sync in progress",0).show();return;}
   LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);box.setPadding(dp(20),dp(8),dp(20),dp(8));
   ScrollView scroll=new ScrollView(this);scroll.addView(box);
   TextView info=new TextView(this);info.setText(syncState+"\nMerge this device’s bookmarks and settings with your account. Local data remains after sign-out. Sign in again after restarting. No password recovery.");box.addView(info);
   EditText[] f=new EditText[4];
   String[] hints={"HTTPS server address","Username","Passphrase (14+ characters)","Invitation code for new accounts"};
   for(int n=0;n<4;n++){
     f[n]=new EditText(this);f[n].setHint(hints[n]);f[n].setSingleLine();
     f[n].setInputType(n>=2?129:17);box.addView(f[n]);
   }
   f[0].setText(store.getString("syncOrigin",""));f[1].setText(store.getString("syncUser",""));
   prompt.setView(scroll).setPositiveButton("Sign in",(d,i)->sync(f,null))
    .setNeutralButton("Create account",(d,i)->sync(f,f[3].getText().toString().trim())).setNegativeButton("Cancel",null).show();
 }
 void sync(EditText[] fields,String invite){
   if(syncing)return;
   final String[] args=new String[3];
   if(fields!=null)for(int i=0;i<3;i++)args[i]=fields[i].getText().toString();
   final JSONObject local;
   try{local=snapshot();}catch(Exception ex){return;}
   final int start=generation;
   final Vault current=session;
   final boolean localNotice=current instanceof Local && !"automatic".equals(invite);
   final String invitation=current instanceof Local?null:invite;
   syncing=true;syncState="Syncing…";
   if(fields!=null||current instanceof Local && localNotice)Toast.makeText(this,syncState,0).show();
   new Thread(()->{
     try{
       Vault s=fields==null?current:new Vault(args[0].trim().toLowerCase(Locale.ROOT).replaceAll("/+$",""),args[1],args[2]);
       JSONObject base=null;
       if(s instanceof Local){if(store.contains("pairBase"))base=s.decrypt(store.getString("pairBase",""));}
       else if(invitation==null && s.server.equals(store.getString("syncOrigin","")) && s.user.equals(store.getString("syncUser","")) && store.contains("syncBase"))
         base=s.decrypt(store.getString("syncBase",""));
       JSONObject remote=s.exchange(local,base,invitation);
       String encoded=s.encrypt(remote);
       runOnUiThread(()->{
         syncing=false;
         if(start!=generation||isDestroyed()||isFinishing())return;
         try{
           JSONObject now=snapshot();
           JSONObject merged=Vault.combine(now,local,remote);
           android.content.SharedPreferences.Editor edit=store.edit();
           for(String k:store.getAll().keySet())if(k.startsWith("link:")&&!merged.has(k))edit.remove(k).remove("place:"+k.substring(5));
           Iterator<String> keys=merged.keys();
           while(keys.hasNext()){
             String k=keys.next(),v=merged.getString(k);
             if(k.startsWith("link:")&&safe(Uri.parse(k.substring(5))))edit.putString(k,v);
             else if(k.equals("home")&&valid(v))edit.putString(k,v);
             else if(k.equals("zoom"))edit.putInt(k,Math.max(50,Math.min(200,Integer.parseInt(v))));
             else if(Arrays.asList("ads","images","startup","js").contains(k))edit.putBoolean(k,Boolean.parseBoolean(v));
           }
           if(s instanceof Local)edit.putString("pairBase",encoded).apply();
           else edit.putString("syncOrigin",s.server).putString("syncUser",s.user).putString("syncBase",encoded).apply();
           session=s;applyPrefs();refreshBooks();syncState="Synced "+java.text.DateFormat.getTimeInstance().format(new Date());
           if(fields!=null||current instanceof Local && localNotice)Toast.makeText(this,syncState,0).show();
         }catch(Exception ex){syncState="Could not apply synced preferences";}
       });
     }catch(Exception ex){
       runOnUiThread(()->{syncing=false;if(start!=generation||isDestroyed())return;
         syncState=ex instanceof Vault.Failure?ex.getMessage():current instanceof Local?"Waiting for desktop. Check Wi-Fi, pairing address and firewall.":"Sync failed. Check server, connection and passphrase.";
         if(fields!=null||current instanceof Local && localNotice)Toast.makeText(this,syncState,1).show();});
     }
   }).start();
 }
 LinearLayout loginRow;
 String loginCode="",shownSite="";
 int loginEpoch;
 boolean hidePrompt;
 void quick(boolean save){
   if(passwords!=null||shownSite.isEmpty()||!shownSite.equals(PasswordData.site(web.getUrl())))return;
   if(passwords==null)passwords=new Passwords(this);
   passwords.quickMode=save?2:1;
   passwords.start(null);
 }
 final Runnable loginCheck=new Runnable(){
   public void run(){
     if(isFinishing()||isDestroyed()||web==null||loginCode.isEmpty())return;
     timer.postDelayed(this,1500);
     if(passwords!=null||!hasWindowFocus())return;
     String site=PasswordData.site(web.getUrl());
     if(!ready||hidePrompt||site.isEmpty()||!store.getBoolean("loginPrompts",true)||!web.getSettings().getJavaScriptEnabled()){
       loginRow.setVisibility(View.GONE);return;
     }
     int epoch=loginEpoch;
     web.evaluateJavascript("("+loginCode+")("+JSONObject.quote(site)+",null,null,'probe')",value->{
       if(isFinishing()||isDestroyed()||hidePrompt||epoch!=loginEpoch||!site.equals(PasswordData.site(web.getUrl())))return;
       shownSite=site;
       loginRow.setVisibility("true".equals(value)?View.VISIBLE:View.GONE);
     });
   }
 };
 @Override protected void onResume(){
   super.onResume();
   Passwords.onActivityResume(this);
   if(passwords!=null)passwords.checkExpiry();
   timer.removeCallbacks(loginCheck);timer.postDelayed(loginCheck,900);
 }

 final ArrayList<WebView> tabs=new ArrayList<>();
 FrameLayout panel;
 Button tabButton;
 String hostOf(String url){
   if(url==null)return "";
   Uri u=Uri.parse(url);
   return safe(u)?u.getHost().toLowerCase(Locale.ROOT):"";
 }
 void updateTabs(){
   tabButton.setText(String.valueOf(tabs.size()));
   tabButton.setContentDescription("Tabs, "+tabs.size()+" open. Hold for new tab");
 }
 BrowserUI ui;
 void showTabs(){if(ready&&!clearing)ui.switcher();}
 void savedSite(){
   String site=AiSites.host(web.getUrl());
   if(site.isEmpty()||privacyChoice("cookieRule")==2){
     Toast.makeText(this,"An HTTPS site and permission to use cookies are required.",1).show();return;
   }
   new AlertDialog.Builder(this).setTitle("Remember "+site+"?")
   .setMessage("Open this homepage in a separate saved browser. Sign in there. Trusted sites share a profile on disk. Only this host opens in the saved view. Cross-site logins may require another browser.")
   .setNegativeButton("Cancel",null).setPositiveButton("Open saved site",(d,i)->{
    startActivity(new android.content.Intent(this,Trusted.class).putExtra("origin","https://"+site+"/")
      .putExtra("js",store.getBoolean("js",true)).putExtra("images",store.getBoolean("images",true)));
   }).show();
 }
 void googleLogin(){
   String h=AiSites.host(web.getUrl());
   String site=h.equals("claude.ai")||h.equals("www.claude.ai")?"https://claude.ai/login":
     h.isEmpty()||h.equals("accounts.google.com")?"https://accounts.google.com/":"https://"+h+"/";
   new AlertDialog.Builder(this).setTitle("Sign in with Google")
    .setMessage("Google may hide sign-in inside Android WebView. Choose a browser, then select Continue with Google on the site. You will stay signed in there, outside Aevora. To stay here, try email sign-in instead.")
    .setPositiveButton("Open "+AiSites.host(site),(d,i)->handoff(site))
    .setNeutralButton("Claude login",(d,i)->handoff("https://claude.ai/login"))
    .setNegativeButton("Cancel",null).show();
 }
 void handoff(String site){
    android.content.Intent open=new android.content.Intent(android.content.Intent.ACTION_VIEW,Uri.parse(site));
    open.addCategory(android.content.Intent.CATEGORY_BROWSABLE);
    android.content.Intent chooser=android.content.Intent.createChooser(open,"Choose a browser for Google sign-in");
    chooser.putExtra(android.content.Intent.EXTRA_EXCLUDE_COMPONENTS,new android.content.ComponentName[]{getComponentName()});
    try{startActivity(chooser);}catch(android.content.ActivityNotFoundException e){Toast.makeText(this,"No other browser found",1).show();}
 }
 void externalSite(){
   String host=hostOf(web.getUrl());
   if(host.equals("accounts.google.com")||host.isEmpty()){
     Toast.makeText(this,"Return to the original site and try again.",1).show();return;
   }
   String origin="https://"+host+"/";
   new AlertDialog.Builder(this).setTitle("Open "+host+" elsewhere?")
   .setMessage("Only the site homepage will be sent. Sign in and continue in the other browser. Its cookies stay there.")
   .setNegativeButton("Cancel",null).setPositiveButton("Choose browser",(d,i)->{
     android.content.Intent open=new android.content.Intent(android.content.Intent.ACTION_VIEW,Uri.parse(origin));
     open.addCategory(android.content.Intent.CATEGORY_BROWSABLE);
     android.content.Intent chooser=android.content.Intent.createChooser(open,"Choose another browser");
     chooser.putExtra(android.content.Intent.EXTRA_EXCLUDE_COMPONENTS,new android.content.ComponentName[]{getComponentName()});
     try{startActivity(chooser);}catch(android.content.ActivityNotFoundException e){Toast.makeText(this,"No other browser found",1).show();}
   }).show();
 }
 void selectTab(WebView next){
   if(!tabs.contains(next)||web==next)return;
   ui.capture(web);leaveVideo();closeFind();
   web.evaluateJavascript("document.querySelectorAll('video,audio').forEach(v=>v.pause())",null);
   web.onPause();web.setVisibility(View.GONE);
   web=next;loginEpoch++;hidePrompt=false;shownSite="";loginRow.setVisibility(View.GONE);
   currentHost=hostOf(web.getUrl());siteStorage(web.getUrl());
   displayAddress(web.getUrl()==null?"":web.getUrl());
   bar.clearFocus();web.setVisibility(View.VISIBLE);web.onResume();web.requestFocus();
   updateTabs();
 }
 WebView newTab(String url){
   if(!ready||clearing||isDestroyed()||isFinishing())return null;
   if(tabs.size()>=12){Toast.makeText(this,"Close a tab first (12 open)",Toast.LENGTH_SHORT).show();return null;}
   WebView next=createTab();
   selectTab(next);
   if(url!=null)next.loadUrl(url);
   return next;
 }
 void disposeTab(WebView w){
   ui.previews.remove(w);tabs.remove(w);panel.removeView(w);
   w.stopLoading();w.setWebChromeClient(null);w.setWebViewClient(new WebViewClient());w.destroy();
 }
 void closeTab(WebView w){
   if(!tabs.contains(w))return;
   if(tabs.size()==1){if(newTab(homepage())==null)return;}
   if(web==w)selectTab(tabs.get(Math.max(0,tabs.indexOf(w)-1)));
   disposeTab(w);updateTabs();
 }
 void printFilter(WebView w,String url){
   if(w==null)return;
   String js="(function(){try{if(window.top!==window||window.__aevoraPrintHook)return;window.__aevoraPrintHook=true;var old=window.print;window.print=function(){try{if(window.AevoraPrint&&window.AevoraPrint.request)window.AevoraPrint.request();}catch(e){try{old.apply(window,arguments);}catch(x){}}};}catch(e){}})()";
   w.evaluateJavascript(js,null);
 }
 void requestPrint(){
   if(isFinishing()||isDestroyed()||web==null)return;
   long now=System.currentTimeMillis();
   if(now-lastPrintRequest<1500)return;
   lastPrintRequest=now;
   printPage();
 }
 void printPage(){
   if(isFinishing()||isDestroyed()||web==null)return;
   String title=web.getTitle();
   if(title==null||title.trim().isEmpty())title="Aevora page";
   title=title.trim();
   if(title.length()>80)title=title.substring(0,80);
   try{
     android.print.PrintManager pm=(android.print.PrintManager)getSystemService(PRINT_SERVICE);
     if(pm==null){Toast.makeText(this,"Printing is unavailable on this device",0).show();return;}
     android.print.PrintDocumentAdapter adapter=web.createPrintDocumentAdapter(title);
     pm.print(title,adapter,null);
   }catch(Exception error){
     Toast.makeText(this,"Could not start printing",1).show();
   }
 }
 void configureStorage(WebView view,String url){
   boolean allow=storageAllowed(url);
   view.getSettings().setDomStorageEnabled(allow);
 }
 void configureTab(WebView view){
   CookieManager.getInstance().setAcceptThirdPartyCookies(view,allowThirdParty(view));
   configureStorage(view,view.getUrl());
   view.getSettings().setJavaScriptEnabled(store.getBoolean("js",true));
   view.getSettings().setLoadsImagesAutomatically(store.getBoolean("images",true));
   view.getSettings().setTextZoom(store.getInt("zoom",100));
 }
 WebView createTab(){
   final WebView tab=new WebView(this);
   tab.setFindListener((index,total,done)->{
     if(tab==web&&done&&term.length()>0)findCount.setText((total==0?0:index+1)+"/"+total);
   });
   
   tab.setBackgroundColor(0xff162c38);
   WebSettings prefs=tab.getSettings();
   prefs.setJavaScriptEnabled(true);prefs.setDomStorageEnabled(false);
   prefs.setCacheMode(WebSettings.LOAD_NO_CACHE);
   prefs.setGeolocationEnabled(false);
   prefs.setSaveFormData(false);
   tab.addJavascriptInterface(new Object(){
     @JavascriptInterface public void request(){ runOnUiThread(Main.this::requestPrint); }
   },"AevoraPrint");
   tab.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
   bar.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
   bar.setImeOptions(EditorInfo.IME_ACTION_GO | EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
   tab.setWebChromeClient(new WebChromeClient(){
     public boolean onCreateWindow(WebView source,boolean dialog,boolean gesture,Message result){
       if(!gesture||passwords!=null||source!=web||fullView!=null||!(result.obj instanceof WebView.WebViewTransport))return false;
       WebView child=newTab(null);
       if(child==null)return false;
       ((WebView.WebViewTransport)result.obj).setWebView(child);
       result.sendToTarget();
       return true;
     }
     public void onCloseWindow(WebView child){
       if(tabs.size()>1&&tabs.contains(child))closeTab(child);
     }
     public void onShowCustomView(View view,CustomViewCallback cb){
       if(tab!=web||fullView!=null){cb.onCustomViewHidden();return;}
       fullView=view;fullCallback=cb;
       view.setBackgroundColor(0xff000000);
       addContentView(view,new ViewGroup.LayoutParams(-1,-1));
     }
     public void onHideCustomView(){if(tab==web)leaveVideo();}
     public void onReceivedIcon(WebView view,android.graphics.Bitmap icon){
       String url=view.getUrl();if(icon==null||url==null||icon.isRecycled())return;
       String host=Uri.parse(url).getHost();
       if(host!=null)icons.put(host,android.graphics.Bitmap.createScaledBitmap(icon,64,64,true));
     }
     public void onPermissionRequest(PermissionRequest request){request.deny();}
     public void onGeolocationPermissionsShowPrompt(String origin,GeolocationPermissions.Callback cb){cb.invoke(origin,false,false);}
   });
   prefs.setAllowFileAccess(false);prefs.setAllowContentAccess(false);
   prefs.setSafeBrowsingEnabled(true);prefs.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
   prefs.setSupportMultipleWindows(true);
   CookieManager.getInstance().setAcceptThirdPartyCookies(tab,false);
   tab.setWebViewClient(new WebViewClient(){
     volatile String owner="",rootSite="";
     public void onPageCommitVisible(WebView w,String url){videoFilter(w,url);consentFilter(w,url);printFilter(w,url);}
     public void onPageFinished(WebView w,String url){videoFilter(w,url);consentFilter(w,url);printFilter(w,url);}
     public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest req){return !safe(req.getUrl());}
     public void onPageStarted(WebView w,String url,android.graphics.Bitmap icon){
       if(!tabs.contains(w))return;
       ui.previews.remove(w);owner=hostOf(url);rootSite=AiSites.root(url);
       configureStorage(w,url);
       if(w!=web){videoFilter(w,url);consentFilter(w,url);return;}
       closeFind();currentHost=safe(Uri.parse(url))?Uri.parse(url).getHost().toLowerCase(Locale.ROOT):"";siteStorage(url);loginEpoch++;hidePrompt=false;shownSite="";loginRow.setVisibility(View.GONE);videoFilter(w,url);consentFilter(w,url);displayAddress(url);}
     public void doUpdateVisitedHistory(WebView w,String url,boolean reload){if(w==web)displayAddress(url);}
     public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest req){
       Uri uri=req.getUrl();String h=uri.getHost();
       String target=uri.toString();
       // Narrow verification compatibility: known CAPTCHA and Cloudflare
       // challenge endpoints are not blocked. When a page actually loads a
       // verification provider, give that tab temporary DOM storage and
       // third-party cookie state so the challenge can finish. Block all
       // cookies still wins and nothing is persisted.
       if(!req.isForMainFrame() && privacyChoice("cookieRule")!=2 &&
          (AiSites.verificationHost(target) || AiSites.verificationPath(target))){
         w.post(()->{if(!w.getSettings().getDomStorageEnabled())w.getSettings().setDomStorageEnabled(true);
           CookieManager.getInstance().setAcceptThirdPartyCookies(w,true);});
         return null;
       }
       if(!block || h==null || !"https".equalsIgnoreCase(uri.getScheme()))return null;
       if(!req.isForMainFrame() && !owner.isEmpty() && store.getBoolean("shieldOff:"+owner,false))return null;
       if(!req.isForMainFrame()&&AiSites.loginAsset(owner,uri.toString()))return null;
       if(aiCompat&&!req.isForMainFrame()&&!rootSite.isEmpty()&&AiSites.allow(rootSite,uri.toString()))return null;
       h=h.toLowerCase(Locale.ROOT);
       String path=uri.getPath();
       if(youtube&&youtubeHost(h)&&path!=null&&(path.startsWith("/pagead/")||path.startsWith("/api/stats/ads/")||path.startsWith("/youtubei/v1/player/ad_break"))){
          hits.incrementAndGet();count.post(()->count.setText("  "+hits.get()+" blocked"));
          return new WebResourceResponse("text/plain","UTF-8",new ByteArrayInputStream(new byte[0]));
       }
       boolean extra=!req.isForMainFrame()&&Tracker.block(owner,h);
       while(!h.isEmpty()){
         if(hosts.contains(h)||extra){
           hits.incrementAndGet();count.post(()->count.setText("  "+hits.get()+" blocked"));
           return new WebResourceResponse("text/plain","UTF-8",new ByteArrayInputStream(new byte[0]));
         }
         int i=h.indexOf('.');if(i<0)break;h=h.substring(i+1);
       }return null;
     }
   });

   tab.setDownloadListener((url,agent,disposition,mime,length)->startDownload(url,agent,disposition,mime));
   tab.setOnLongClickListener(v->{
     WebView.HitTestResult hit=tab.getHitTestResult();
     if(hit==null||tab!=web||hit.getType()!=WebView.HitTestResult.SRC_ANCHOR_TYPE)return false;
     String url=hit.getExtra();
     if(hostOf(url).isEmpty())return false;
     new AlertDialog.Builder(this).setTitle(hostOf(url)).setItems(new String[]{"Open in new tab","Copy link"},(d,i)->{
       if(i==0)newTab(url);
       else getSystemService(android.content.ClipboardManager.class).setPrimaryClip(android.content.ClipData.newPlainText("Link",url));
     }).show();
     return true;
   });
   configureTab(tab);
   tabs.add(tabs.indexOf(web)+1,tab);panel.addView(tab,-1,-1);
   return tab;
 }
 WebView web;
 boolean ready=false;
 boolean selectNextTap=true;
 void displayAddress(String url){
   bar.setText(url);
   bar.setSelection(0);
   selectNextTap=true;
 }
 EditText bar;
 TextView count;
 HashSet<String> hosts=new HashSet<>();
 AtomicInteger hits=new AtomicInteger();
 int dp(int x){return Math.round(x*getResources().getDisplayMetrics().density);}
 Button button(LinearLayout parent,String text,View.OnClickListener action){
   Button b=new Button(this); b.setText(text); b.setOnClickListener(action);
   b.setPadding(0,0,0,0); parent.addView(b,dp(48),dp(48)); return b;
 }
 boolean safe(Uri u){return "https".equalsIgnoreCase(u.getScheme()) && u.getHost()!=null && u.getUserInfo()==null;}
 void newPipe(){
   String typed=VideoLink.clean(bar.getText().toString()),current=VideoLink.clean(web.getUrl());
   EditText field=new EditText(this);field.setSingleLine();field.setInputType(17);field.setHint("YouTube link");
   field.setText(typed!=null?typed:current==null?"":current);
   AlertDialog d=new AlertDialog.Builder(this).setTitle("Open in NewPipe").setMessage("Send this video link to the installed NewPipe app. Aevora does not send cookies or login details.")
     .setView(field).setPositiveButton("Open",null).setNegativeButton("Cancel",null).show();
   d.getButton(-1).setOnClickListener(v->{
     String url=VideoLink.clean(field.getText().toString());
     if(url==null){field.setError("Enter a YouTube video link");return;}
     try{
       android.content.Intent open=new android.content.Intent(android.content.Intent.ACTION_VIEW,Uri.parse(url)).setPackage("org.schabi.newpipe");
       startActivity(open);
       if(url.equals(current))web.evaluateJavascript("document.querySelectorAll('video').forEach(v=>v.pause())",null);
       d.dismiss();
     }catch(android.content.ActivityNotFoundException|SecurityException ex){
       Toast.makeText(this,"Install NewPipe first, or play in Aevora.",1).show();
     }
   });
 }
 volatile String currentHost="";
 String pendingLink;
 View fullView;
 WebChromeClient.CustomViewCallback fullCallback;
 void leaveVideo(){
   if(fullView==null)return;
   ((ViewGroup)fullView.getParent()).removeView(fullView);
   fullView=null;
   WebChromeClient.CustomViewCallback cb=fullCallback;
   fullCallback=null;
   if(cb!=null)cb.onCustomViewHidden();
 }
 LinearLayout findRow;
 EditText term;
 TextView findCount;
 void initFind(LinearLayout root){
   findRow=new LinearLayout(this);
   term=new EditText(this);
   term.setSingleLine();
   term.setHint("Find on page");
   term.setImeOptions(EditorInfo.IME_ACTION_SEARCH|EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
   term.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
   findRow.addView(term,new LinearLayout.LayoutParams(0,dp(48),1));
   findCount=new TextView(this);findRow.addView(findCount);
   button(findRow,"↑",v->web.findNext(false)).setContentDescription("Previous match");
   button(findRow,"↓",v->web.findNext(true)).setContentDescription("Next match");
   button(findRow,"×",v->closeFind()).setContentDescription("Close search");
   term.setOnEditorActionListener((v,id,e)->{web.findNext(true);return true;});
   term.addTextChangedListener(new android.text.TextWatcher(){
     public void beforeTextChanged(CharSequence s,int start,int count,int after){}
     public void onTextChanged(CharSequence s,int start,int before,int count){}
     public void afterTextChanged(android.text.Editable value){
       if(value.length()==0){web.clearMatches();findCount.setText("");}
       else web.findAllAsync(value.toString());
     }
   });
   findRow.setVisibility(View.GONE);root.addView(findRow);
 }
 void openFind(){
   findRow.setVisibility(View.VISIBLE);
   term.requestFocus();term.selectAll();
   term.post(()->((InputMethodManager)getSystemService(INPUT_METHOD_SERVICE)).showSoftInput(term,InputMethodManager.SHOW_IMPLICIT));
 }
 void closeFind(){
   if(findRow==null||findRow.getVisibility()!=View.VISIBLE)return;
   findRow.setVisibility(View.GONE);
   term.setText("");
   ((InputMethodManager)getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(term.getWindowToken(),0);
   web.requestFocus();
 }
 void savedRules(){
   ArrayList<String> list=new ArrayList<>();
   for(String k:store.getAll().keySet())if(k.startsWith("shieldOff:")&&store.getBoolean(k,false))list.add(k.substring(10));
   Collections.sort(list);
   if(list.isEmpty()){Toast.makeText(this,"No saved Shield exceptions",Toast.LENGTH_SHORT).show();return;}
   new AlertDialog.Builder(this).setTitle("Tap to restore protection")
     .setItems(list.toArray(new String[0]),(dlg,index)->{
         String host=list.get(index);
         store.edit().remove("shieldOff:"+host).apply();
         if(host.equals(currentHost))web.reload();
     }).setNegativeButton("Close",null).show();
 }
 void shield(){
   String host=currentHost;
   if(host.isEmpty())return;
   String key="shieldOff:"+host,vkey="verifySite:"+host;
   boolean off=store.getBoolean(key,false),verify=store.getBoolean(vkey,false);
   String[] items={off?"Enable protection":"Pause protection for this site",
     verify?"Turn off CAPTCHA/Cloudflare verification compatibility":"Allow CAPTCHA/Cloudflare verification compatibility on this site"};
   new AlertDialog.Builder(this).setTitle("Aevora Shield")
    .setMessage(host+"\n"+hits.get()+" requests blocked this session. These settings apply to this hostname.")
    .setItems(items,(d,which)->{
        if(!host.equals(currentHost))return;
        store.edit().putBoolean(which==0?key:vkey,!(which==0?off:verify)).apply();
        web.reload();
    }).setNegativeButton("Cancel",null).show();
 }
 String cleaned(String raw){
   if(!store.getBoolean("clean",true))return raw;
   Uri u=Uri.parse(raw);
   String query=u.getEncodedQuery();
   if(query==null)return raw;
   ArrayList<String> keep=new ArrayList<>();
   for(String piece:query.split("&",-1)){
      String k=Uri.decode(piece.split("=",2)[0]).toLowerCase(Locale.ROOT);
      if(k.matches("state|code|sig|token|signature|access_token|expires|redirect_uri|id_token|x-amz-.*"))return raw;
      if(!k.matches("utm_.*|gclid|fbclid|msclkid|dclid|mc_eid|mc_cid|igshid|twclid"))keep.add(piece);
   }
   return u.buildUpon().encodedQuery(keep.isEmpty()?null:android.text.TextUtils.join("&",keep)).build().toString();
 }
 String incoming(android.content.Intent intent){
   if(intent==null || !android.content.Intent.ACTION_VIEW.equals(intent.getAction()))return null;
   String s=intent.getDataString();
   if(s==null || s.length()>16384 || s.contains("\\"))return null;
   s=s.replaceFirst("(?i)^http://","https://");
   return recoverable(s)==null?null:cleaned(s);
 }
 protected void onNewIntent(android.content.Intent intent){
   super.onNewIntent(intent);
   String link=incoming(intent);
   if(link==null)return;
   leaveVideo();
   if(ready)web.loadUrl(link);else pendingLink=link;
 }
 void go(){
   if(!ready)return;
   String s=bar.getText().toString().trim();
   if(s.isEmpty())return;
   if(s.matches("(?i)^https?://.*"))s=s.replaceFirst("(?i)^http://","https://");
   else if(s.matches("^[a-zA-Z][a-zA-Z0-9+.-]*:.*")){bar.setError("HTTPS only");return;}
   else if(s.contains(".") && !s.contains(" "))s="https://"+s;
   else s="https://duckduckgo.com/?q="+Uri.encode(s);
   if(!safe(Uri.parse(s)) || s.contains("\\") || s.contains(" ")){bar.setError("Invalid address");return;}
   ((InputMethodManager)getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(bar.getWindowToken(),0);
   web.requestFocus(); web.loadUrl(cleaned(s));
 }
 boolean clearing;
 static String recoverable(String url){
   if(url==null || url.length()>8192)return null;
   try{
     java.net.URI parsed=new java.net.URI(url);
     if("https".equalsIgnoreCase(parsed.getScheme()) && parsed.getHost()!=null && parsed.getRawUserInfo()==null)return url;
   }catch(java.net.URISyntaxException ignored){}
   return null;
 }
 protected void onSaveInstanceState(Bundle out){
   super.onSaveInstanceState(out);
   if(!clearing && !isFinishing() && web!=null && keepSites()){
     String page=recoverable(web.getUrl());
     if(page!=null)out.putString("resumePage",page);
   }
 }
 String startupPage(Bundle state){
   String page=state==null?null:(keepSites()?recoverable(state.getString("resumePage")):null);
   if(pendingLink!=null)page=pendingLink;
   else if(page==null && state==null && incoming(getIntent())!=null)page=incoming(getIntent());
   if(page==null && state==null && store.getBoolean("restoreSession",false) && keepSites()){
     String saved=recoverable(store.getString("sessionPage",""));
     if(saved!=null)page=saved;
   }
   pendingLink=null;
   return page;
 }
 public void onCreate(Bundle state){
   super.onCreate(state);store=getSharedPreferences("aegis",MODE_PRIVATE);
   Release.check(this,false);
   getWindow().setFlags(WindowManager.LayoutParams.FLAG_SECURE,WindowManager.LayoutParams.FLAG_SECURE);
   try(BufferedReader r=new BufferedReader(new InputStreamReader(getAssets().open("domains")))){
     String line;while((line=r.readLine())!=null)hosts.add(line);
   }catch(IOException ex){finish();return;}
   LinearLayout root=new LinearLayout(this);root.setOrientation(LinearLayout.VERTICAL);
   ui=new BrowserUI(this);root.setBackgroundColor(BrowserUI.INK);
   root.setOnApplyWindowInsetsListener((v,i)->{
     v.setPadding(i.getSystemWindowInsetLeft(),i.getSystemWindowInsetTop(),i.getSystemWindowInsetRight(),i.getSystemWindowInsetBottom());return i;});
   LinearLayout top=new LinearLayout(this);root.addView(top);
   ui.address(top);
   bar=new EditText(this){
     boolean selectTap;
     float startX,startY;
     final int slop=ViewConfiguration.get(getContext()).getScaledTouchSlop();
     @Override public boolean onTouchEvent(MotionEvent event){
       int action=event.getActionMasked();
       if(action==MotionEvent.ACTION_DOWN){
         selectTap=selectNextTap || !hasFocus();
         startX=event.getX();
         startY=event.getY();
       }
       if(action==MotionEvent.ACTION_CANCEL || event.getPointerCount()>1 ||
           Math.abs(event.getX()-startX)>slop || Math.abs(event.getY()-startY)>slop ||
           event.getEventTime()-event.getDownTime()>=ViewConfiguration.getLongPressTimeout()){
         selectTap=false;
       }
       boolean handled=super.onTouchEvent(event);
       if(action==MotionEvent.ACTION_UP && handled && hasFocus()){
         if(selectTap)selectAll();
         selectNextTap=false;
       }
       return handled;
     }
   };
   bar.setOnFocusChangeListener((v,focused)->{if(!focused)selectNextTap=true;});
   bar.setSingleLine();bar.setTextSize(15);bar.setHint("Search or HTTPS");
   bar.setSelectAllOnFocus(true);bar.setInputType(17);bar.setImeOptions(EditorInfo.IME_ACTION_GO);
   bar.setOnEditorActionListener((v,id,event)->{go();return true;});
   top.addView(bar,new LinearLayout.LayoutParams(0,dp(52),1));
   ui.finishBar(top);
   initFind(root);
   tabButton=ui.icon("tabs","Tabs",v->showTabs());
   tabButton.setOnLongClickListener(v->{newTab(homepage());return true;});
   panel=new FrameLayout(this);
   root.addView(panel,new LinearLayout.LayoutParams(-1,0,1));
   web=createTab();
   updateTabs();
   web.clearCache(true);
   if(!keepSites())WebStorage.getInstance().deleteAllData();
   bar.setEnabled(false);
   
   loginRow=new LinearLayout(this);root.addView(loginRow);loginRow.setVisibility(View.GONE);
   Button fillBtn=button(loginRow,"Autofill",v->quick(false));
   Button saveBtn=button(loginRow,"Save login",v->quick(true));
   for(Button b:new Button[]{fillBtn,saveBtn})b.setLayoutParams(new LinearLayout.LayoutParams(0,dp(48),1));
   button(loginRow,"×",v->{hidePrompt=true;loginRow.setVisibility(View.GONE);}).setContentDescription("Dismiss");
   try(BufferedReader input=new BufferedReader(new InputStreamReader(getAssets().open("fill.js"),"UTF-8"))){
     StringBuilder code=new StringBuilder();String l;
     while((l=input.readLine())!=null)code.append(l).append('\n');
     loginCode=code.toString();
   }catch(IOException ignored){}
   LinearLayout bottom=new LinearLayout(this);
   root.addView(bottom);bottom.setGravity(Gravity.CENTER_VERTICAL);
   count=new TextView(this);
   ui.bottom(bottom,v->new AlertDialog.Builder(this).setTitle("Aevora")
     .setItems(new String[]{"Sign in with Google…","Trusted site • remember login","New tab","Tabs","Bookmarks","Settings","Privacy and site data","About Aevora","Local sync","Server account and sync","Open in NewPipe","Passwords","Find on page","Saved Shield rules","Quick access","Save bookmark","Forward","Back","Open site in another browser","Print"},(dlg,index)->{
       if(index==0){googleLogin();return;}if(index==1){savedSite();return;}index-=2;
       if(index==13){saveLink(web.getUrl(),web.getTitle());return;}
       if(index==14){if(web.canGoForward())web.goForward();return;}
       if(index==15){onBackPressed();return;}
       if(index==16){externalSite();return;}
       if(index==0){newTab(homepage());return;}if(index==1){showTabs();return;}index-=2;
       if(index==0)bookmarks();
       else if(index==1)settings();
       else if(index==3)about();
       else if(index==4)localDialog();
       else if(index==5)account();
       else if(index==6)newPipe();
       else if(index==7)openPasswords(null);
       else if(index==8)openFind();
       else if(index==9)savedRules();
       else if(index==10)quickAccess();
       else if(index==15)printPage();
       else if(index==2) new AlertDialog.Builder(this).setTitle("Privacy and site data")
    .setMessage("Up to 12 tabs • HTTPS only. Android may keep the current HTTPS address with this task for recovery. Standard remembers logins. Strict clears cookies at launch and disables DOM storage. Custom controls are in Settings. Use Clear site data before leaving. Some site data may remain on disk. Uses domain rules derived from EasyList and EasyPrivacy (easylist.to), CC BY-SA 3.0, creativecommons.org/licenses/by-sa/3.0/. Filter updates require a new build.")
     .setNegativeButton("Close",null).setPositiveButton("Settings",(d,n)->settings())
    .setNeutralButton("Clear site data",(d,n)->new AlertDialog.Builder(this)
     .setTitle("Clear site data?").setMessage("This signs you out of websites and closes the current page. Bookmarks are kept.")
     .setNegativeButton("Cancel",null).setPositiveButton("Clear",(confirm,which)->{
       if(clearing || isFinishing() || isDestroyed())return;
       clearing=true;for(WebView t:new ArrayList<>(tabs))if(t!=web)disposeTab(t);web.stopLoading();web.clearCache(true);web.clearHistory();WebStorage.getInstance().deleteAllData();
       CookieManager.getInstance().removeAllCookies(done->{
         if(!isFinishing() && !isDestroyed())recreate();
       });
    }).show()).show();
     }).show());
   applyPrefs();
   try(BufferedReader r=new BufferedReader(new InputStreamReader(getAssets().open("youtube.js"),"UTF-8"))){
     StringBuilder script=new StringBuilder();String line;
     while((line=r.readLine())!=null)script.append(line).append('\n');
     filterScript=script.toString();
   }catch(IOException ex){youtube=false;}
   try(BufferedReader r=new BufferedReader(new InputStreamReader(getAssets().open("consent.js"),"UTF-8"))){
     StringBuilder script=new StringBuilder();String line;
     while((line=r.readLine())!=null)script.append(line).append('\n');
     consentScript=script.toString();
   }catch(IOException ignored){}
   FrameLayout frame=new FrameLayout(this);
   browser=root;frame.addView(browser,-1,-1);
   manager=new Bookmarks(this);manager.setVisibility(View.GONE);frame.addView(manager,-1,-1);
   setContentView(frame);
   if(store.contains("pairSecret")){
     try{session=Local.from(protect(store.getString("pairSecret",""),false));syncState="Waiting to sync";}
     catch(Exception ex){syncState="Pairing key unavailable";}
   }
   timer.postDelayed(poll,2000);
   migrateStartupHome();
   Runnable begin=()->{
     if(isFinishing()||isDestroyed())return;
     ready=true;bar.setEnabled(true);
     String page=startupPage(state);
     if(page!=null)web.loadUrl(page);
     else if(store.getBoolean("startup",true))loadHome();
   };
   if(keepSites())begin.run();
   else CookieManager.getInstance().removeAllCookies(done->begin.run());
 }
 public void onBackPressed(){if(findRow!=null&&findRow.getVisibility()==View.VISIBLE){closeFind();return;}if(fullView!=null){leaveVideo();return;}if(manager!=null&&manager.getVisibility()==View.VISIBLE)manager.back();else if(web.canGoBack())web.goBack();else if(tabs.size()>1)closeTab(web);else super.onBackPressed();}
 protected void onDestroy(){
   timer.removeCallbacks(loginCheck);timer.removeCallbacks(poll);generation++;session=null;
   if(web==null){super.onDestroy();return;}
   web.stopLoading();
   if(isFinishing() && !keepSites()){
     web.clearCache(true);
     WebStorage.getInstance().deleteAllData();
     CookieManager.getInstance().removeAllCookies(null);
   }
   for(WebView t:new ArrayList<>(tabs))disposeTab(t);super.onDestroy();
 }
}
