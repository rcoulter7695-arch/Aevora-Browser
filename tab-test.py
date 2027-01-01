"""Run the actual Main tab lifecycle methods against JVM test doubles."""
import pathlib,tempfile,subprocess
s=pathlib.Path('Main.java').read_text()
methods=s[s.index(' void selectTab('):s.index(' void printFilter(')]
code="""import java.util.*;
class TabTest {
 static class View {static int GONE=8,VISIBLE=0;void setVisibility(int n){}void clearFocus(){}}
 static class WebViewClient{}
 static class Toast{static int LENGTH_SHORT=1;static Toast makeText(Object a,String b,int c){return new Toast();}void show(){}}
 static class WebView extends View{
  boolean paused,dead;String url;
  void evaluateJavascript(String s,Object o){}void onPause(){paused=true;}void onResume(){paused=false;}
  void setWebChromeClient(Object o){}void setWebViewClient(Object o){}void stopLoading(){}
  void destroy(){dead=true;}void requestFocus(){}void loadUrl(String u){url=u;}String getUrl(){return url;}
 }
 class UI {java.util.Map<WebView,Object> previews=new java.util.HashMap<>(); void capture(WebView w){}} UI ui=new UI(); ArrayList<WebView> tabs=new ArrayList<>();WebView web;
 class Panel{void removeView(WebView w){}}
 Panel panel=new Panel();View loginRow=new View(),bar=new View();
 boolean ready=true,clearing,hidePrompt;int loginEpoch;String shownSite,currentHost,address;
 String homepage(){return "https://home";}boolean isDestroyed(){return false;}boolean isFinishing(){return false;}
 void closeFind(){}void leaveVideo(){}void updateTabs(){}void siteStorage(String s){}
 void displayAddress(String s){address=s;}String hostOf(String s){return s;}
 WebView createTab(){WebView tab=new WebView();tabs.add(tabs.indexOf(web)+1,tab);return tab;}
 """+methods+"""
 public static void main(String[] args){new TabTest().run();}
 void run(){
  web=createTab();WebView first=web;first.loadUrl("https://first");
  WebView second=newTab(homepage());assert web==second&&first.paused;
  selectTab(first);assert web==first&&second.paused&&!first.paused&&address.equals("https://first");
  WebView child=newTab(null);assert child.url==null&&web==child;
  closeTab(child);assert child.dead&&web==first;
  closeTab(second);assert web==first&&second.dead;
  closeTab(first);assert first.dead&&tabs.size()==1&&web.url.equals(homepage());
  for(int i=1;i<12;i++)assert newTab(homepage())!=null;
  assert newTab(null)==null&&tabs.size()==12;
  closeTab(web);clearing=true;assert newTab(null)==null;
  System.out.println("Tab lifecycle fixtures passed");
 }
}
"""
with tempfile.TemporaryDirectory() as t:
 p=pathlib.Path(t)/'TabTest.java'
 p.write_text(code)
 subprocess.run(['java','-ea',str(p)],check=True)
