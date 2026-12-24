package org.aegis.preview;
import android.app.*;
import android.os.*;
import android.webkit.*;
import android.widget.*;
import android.view.*;
import java.io.*;
import java.util.*;

// A separate process keeps the regular WebView cookie jar isolated on Android 9+.
public final class Trusted extends Activity {
 static boolean initialized;
 WebView view;
 final Set<String> blocked=new HashSet<>();
 String host,script,consent;boolean consentHide;
 boolean matches(String url){return host.equals(AiSites.host(url));}
 public void onCreate(Bundle state){
  super.onCreate(state);
  if(!initialized){WebView.setDataDirectorySuffix("trusted13");initialized=true;}
  host=AiSites.host(getIntent().getStringExtra("origin"));
  if(host.isEmpty()){finish();return;}
  getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
  consentHide=getSharedPreferences("aegis",MODE_PRIVATE).getBoolean("consentHide",true);
  try(BufferedReader r=new BufferedReader(new InputStreamReader(getAssets().open("domains")));
      Scanner s=new Scanner(getAssets().open("youtube.js"),"UTF-8")){
   for(String line;(line=r.readLine())!=null;)blocked.add(line);
   script=s.useDelimiter("\\A").next();
  }catch(IOException ex){finish();return;}
  try(Scanner s=new Scanner(getAssets().open("consent.js"),"UTF-8")){
   consent=s.useDelimiter("\\A").next();
  }catch(IOException ignored){consent="";}
  LinearLayout layout=new LinearLayout(this);layout.setOrientation(LinearLayout.VERTICAL);
  layout.setOnApplyWindowInsetsListener((v,i)->{v.setPadding(i.getSystemWindowInsetLeft(),i.getSystemWindowInsetTop(),i.getSystemWindowInsetRight(),i.getSystemWindowInsetBottom());return i;});
  TextView title=new TextView(this);title.setText("  Saved site • https://"+host);title.setTextSize(16);title.setTextColor(0xff80e4cf);layout.addView(title);
  LinearLayout controls=new LinearLayout(this);layout.addView(controls);
  Button done=new Button(this);done.setText("Close");done.setOnClickListener(v->finish());controls.addView(done);
  Button clear=new Button(this);clear.setText("Clear all saved sites");controls.addView(clear);
  view=new WebView(this);layout.addView(view,new LinearLayout.LayoutParams(-1,0,1));setContentView(layout);
  CookieManager jar=CookieManager.getInstance();jar.setAcceptCookie(true);jar.setAcceptThirdPartyCookies(view,false);
  clear.setOnClickListener(v->new AlertDialog.Builder(this).setTitle("Sign out of all trusted sites?")
    .setMessage("Clear cookies, WebView storage and cache in this saved profile. Regular tabs are separate.")
    .setNegativeButton("Cancel",null).setPositiveButton("Clear",(d,i)->{
     view.stopLoading();view.clearCache(true);view.clearHistory();view.destroy();view=null;
     WebStorage.getInstance().deleteAllData();jar.removeAllCookies(ok->{jar.flush();finish();});
    }).show());
  WebSettings settings=view.getSettings();
  settings.setAllowFileAccess(false);settings.setAllowContentAccess(false);
  settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
  settings.setJavaScriptEnabled(getIntent().getBooleanExtra("js",false));
  settings.setLoadsImagesAutomatically(getIntent().getBooleanExtra("images",true));
  settings.setDomStorageEnabled(true);settings.setCacheMode(WebSettings.LOAD_NO_CACHE);
  view.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
  view.setWebViewClient(new WebViewClient(){
   public boolean shouldOverrideUrlLoading(WebView w,WebResourceRequest req){
    if(req.isForMainFrame()&&!matches(req.getUrl().toString())){
     Toast.makeText(Trusted.this,"Other sites need a regular tab",Toast.LENGTH_SHORT).show();return true;
    }
    return !"https".equals(req.getUrl().getScheme());
   }
   public WebResourceResponse shouldInterceptRequest(WebView w,WebResourceRequest req){
    String h=AiSites.host(req.getUrl().toString());
    boolean deny=h.isEmpty()||(req.isForMainFrame()&&!host.equals(h))||Tracker.block(host,h);
    for(String x=h;!x.isEmpty();){
     if(blocked.contains(x)){deny=true;break;}
     int dot=x.indexOf('.');if(dot<0)break;x=x.substring(dot+1);
    }
    return deny?new WebResourceResponse("text/plain","UTF-8",new ByteArrayInputStream(new byte[0])):null;
   }
   public void onPageStarted(WebView w,String url,android.graphics.Bitmap b){
    if(!matches(url)){w.stopLoading();finish();}
   }
   public void onPageCommitVisible(WebView w,String url){
    if(matches(url)&&Main.youtubeHost(host))w.evaluateJavascript(script,null);
    if(matches(url)&&consentHide&&!consent.isEmpty()&&w.getSettings().getJavaScriptEnabled())w.evaluateJavascript(consent,null);
   }
   public void onPageFinished(WebView w,String url){onPageCommitVisible(w,url);}
  });
  view.loadUrl("https://"+host+"/");
 }
 public void onBackPressed(){if(view!=null&&view.canGoBack())view.goBack();else finish();}
 protected void onPause(){if(view!=null)CookieManager.getInstance().flush();super.onPause();}
 protected void onDestroy(){if(view!=null)view.destroy();super.onDestroy();}
}
