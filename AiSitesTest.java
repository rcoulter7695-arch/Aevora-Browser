package org.aegis.preview;
public class AiSitesTest {
 public static void main(String[] args){
   assert AiSites.root("https://chatgpt.com/").equals("chatgpt.com");
   assert AiSites.root("https://claude.ai.evil.invalid/").isEmpty();
   assert AiSites.root("https://claude.com/login").equals("claude.ai");
   assert AiSites.root("https://www.claude.com/login").equals("claude.ai");
   assert AiSites.root("https://sso.claude.com/login").equals("claude.ai");
   assert AiSites.allow("claude.ai","https://claude.com/login");
   assert AiSites.allow("claude.ai","https://assets-proxy.anthropic.com/x.js");
   assert AiSites.allow("claude.ai","https://sso.claude.com/login");
   assert !AiSites.allow("claude.ai","https://claude.com.evil.invalid/");
   assert AiSites.loginOrigin("https://claude.com/login");
   assert AiSites.loginAsset("claude.com","https://accounts.google.com/gsi/client");
   assert AiSites.loginAsset("claude.com","https://accounts.google.com/v3/signin/identifier");
   assert !AiSites.loginAsset("claude.com","https://accounts.google.com/gsi/log");
   assert AiSites.allow("claude.ai","https://statsig.anthropic.com/v1/initialize");
   assert !AiSites.allow("chatgpt.com","https://statsig.anthropic.com/v1/initialize");
   assert !AiSites.allow("claude.ai","https://statsig.anthropic.com:9000/");
   assert !AiSites.allow("claude.ai","https://statsig.anthropic.com.invalid/");
   assert !AiSites.allow("","https://challenges.cloudflare.com/");
   assert AiSites.loginAsset("accounts.google.com","https://accounts.gstatic.com/signin/ui.js");
   assert !AiSites.loginAsset("accounts.google.com","https://accounts.gstatic.com.invalid/signin/ui.js");
   assert !AiSites.loginAsset("example.org","https://accounts.gstatic.com/signin/ui.js");
   assert !AiSites.loginAsset("accounts.google.com","https://accounts.gstatic.com:8080/signin/ui.js");
   assert AiSites.verificationHost("https://challenges.cloudflare.com/turnstile/v0/api.js");
   assert AiSites.verificationHost("https://www.google.com/recaptcha/api.js");
   assert AiSites.verificationHost("https://www.gstatic.com/recaptcha/releases/x/recaptcha__en.js");
   assert AiSites.verificationHost("https://js.hcaptcha.com/1/api.js");
   assert !AiSites.verificationHost("https://www.google.com/") ;
   assert !AiSites.verificationHost("https://challenges.cloudflare.com.evil.invalid/turnstile/");
   assert !AiSites.verificationHost("http://challenges.cloudflare.com/turnstile/");
   assert !AiSites.verificationHost("https://evil.invalid/cdn-cgi/challenge-platform/x");
   assert AiSites.verificationPath("https://example.org/cdn-cgi/challenge-platform/h/b/orchestrate");
   assert !AiSites.verificationPath("https://example.org/cdn-cgi/trace");
   System.out.println("Android site selection passed");
 }
}
