package org.aegis.preview;
import android.app.*;
import android.content.*;
import java.io.*;
import java.net.*;
import java.security.*;
import java.security.spec.*;
import java.util.Base64;
import java.nio.charset.StandardCharsets;

final class Release {
 static final int BUILD=33, SAVE=8301;
 static byte[] read(InputStream in,int limit)throws Exception{
   try(InputStream source=in;ByteArrayOutputStream out=new ByteArrayOutputStream()){
     byte[] b=new byte[8192];int n;
     while((n=source.read(b))!=-1){
       if(out.size()+n>limit)throw new IOException();
       out.write(b,0,n);
     }
     return out.toByteArray();
   }
 }
 static byte[] fetch(String address,int limit)throws Exception{
   for(int n=0;n<6;n++){
     javax.net.ssl.HttpsURLConnection c=(javax.net.ssl.HttpsURLConnection)new URL(address).openConnection();
     try {
       c.setInstanceFollowRedirects(false);c.setConnectTimeout(15000);c.setReadTimeout(25000);
       int status=c.getResponseCode();
       if(status==404)throw new FileNotFoundException();
       if(status==200)return read(c.getInputStream(),limit);
       if(status<300||status>399)throw new IOException();
       address=new URL(c.getURL(),c.getHeaderField("Location")).toExternalForm();
       if(!address.startsWith("https://"))throw new IOException();
     }finally{c.disconnect();}
   }
   throw new IOException();
 }
 static String[] verify(byte[] data,String key,int floor)throws Exception{
   String[] packet=new String(data,StandardCharsets.US_ASCII).split("\n",2);
   java.security.interfaces.RSAPublicKey pub=(java.security.interfaces.RSAPublicKey)KeyFactory.getInstance("RSA").generatePublic(new X509EncodedKeySpec(Base64.getDecoder().decode(key)));
   Signature sig=Signature.getInstance("SHA256withRSA");sig.initVerify(pub);
   sig.update(packet[1].getBytes(StandardCharsets.US_ASCII));
   if(pub.getModulus().bitLength()<3072||!sig.verify(Base64.getDecoder().decode(packet[0])))throw new SecurityException();
   String[] parts=packet[1].trim().split("\\s+");
   long now=System.currentTimeMillis()/1000,expiry=Long.parseLong(parts[3]);
   if(parts.length!=7||!parts[0].equals("aegis-v1")||Integer.parseInt(parts[1])<floor||
      !parts[2].matches("[0-9]{1,5}(\\.[0-9]{1,5}){2}")||expiry<=now||expiry>now+32L*86400)throw new SecurityException();
   for(int i=4;i<7;i++)if(!parts[i].matches("[0-9a-f]{64}"))throw new SecurityException();
   return parts;
 }
 static final java.util.concurrent.atomic.AtomicBoolean busy=new java.util.concurrent.atomic.AtomicBoolean();
 static void check(Activity a,boolean manual){
   SharedPreferences p=a.getSharedPreferences("release",0);
   if(!manual&&(!p.getBoolean("auto",true)||System.currentTimeMillis()-p.getLong("checked",0)<86400000))return;
   if(!busy.compareAndSet(false,true))return;
   new Thread(()->{
     try{
       String config=new String(read(a.getAssets().open("channel.txt"),4096),StandardCharsets.US_ASCII).trim();
       if(config.isEmpty()){if(manual)toast(a,"No signed release channel is configured.");return;}
       String[] fields=config.split("\\s+");
       if(!fields[0].matches("[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+"))throw new IOException();
       String base="https://github.com/"+fields[0]+"/releases/";
       p.edit().putLong("checked",System.currentTimeMillis()).apply();
       if(fields.length==1){
         byte[] raw;
         try{raw=fetch("https://api.github.com/repos/"+fields[0]+"/releases/latest",262144);}
         catch(FileNotFoundException ex){if(manual)toast(a,"No stable release found.");return;}
         org.json.JSONObject release=new org.json.JSONObject(new String(raw,StandardCharsets.UTF_8));
         String tag=release.getString("tag_name");
         if(release.getBoolean("draft")||release.getBoolean("prerelease")||
             !tag.matches("v(0|[1-9][0-9]{0,4})([.](0|[1-9][0-9]{0,4})){2}"))throw new IOException();
         if(tag.startsWith("v0.")){if(manual)toast(a,"No newer stable release.");return;}
         a.runOnUiThread(()->{
           if(a.isFinishing()||a.isDestroyed())return;
           new AlertDialog.Builder(a).setTitle("Aevora "+tag+" available").setMessage("View this release on GitHub?")
            .setNegativeButton("Later",null).setPositiveButton("View release",(d,i)->{
             try{a.startActivity(new Intent(Intent.ACTION_VIEW,android.net.Uri.parse(base+"tag/"+tag)));}
             catch(ActivityNotFoundException e){toast(a,"Open GitHub Releases in your browser.");}
            }).show();
         });
         return;
       }
       String[] info=verify(fetch(base+"latest/download/aegis.feed",8192),fields[1],Math.max(BUILD,p.getInt("floor",BUILD)));
       int code=Integer.parseInt(info[1]);
       if(code<=BUILD){if(manual)toast(a,"No newer stable build.");return;}
       String name="Aevora-"+info[2]+"-Android.apk";
       byte[] apk=fetch(base+"download/v"+info[2]+"/"+name,16*1024*1024);
       String hash=String.format(java.util.Locale.ROOT,"%064x",new java.math.BigInteger(1,MessageDigest.getInstance("SHA-256").digest(apk)));
       if(!hash.equals(info[6]))throw new SecurityException();
       p.edit().putInt("floor",code).apply();
       a.runOnUiThread(()->{
         if(a.isFinishing()||a.isDestroyed())return;
         new AlertDialog.Builder(a).setTitle("Verified Aevora "+info[2]).setMessage("Save the APK, then open it to approve installation.")
          .setNegativeButton("Later",null).setPositiveButton("Save",(d,i)->{
             ((Main)a).pendingUpdate=apk;
             try{a.startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("application/vnd.android.package-archive").putExtra(Intent.EXTRA_TITLE,name),SAVE);}
             catch(Exception e){((Main)a).pendingUpdate=null;toast(a,"Unable to open file picker.");}
          }).show();
       });
     }catch(Exception e){if(manual)toast(a,"Could not verify an update.");}
     finally{busy.set(false);}
   }).start();
 }
 static void toast(Activity a,String msg){a.runOnUiThread(()->android.widget.Toast.makeText(a,msg,android.widget.Toast.LENGTH_LONG).show());}
 static void save(Main a,int result,Intent data){
   byte[] bytes=a.pendingUpdate;a.pendingUpdate=null;
   if(result!=Activity.RESULT_OK||bytes==null||data==null||data.getData()==null||!"content".equals(data.getData().getScheme()))return;
   new Thread(()->{try(OutputStream out=a.getContentResolver().openOutputStream(data.getData(),"wt")){
      out.write(bytes);
   }catch(Exception e){toast(a,"Unable to save APK.");return;}toast(a,"Saved. Open the APK to install.");}).start();
 }
}
