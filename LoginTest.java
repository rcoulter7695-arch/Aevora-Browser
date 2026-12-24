package org.aegis.preview;
class LoginTest{
 public static void main(String[] args){
  assert AiSites.loginOrigin("https://github.com/login");
  assert AiSites.loginOrigin("https://accounts.google.com/signin");
  assert !AiSites.loginOrigin("https://github.com.evil.invalid/");
  assert !AiSites.loginOrigin("https://github.com:8443/");
  assert !AiSites.loginOrigin("https://user@github.com/");
  assert AiSites.loginAsset("github.com","https://github.githubassets.com/assets/test.js");
  assert !AiSites.loginAsset("github.com","https://github.githubassets.com.invalid/assets/test.js");
  assert AiSites.loginAsset("claude.ai","https://accounts.google.com/gsi/client");
  assert AiSites.loginOrigin("https://claude.com/login");
  assert AiSites.loginOrigin("https://sso.claude.com/login");
  assert AiSites.loginAsset("claude.com","https://accounts.google.com/gsi/client");
  assert AiSites.loginAsset("claude.com","https://accounts.google.com/v3/signin/identifier");
  assert !AiSites.loginAsset("example.com","https://accounts.google.com/v3/signin/identifier");
  assert !AiSites.loginAsset("claude.ai","https://accounts.google.com/gsi/log");
  assert !AiSites.loginAsset("example.com","https://accounts.google.com/gsi/client");
  System.out.println("Sign-in origin boundaries passed");
 }
}
