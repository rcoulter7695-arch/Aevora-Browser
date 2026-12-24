// Copyright © 2026 Randall Coulter — GPL-3.0
package org.aegis.preview;
import java.net.URI;
import java.util.Locale;
final class AiSites {
 static String host(String url){
   try{
     URI u=new URI(url);
     if(!"https".equalsIgnoreCase(u.getScheme())||u.getHost()==null||u.getRawUserInfo()!=null||(u.getPort()!=-1&&u.getPort()!=443))return "";
     return u.getHost().toLowerCase(Locale.ROOT);
   }catch(Exception ex){return "";}
 }
 static boolean loginOrigin(String url){
   String h=host(url);
   return h.equals("github.com")||h.equals("accounts.google.com")||h.equals("claude.ai")||h.equals("www.claude.ai")||h.equals("claude.com")||h.equals("www.claude.com")||h.equals("sso.claude.com");
 }
 static boolean loginAsset(String source,String url){
   String h=host(url);
   if(h.isEmpty())return false;
   String path=URI.create(url).getPath();
   if(path==null)return false;
   if(source.equals("github.com")&&h.equals("github.githubassets.com"))return path.startsWith("/assets/");
   if(source.equals("accounts.google.com")&&(h.equals("www.gstatic.com")||h.equals("ssl.gstatic.com")||h.equals("accounts.gstatic.com")))
     return path.startsWith("/_/")||path.startsWith("/accounts/")||path.startsWith("/recaptcha/")||path.startsWith("/signin/");
   return (source.equals("claude.ai")||source.equals("www.claude.ai")||source.equals("claude.com")||source.equals("www.claude.com")||source.equals("sso.claude.com")||source.equals("github.com")) &&
     h.equals("accounts.google.com")&&(path.startsWith("/gsi/")||path.startsWith("/v3/signin/"))&&!path.startsWith("/gsi/log");
 }
 static boolean verificationHost(String url){
   String h=host(url);
   if(h.isEmpty())return false;
   String path=URI.create(url).getPath();
   if(path==null)path="";
   if(h.equals("challenges.cloudflare.com"))return true;
   if((h.equals("www.google.com")||h.equals("google.com")||h.equals("recaptcha.net")||h.equals("www.recaptcha.net")||h.equals("www.gstatic.com")||h.equals("ssl.gstatic.com"))&&path.startsWith("/recaptcha/"))return true;
   return h.equals("hcaptcha.com")||h.endsWith(".hcaptcha.com");
 }
 static boolean verificationPath(String url){
   if(host(url).isEmpty())return false;
   String path=URI.create(url).getPath();
   return path!=null && path.startsWith("/cdn-cgi/challenge-platform/");
 }
 static String root(String url){
   String h=host(url);
   if(h.equals("www.chatgpt.com")||h.equals("chatgpt.com"))return "chatgpt.com";
   if(h.equals("www.claude.ai")||h.equals("claude.ai")||h.equals("claude.com")||h.equals("www.claude.com")||h.equals("sso.claude.com"))return "claude.ai";
   return "";
 }
 static boolean allow(String top,String url){
   String h=host(url);
   if(top.equals("chatgpt.com"))return h.equals("chatgpt.com")||h.equals("www.chatgpt.com")||h.equals("cdn.oaistatic.com")||h.equals("auth.openai.com")||h.equals("api.oaistatsig.com")||h.equals("challenges.cloudflare.com");
   if(top.equals("claude.ai"))return h.equals("claude.ai")||h.equals("www.claude.ai")||h.equals("claude.com")||h.equals("www.claude.com")||h.equals("sso.claude.com")||h.equals("platform.claude.com")||h.equals("assets-proxy.anthropic.com")||h.equals("statsig.anthropic.com")||h.equals("s-cdn.anthropic.com")||h.equals("api.anthropic.com")||h.equals("challenges.cloudflare.com");
   return false;
 }
}
