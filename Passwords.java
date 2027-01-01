// Copyright © 2026 Randall Coulter — GPL-3.0
package org.aegis.preview;
import android.app.*;
import android.content.Intent;
import android.net.Uri;
import android.os.*;
import android.util.AtomicFile;
import android.view.*;
import android.widget.*;
import android.text.InputType;
import org.json.*;
import java.io.*;
import java.util.*;
import java.nio.charset.StandardCharsets;

final class Passwords {
 final Main a;
 final AtomicFile file;
 final String site;
 final Handler handler=new Handler(Looper.getMainLooper());
 final ArrayList<AlertDialog> dialogs=new ArrayList<>();
 final Runnable expire=this::lock;
 final LinearLayout box;
 final TextView status;
 final boolean fresh;
 byte[] key;
 PasswordData.V2Doc doc;
 JSONArray items;
 EditText user,pass,query;
 LinearLayout list;
 boolean locked;
 int selected=-1;
 static final int[] AUTO_SECONDS={0,60,120,300,600,1800};
 static final String[] AUTO_LABELS={"When Aevora leaves the screen","1 minute","2 minutes","5 minutes","10 minutes","30 minutes"};
 static byte[] sKey,sDoc;
 static String sItems;
 static long sUntil;
 Passwords(Main a){
   this.a=a;
   file=new AtomicFile(new File(a.getNoBackupFilesDir(),"passwords-v1.bin"));
   fresh=!file.getBaseFile().exists()&&!new File(file.getBaseFile()+".bak").exists();
   site=PasswordData.site(a.web.getUrl());
   box=new LinearLayout(a);box.setOrientation(LinearLayout.VERTICAL);
   box.setPadding(a.dp(14),a.dp(8),a.dp(14),a.dp(8));
   box.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
   status=new TextView(a);
 }
 android.content.SharedPreferences pref(){return a.getSharedPreferences("vault_prefs",0);}
 int autoLockSeconds(){
   int value=pref().getInt("autoLock",0);
   for(int allowed:AUTO_SECONDS)if(value==allowed)return value;
   return 0;
 }
 long expireMillis(){int s=autoLockSeconds();return s<=0?120000:s*1000L;}
 static synchronized void clearSession(){
   if(sKey!=null)Arrays.fill(sKey,(byte)0);
   sKey=null;sDoc=null;sItems=null;sUntil=0;
 }
 static synchronized boolean sessionExpired(){
   return sKey!=null&&System.currentTimeMillis()>=sUntil;
 }
 static void onActivityPause(Main a){
   int s=a.getSharedPreferences("vault_prefs",0).getInt("autoLock",0);
   if(s<=0)clearSession();else if(sessionExpired())clearSession();
 }
 static void onActivityResume(Main a){
   if(sessionExpired())clearSession();
 }
 boolean loadSession(){
   synchronized(Passwords.class){
     if(sKey==null||sDoc==null||sItems==null)return false;
     if(System.currentTimeMillis()>=sUntil){clearSession();return false;}
     try{
       PasswordData.V2Doc loaded=PasswordData.openV2(sDoc);
       loaded.rk=Arrays.copyOf(sKey,sKey.length);
       JSONArray values=new JSONArray(sItems);
       key=loaded.rk;doc=loaded;items=values;
       return true;
     }catch(Exception e){clearSession();return false;}
   }
 }
 void rememberSession(){
   int seconds=autoLockSeconds();
   if(seconds<=0||key==null||doc==null||items==null){clearSession();return;}
   try{
     synchronized(Passwords.class){
       sKey=Arrays.copyOf(key,key.length);
       doc.rk=key;
       sDoc=PasswordData.serialize(doc);
       sItems=items.toString();
       sUntil=System.currentTimeMillis()+seconds*1000L;
     }
   }catch(Exception e){clearSession();}
 }
 void scheduleExpire(){
   handler.removeCallbacks(expire);
   long delay=expireMillis();
   if(autoLockSeconds()>0&&sKey!=null)delay=Math.max(1000,sUntil-System.currentTimeMillis());
   handler.postDelayed(expire,delay);
 }
 void checkExpiry(){if(sessionExpired())lock();}
 void pauseNow(){
   if(autoLockSeconds()<=0)lock();
   else if(sessionExpired())lock();
   else rememberSession();
 }
 void lock(){
   clearSession();
   handler.removeCallbacks(expire);
   if(locked){
     if(a.passwords==this)a.passwords=null;
     return;
   }
   locked=true;
   if(key!=null)Arrays.fill(key,(byte)0);
   key=null;doc=null;items=null;
   for(AlertDialog d:new ArrayList<>(dialogs))d.dismiss();
   dialogs.clear();
   if(a.passwords==this)a.passwords=null;
 }
 void dismissed(AlertDialog d){
   if(locked)return;
   dialogs.remove(d);
   if(!dialogs.isEmpty())return;
   if(autoLockSeconds()<=0){lock();return;}
   if(a.passwords==this)a.passwords=null;
   locked=true;
   if(key!=null)Arrays.fill(key,(byte)0);
   key=null;doc=null;items=null;
 }
 void show(AlertDialog d){
   if(locked)return;
   dialogs.add(d);
   d.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
   d.setOnDismissListener(x->dismissed(d));
   d.show();
 }
 EditText field(String name,boolean hidden){
   EditText e=new EditText(a);e.setSingleLine();e.setHint(name);
   e.setInputType(InputType.TYPE_CLASS_TEXT|(hidden?InputType.TYPE_TEXT_VARIATION_PASSWORD:InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS));
   e.setSaveEnabled(false);box.addView(e);return e;
 }
 EditText fieldBox(LinearLayout parent,String name,boolean hidden){
   EditText e=new EditText(a);e.setSingleLine();e.setHint(name);
   e.setInputType(InputType.TYPE_CLASS_TEXT|(hidden?InputType.TYPE_TEXT_VARIATION_PASSWORD:InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS));
   e.setSaveEnabled(false);parent.addView(e);return e;
 }
 Button button(String name,Runnable fn){
   Button b=new Button(a);b.setText(name);b.setAllCaps(false);
   b.setOnClickListener(v->{if(!locked)fn.run();});box.addView(b);return b;
 }
 static final String ALIAS_AUTOFILL="aegis.autofill.v1";
 static final String ALIAS_PIN="aegis.vault.pin.v1";
 android.content.SharedPreferences local(){return a.getSharedPreferences("device_unlock",0);}
 android.content.SharedPreferences pinStore(){return a.getSharedPreferences("vault_pin",0);}
 void savePepper(byte[] id,byte[] pepper)throws Exception{
   String wrapped=a.protect(PasswordData.hex(pepper),true,ALIAS_PIN);
   if(!pinStore().edit().putString("p:"+PasswordData.hex(id),wrapped).commit())throw new IOException("Cannot store PIN key");
 }
 byte[] loadPepper(byte[] id)throws Exception{
   String wrapped=pinStore().getString("p:"+PasswordData.hex(id),"");
   if(wrapped.isEmpty())throw new IOException("PIN key unavailable");
   byte[] pepper=PasswordData.unhex(a.protect(wrapped,false,ALIAS_PIN));
   if(pepper.length!=32)throw new IOException("PIN key invalid");
   return pepper;
 }
 void deletePepper(byte[] id){
   if(id!=null)pinStore().edit().remove("p:"+PasswordData.hex(id)).commit();
 }
 void forgetDevice(){
   try{
     java.security.KeyStore ks=java.security.KeyStore.getInstance("AndroidKeyStore");ks.load(null);
     if(ks.containsAlias(ALIAS_AUTOFILL))ks.deleteEntry(ALIAS_AUTOFILL);
     if(!local().edit().remove("wrapped").commit())throw new IOException();
     status.setText("Device access removed. Your saved logins are unchanged.");
   }catch(Exception e){status.setText("Could not confirm removal. Try again.");}
 }
 void rememberDevice(){
   try{
     String wrapped=a.protect(Base64.getEncoder().encodeToString(key),true,ALIAS_AUTOFILL);
     if(!local().edit().putString("wrapped",wrapped).commit())throw new IOException();
   }catch(Exception e){Toast.makeText(a,"Device unlock unavailable. Continue using your passphrase or PIN.",1).show();}
 }
 long remainingLock(){
   android.content.SharedPreferences p=a.getSharedPreferences("vault_attempts",0);
   return Math.max(0,p.getLong("until",0)-System.currentTimeMillis());
 }
 void clearAttempts(){a.getSharedPreferences("vault_attempts",0).edit().clear().commit();}
 long noteFailure(){
   android.content.SharedPreferences p=a.getSharedPreferences("vault_attempts",0);
   int count=p.getInt("count",0)+1;
   long delay=0;
   if(count>=5)delay=new long[]{30,60,120,300}[Math.min((count-5)/3,3)]*1000L;
   p.edit().putInt("count",count).putLong("until",delay>0?System.currentTimeMillis()+delay:0).commit();
   return delay;
 }
 void fastFill(){
   handler.postDelayed(expire,expireMillis());
   new Thread(()->{
     byte[] k=null;
     try{
       k=Base64.getDecoder().decode(a.protect(local().getString("wrapped",""),false,ALIAS_AUTOFILL));
       byte[] raw=file.readFully();
       JSONArray all=new JSONArray(new String(PasswordData.openItems(k,raw),StandardCharsets.UTF_8));
       PasswordData.V2Doc loaded=null;
       if(PasswordData.isV2(raw)){
         loaded=PasswordData.openV2(raw);loaded.rk=Arrays.copyOf(k,k.length);loaded.items=all.toString().getBytes(StandardCharsets.UTF_8);
         synchronized(Passwords.class){
           sKey=Arrays.copyOf(k,k.length);sDoc=PasswordData.serialize(loaded);sItems=all.toString();
           sUntil=System.currentTimeMillis()+Math.max(1,autoLockSeconds())*1000L;
           if(autoLockSeconds()<=0){clearSession();}
         }
       }
       final PasswordData.V2Doc loadedDoc=loaded;
       JSONArray matches=new JSONArray();
       for(int i=0;i<all.length();i++){
         JSONArray row=all.getJSONArray(i);
         if(site.equals(row.getString(0)))matches.put(row);
       }
       handler.post(()->{
         if(locked)return;
         if(!site.equals(PasswordData.site(a.web.getUrl()))){lock();return;}
         items=matches;doc=loadedDoc;
         if(items.length()==0){Toast.makeText(a,"No saved login here. Choose Save login first.",1).show();lock();return;}
         if(items.length()==1){selected=0;fill();return;}
         String[] labels=new String[items.length()];
         for(int i=0;i<labels.length;i++)labels[i]=items.optJSONArray(i).optString(1);
         AlertDialog picker=new AlertDialog.Builder(a).setTitle(site).setItems(labels,(d,i)->{selected=i;fill();}).setNegativeButton("Cancel",null).create();
         show(picker);
       });
     }catch(Exception e){handler.post(()->{
       if(!locked){handler.removeCallbacks(expire);startManual(null);status.setText("Device unlock unavailable. Use your password or PIN for "+site);}
     });}finally{if(k!=null)Arrays.fill(k,(byte)0);}
   }).start();
 }
 void start(Uri source){
   if(locked)return;
   if(key==null){
     if(loadSession()){
       status.setText("Local only • Unlocked until auto-lock.");
       build(source);scheduleExpire();return;
     }
     if(fresh){startManual(source);return;}
     if(quickMode==1&&!site.isEmpty()&&local().contains("wrapped")){fastFill();return;}
     startManual(source);return;
   }
   build(source);scheduleExpire();
 }
 PasswordData.V2Doc unlockExisting(byte[] raw,String secret)throws Exception{
   PasswordData.V2Doc parsed=PasswordData.openV2(raw);
   boolean hasPassword=PasswordData.find(parsed,PasswordData.WRAP_PASSWORD)!=null;
   if(hasPassword){
     try{return PasswordData.unlockPassword(raw,secret);}catch(Exception ignored){}
   }
   PasswordData.V2Wrap pin=PasswordData.find(parsed,PasswordData.WRAP_PIN);
   if(pin!=null){
     byte[] pepper;
     try{pepper=loadPepper(pin.pepperId);}catch(Exception e){
       if(!hasPassword)throw new IOException("PIN key unavailable. Use a master password or this device's original installation.");
       throw new javax.crypto.AEADBadTagException();
     }
     try{return PasswordData.unlockPin(raw,secret,pepper);}
     finally{Arrays.fill(pepper,(byte)0);}
   }
   throw new javax.crypto.AEADBadTagException();
 }
 void writeDoc(PasswordData.V2Doc d,JSONArray values)throws Exception{
   byte[] json=values.toString().getBytes(StandardCharsets.UTF_8);
   d.items=json;
   d.data=PasswordData.itemsFor(d,d.rk,json);
   byte[] data=PasswordData.serialize(d);
   FileOutputStream out=null;
   try{
     out=file.startWrite();out.write(data);file.finishWrite(out);
   }catch(Exception e){if(out!=null)file.failWrite(out);throw e;}
 }
 void startManual(Uri source){
   ScrollView scroll=new ScrollView(a);scroll.addView(box);
   box.addView(status);
   status.setText(fresh?"Create a master password of 14+ characters, or a 4+ character PIN on this device. No recovery.":"Unlock your local passwords with your master password or PIN.");
   if(quickMode!=0)status.append("\n"+(quickMode==1?"Fill login for ":"Review and save typed login for ")+site);
   EditText first=field("Master password or PIN",true),again=fresh?field("Confirm",true):null;
   CheckBox pinMode=null;
   if(fresh){
     pinMode=new CheckBox(a);
     pinMode.setText("Use a 4+ character PIN on this device (protected by Android Keystore)");
     box.addView(pinMode);
   }
   CheckBox remember=new CheckBox(a);
   remember.setText("Remember this device for Autofill. Anyone using this unlocked phone can fill saved logins.");
   box.addView(remember);
   if(local().contains("wrapped"))button("Forget this device",()->{remember.setChecked(false);forgetDevice();});
   Button go=button(fresh?"Create vault":"Unlock",()->{});
   final CheckBox pinChoice=pinMode;
   go.setOnClickListener(v->{
     if(locked)return;
     String text=first.getText().toString();
     if(fresh){
       boolean usePin=pinChoice!=null&&pinChoice.isChecked();
       try{
         if(usePin){
           if(text.length()<4||text.length()>64||!text.equals(again.getText().toString())||text.trim().isEmpty())
             throw new IllegalArgumentException("Use 4–64 printable characters for the PIN and match both entries.");
           if(PasswordData.hex(text.getBytes(StandardCharsets.UTF_8)).isEmpty())throw new IllegalArgumentException();
           for(int i=0;i<text.length();i++)if(!Character.isDefined(text.charAt(i))||text.charAt(i)<32)throw new IllegalArgumentException();
         }else{
           if(text.length()<14||text.length()>256||!text.equals(again.getText().toString()))
             throw new IllegalArgumentException("Use 14–256 characters for the master password and match both entries.");
         }
       }catch(IllegalArgumentException ex){status.setText(ex.getMessage());return;}
       first.setText("");again.setText("");
       go.setEnabled(false);status.setText("Creating vault…");
       final String secret=text;
       new Thread(()->{
         byte[] pepper=null,pepperId=null;
         try{
           byte[] valuesBytes=new JSONArray().toString().getBytes(StandardCharsets.UTF_8);
           PasswordData.V2Doc created;
           if(usePin){
             pepper=PasswordData.bytes(32);pepperId=PasswordData.bytes(16);
             savePepper(pepperId,pepper);
             created=PasswordData.newV2(valuesBytes,null,secret,pepper,pepperId);
           }else{
             created=PasswordData.newV2(valuesBytes,secret,null,null,null);
           }
           writeDoc(created,new JSONArray());
           final PasswordData.V2Doc made=created;
           handler.post(()->{
             if(locked){if(made.rk!=null)Arrays.fill(made.rk,(byte)0);return;}
             key=Arrays.copyOf(made.rk,made.rk.length);doc=made;items=new JSONArray();
             if(remember.isChecked())rememberDevice();
             rememberSession();build(source);scheduleExpire();
           });
         }catch(Exception ex){
           if(pepperId!=null)deletePepper(pepperId);
           handler.post(()->{go.setEnabled(true);status.setText("Could not create the vault. Check device storage.");});
         }finally{if(pepper!=null)Arrays.fill(pepper,(byte)0);}
       }).start();
       return;
     }
     long wait=remainingLock();
     if(wait>0){status.setText("Too many incorrect attempts. Wait "+((wait+999)/1000)+" seconds.");return;}
     first.setText("");
     go.setEnabled(false);status.setText("Unlocking…");
     final String secret=text;
     new Thread(()->{
       PasswordData.V2Doc opened=null;
       byte[] newKey=null;
       String error=null;
       try{
         byte[] raw=file.readFully();
         if(PasswordData.isV2(raw)){
           opened=unlockExisting(raw,secret);clearAttempts();
         }else{
           if(secret.length()<14)throw new javax.crypto.AEADBadTagException();
           byte[] s=Arrays.copyOf(raw,16);
           byte[] k=PasswordData.derive(secret.toCharArray(),s);
           byte[] plain;
           try{plain=PasswordData.open(k,raw);}finally{Arrays.fill(k,(byte)0);}
           JSONArray values=new JSONArray(new String(plain,StandardCharsets.UTF_8));
           PasswordData.V2Doc migrated=PasswordData.newV2(values.toString().getBytes(StandardCharsets.UTF_8),secret,null,null,null);
           writeDoc(migrated,values);
           opened=migrated;clearAttempts();
         }
       }catch(IOException ex){error=ex.getMessage();}
       catch(Exception ex){
         long delay=noteFailure();
         error="Incorrect password or PIN."+(delay>0?" Try again in "+Math.max(1,delay/1000)+" seconds.":"");
       }
       final PasswordData.V2Doc result=opened;final String message=error;
       handler.post(()->{
         if(locked){if(result!=null&&result.rk!=null)Arrays.fill(result.rk,(byte)0);return;}
         if(result==null){
           go.setEnabled(true);status.setText(message==null?"Incorrect password or PIN.":message);return;
         }
         try{
           items=new JSONArray(new String(result.items,StandardCharsets.UTF_8));
           key=Arrays.copyOf(result.rk,result.rk.length);doc=result;
           if(remember.isChecked())rememberDevice();
           rememberSession();build(source);scheduleExpire();
         }catch(Exception ex){go.setEnabled(true);status.setText("Unreadable vault.");}
         finally{if(result.rk!=null)Arrays.fill(result.rk,(byte)0);}
       });
     }).start();
   });
   AlertDialog d=new AlertDialog.Builder(a).setTitle("Aevora passwords").setView(scroll)
     .setNegativeButton("Lock",(x,w)->lock()).create();
   show(d);
   handler.postDelayed(expire,expireMillis());
 }
 boolean commit(JSONArray next){
   try{
     writeDoc(doc,next);
     items=next;rememberSession();return true;
   }catch(Exception ex){status.setText("Could not save the vault.");return false;}
 }
 void confirm(String message,Runnable action){
   show(new AlertDialog.Builder(a).setTitle("Passwords").setMessage(message).setNegativeButton("Cancel",null)
     .setPositiveButton("Confirm",(d,i)->{if(!locked)action.run();}).create());
 }
 PasswordData.V2Doc cloneDoc()throws Exception{
   PasswordData.V2Doc copy=PasswordData.openV2(PasswordData.serialize(doc));
   copy.rk=Arrays.copyOf(key,key.length);
   return copy;
 }
 void confirmCurrent(Runnable action){
   long wait=remainingLock();
   if(wait>0){Toast.makeText(a,"Too many incorrect attempts. Wait "+((wait+999)/1000)+" seconds.",1).show();return;}
   LinearLayout view=new LinearLayout(a);view.setOrientation(LinearLayout.VERTICAL);
   view.setPadding(a.dp(18),a.dp(8),a.dp(18),a.dp(4));
   TextView info=new TextView(a);
   info.setText("Enter your current master password or PIN before changing vault protection. Saved logins stay unchanged.");
   view.addView(info);
   EditText secret=fieldBox(view,"Current master password or PIN",true);
   AlertDialog d=new AlertDialog.Builder(a).setTitle("Confirm current unlock").setView(view)
     .setNegativeButton("Cancel",null).setPositiveButton("Continue",null).create();
   d.setOnShowListener(x->d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
     String value=secret.getText().toString();secret.setText("");
     new Thread(()->{
       String message=null;boolean ok=false;
       try{
         byte[] raw=file.readFully();PasswordData.V2Doc check=unlockExisting(raw,value);
         if(Arrays.equals(check.rk,key))ok=true;else message="The vault changed. Close and unlock again.";
       }catch(IOException ex){message=ex.getMessage();}
       catch(Exception ex){
         long delay=noteFailure();
         message="Incorrect password or PIN."+(delay>0?" Try again in "+Math.max(1,delay/1000)+" seconds.":"");
       }
       final boolean good=ok;final String error=message;
       handler.post(()->{
         if(locked)return;
         if(good){clearAttempts();d.dismiss();action.run();}
         else Toast.makeText(a,error==null?"Incorrect password or PIN.":error,1).show();
       });
     }).start();
   }));
   show(d);
 }
 void changePasswordDialog(){
   confirmCurrent(()->{
     boolean hasPassword=PasswordData.find(doc,PasswordData.WRAP_PASSWORD)!=null;
     LinearLayout view=new LinearLayout(a);view.setOrientation(LinearLayout.VERTICAL);
     view.setPadding(a.dp(18),a.dp(8),a.dp(18),a.dp(4));
     TextView info=new TextView(a);info.setText(hasPassword?
       "Enter a new master password of 14–256 characters. Saved logins stay unchanged. Your PIN still works if one is set. Use the new master password the next time you unlock on another device.":
       "Add a master password of 14–256 characters as a recovery unlock. Your PIN still works. Saved logins stay unchanged.");
     view.addView(info);
     EditText one=fieldBox(view,"New master password",true),two=fieldBox(view,"Confirm new master password",true);
     AlertDialog d=new AlertDialog.Builder(a).setTitle(hasPassword?"Change master password":"Add master password")
       .setView(view).setNegativeButton("Cancel",null).setPositiveButton("Save",null).create();
     d.setOnShowListener(x->d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
       String value=one.getText().toString();
       if(value.length()<14||value.length()>256||!value.equals(two.getText().toString())){
         Toast.makeText(a,"Use 14–256 characters and match both entries.",1).show();return;
       }
       one.setText("");two.setText("");d.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(false);
       new Thread(()->{
         String error=null;
         try{
           PasswordData.V2Doc copy=cloneDoc();PasswordData.addPassword(copy,value);writeDoc(copy,items);
           handler.post(()->{if(locked)return;doc=copy;rememberSession();status.setText(hasPassword?"Master password changed. Use it next time you unlock.":"Master password added as backup.");});
         }catch(Exception ex){error="Could not save the vault.";}
         final String message=error;
         handler.post(()->{if(message!=null){Toast.makeText(a,message,1).show();d.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(true);}else d.dismiss();});
       }).start();
     }));
     show(d);
   });
 }
 void changePinDialog(){
   confirmCurrent(()->{
     boolean hasPin=PasswordData.find(doc,PasswordData.WRAP_PIN)!=null;
     LinearLayout view=new LinearLayout(a);view.setOrientation(LinearLayout.VERTICAL);
     view.setPadding(a.dp(18),a.dp(8),a.dp(18),a.dp(4));
     TextView info=new TextView(a);info.setText(hasPin?
       "Enter a new PIN or unlock code of 4–64 characters (4 digits are allowed). A random key is protected by Android Keystore, so the PIN works only on this device. Keep your master password as backup.":
       "Enter a PIN or unlock code of 4–64 characters (4 digits are allowed). A random key is protected by Android Keystore, so the PIN works only on this device. Add a master password as backup if you have not already.");
     view.addView(info);
     EditText one=fieldBox(view,"New PIN or unlock code",true),two=fieldBox(view,"Confirm PIN",true);
     AlertDialog d=new AlertDialog.Builder(a).setTitle(hasPin?"Change PIN unlock":"Set up PIN unlock")
       .setView(view).setNegativeButton("Cancel",null).setPositiveButton("Save",null).create();
     d.setOnShowListener(x->d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
       String value=one.getText().toString();
       boolean valid=value.length()>=4&&value.length()<=64&&value.equals(two.getText().toString());
       for(int i=0;valid&&i<value.length();i++)if(value.charAt(i)<32||!Character.isDefined(value.charAt(i)))valid=false;
       if(!valid){Toast.makeText(a,"Use 4–64 printable characters and match both entries.",1).show();return;}
       one.setText("");two.setText("");d.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(false);
       new Thread(()->{
         byte[] pepper=null,pepperId=null,oldPepperId=null;String error=null;
         try{
           PasswordData.V2Doc copy=cloneDoc();
           PasswordData.V2Wrap old=PasswordData.find(doc,PasswordData.WRAP_PIN);
           if(old!=null)oldPepperId=old.pepperId;
           pepper=PasswordData.bytes(32);pepperId=PasswordData.bytes(16);
           savePepper(pepperId,pepper);
           PasswordData.addPin(copy,value,pepper,pepperId);
           writeDoc(copy,items);
           final PasswordData.V2Doc made=copy;final byte[] oldId=oldPepperId;
           handler.post(()->{
             if(locked)return;
             doc=made;deletePepper(oldId);rememberSession();
             status.setText(hasPin?"PIN unlock changed. Use the new PIN next time.":"PIN unlock enabled on this device.");
           });
         }catch(Exception ex){if(pepperId!=null)deletePepper(pepperId);error="Could not enable PIN unlock. Check Android Keystore.";}
         finally{if(pepper!=null)Arrays.fill(pepper,(byte)0);}
         final String message=error;
         handler.post(()->{if(message!=null){Toast.makeText(a,message,1).show();d.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(true);}else d.dismiss();});
       }).start();
     }));
     show(d);
   });
 }
 void removePinAction(){
   if(PasswordData.find(doc,PasswordData.WRAP_PIN)==null)return;
   if(PasswordData.find(doc,PasswordData.WRAP_PASSWORD)==null){
     status.setText("Add a master password before removing the PIN.");return;
   }
   confirmCurrent(()->{
     new Thread(()->{
       byte[] oldId=null;String error=null;PasswordData.V2Doc copy=null;
       try{
         copy=cloneDoc();
         PasswordData.V2Wrap old=PasswordData.find(doc,PasswordData.WRAP_PIN);
         if(old!=null)oldId=old.pepperId;
         PasswordData.removePin(copy);writeDoc(copy,items);
       }catch(Exception ex){error="Could not remove the PIN.";}
       final PasswordData.V2Doc made=copy;final byte[] oldPepper=oldId;final String message=error;
       handler.post(()->{
         if(locked)return;
         if(message!=null){status.setText(message);return;}
         doc=made;deletePepper(oldPepper);rememberSession();status.setText("PIN unlock removed. Unlock with your master password.");
       });
     }).start();
   });
 }
 String autoLockLabel(){
   int seconds=autoLockSeconds();
   for(int i=0;i<AUTO_SECONDS.length;i++)if(AUTO_SECONDS[i]==seconds)return AUTO_LABELS[i];
   return AUTO_LABELS[0];
 }
 void chooseAutoLock(Button label){
   String[] names=new String[AUTO_LABELS.length];
   for(int i=0;i<names.length;i++)names[i]=AUTO_LABELS[i];
   show(new AlertDialog.Builder(a).setTitle("Automatic vault locking").setItems(names,(d,i)->{
     pref().edit().putInt("autoLock",AUTO_SECONDS[i]).commit();
     label.setText("Auto-lock: "+AUTO_LABELS[i]);
     if(autoLockSeconds()<=0)clearSession();else rememberSession();
     scheduleExpire();status.setText("Auto-lock set to "+AUTO_LABELS[i]+".");
   }).setNegativeButton("Close",null).create());
 }
 void build(Uri source){
   box.removeAllViews();box.addView(status);
   status.setText("Local only • "+("Auto-lock: "+autoLockLabel())+". Encrypted with RC16 vault protection.");
   TextView host=new TextView(a);host.setText(site.isEmpty()?"Open an HTTPS login page to save or fill.":site);box.addView(host);
   button("Import browser CSV",()->{
     Intent pick=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
     lock();
     try{a.startActivityForResult(pick,712);}catch(Exception e){Toast.makeText(a,"File picker unavailable",0).show();}
   });
   user=field("Username",false);pass=field("Password",true);
   button("Generate password",()->{
     String alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$%_-";
     StringBuilder value=new StringBuilder();
     for(int i=0;i<24;i++)value.append(alphabet.charAt(PasswordData.random.nextInt(alphabet.length())));
     pass.setText(value);status.setText("Generated. Save before using.");
   });
   button("Show / hide password",()->pass.setTransformationMethod(pass.getTransformationMethod()==null?android.text.method.PasswordTransformationMethod.getInstance():null));
   button("New login",()->{selected=-1;user.setText("");pass.setText("");});
   button("Save for current site",this::save);
   button("Fill selected login",this::fill);
   button("Delete selected login",()->{
     int index=selected;
     if(index>=0)confirm("Delete selected login?",()->{
       JSONArray next=new JSONArray();
       for(int i=0;i<items.length();i++)if(i!=index)next.put(items.opt(i));
       if(commit(next)){selected=-1;user.setText("");pass.setText("");refresh();}
     });
   });
   boolean hasPassword=PasswordData.find(doc,PasswordData.WRAP_PASSWORD)!=null;
   button(hasPassword?"Change master password":"Add master password",this::changePasswordDialog);
   button(PasswordData.find(doc,PasswordData.WRAP_PIN)!=null?"Change PIN":"Set up PIN unlock",this::changePinDialog);
   if(PasswordData.find(doc,PasswordData.WRAP_PIN)!=null)button("Remove PIN",this::removePinAction);
   Button autoButton=new Button(a);autoButton.setAllCaps(false);autoButton.setText("Auto-lock: "+autoLockLabel());
   autoButton.setOnClickListener(v->{if(!locked)chooseAutoLock(autoButton);});box.addView(autoButton);
   query=field("Search site or username",false);
   button("Search saved logins",this::refresh);
   list=new LinearLayout(a);list.setOrientation(LinearLayout.VERTICAL);box.addView(list);refresh();
   if(source!=null)read(source);else if(quickMode!=0)quickAction();
 }
 void refresh(){
   list.removeAllViews();String term=query.getText().toString().toLowerCase(Locale.ROOT);
   for(int i=0;i<items.length();i++){
     JSONArray r=items.optJSONArray(i);
     String label=r.optString(0)+"\n"+r.optString(1);
     if(!label.toLowerCase(Locale.ROOT).contains(term))continue;
     int index=i;
     Button b=new Button(a);b.setAllCaps(false);b.setText(label);list.addView(b);
     b.setOnClickListener(v->{selected=index;user.setText(r.optString(1));pass.setText(r.optString(2));
       status.setText("Selected "+r.optString(0));user.requestFocus();});
     if(list.getChildCount()>=50){status.setText("Showing first 50 matches. Refine your search.");break;}
   }
 }
 void save(){
   String u=user.getText().toString().trim(),p=pass.getText().toString();
   if(site.isEmpty()||!site.equals(PasswordData.site(a.web.getUrl()))||u.isEmpty()||p.isEmpty()||(selected>=0&&!site.equals(items.optJSONArray(selected).optString(0)))){
     status.setText("Check the site and fields. Choose New login for a different site.");return;
   }
   JSONArray next=new JSONArray();
   for(int i=0;i<items.length();i++){
     JSONArray r=items.optJSONArray(i);
     if(!site.equals(r.optString(0))||!u.equals(r.optString(1)))next.put(r);
   }
   boolean replace=next.length()!=items.length();
   next.put(new JSONArray().put(site).put(u).put(p));
   Runnable action=()->{if(commit(next)){selected=next.length()-1;status.setText("Saved locally.");refresh();if(quickMode==2)closeDialogs();}};
   if(replace)confirm("Replace saved password?",action);else action.run();
 }
 void closeDialogs(){
   for(AlertDialog d:new ArrayList<>(dialogs))d.dismiss();
 }
 int quickMode;
 void quickAction(){
   if(site.isEmpty()||!site.equals(PasswordData.site(a.web.getUrl())))return;
   query.setText(site);refresh();
   if(quickMode==1){
     int found=-1;
     for(int i=0;i<items.length();i++){
       if(!site.equals(items.optJSONArray(i).optString(0)))continue;
       if(found>=0){status.setText("Select your account below, then choose Fill.");return;}
       found=i;
     }
     if(found<0){status.setText("No matching login. Enter your login on the page and choose Save login.");return;}
     selected=found;fill();
   }else if(quickMode==2){
     a.web.evaluateJavascript("("+a.loginCode+")("+JSONObject.quote(site)+",null,null,'save')",result->{
       if(locked||!site.equals(PasswordData.site(a.web.getUrl())))return;
       try{
         JSONArray pair=new JSONArray(result);
         if(pair.length()!=2)throw new IllegalArgumentException();
         user.setText(pair.getString(0));pass.setText(pair.getString(1));
         confirm("Save this login locally for "+site+"?",this::save);
       }catch(Exception e){status.setText("Enter both fields before choosing Save login, or save manually here.");}
     });
   }
 }
 void fill(){
   JSONArray r=items.optJSONArray(selected);
   if(r==null||site.isEmpty()||!site.equals(r.optString(0))||!site.equals(PasswordData.site(a.web.getUrl()))){
     if(user==null){lock();return;}status.setText("Select a login for the current HTTPS site.");return;
   }
   try(BufferedReader in=new BufferedReader(new InputStreamReader(a.getAssets().open("fill.js"),"UTF-8"))){
     StringBuilder js=new StringBuilder("(");String line;
     while((line=in.readLine())!=null)js.append(line).append('\n');
     js.append(")(").append(JSONObject.quote(site)).append(",").append(JSONObject.quote(r.optString(1))).append(",").append(JSONObject.quote(r.optString(2))).append(")");
     closeDialogs();
     a.web.evaluateJavascript(js.toString(),value->Toast.makeText(a,"true".equals(value)?"Login filled":"No matching visible login form",0).show());
   }catch(Exception e){status.setText("Could not fill login.");}
 }
 void read(Uri uri){
   Set<String> seen=new HashSet<>();
   for(int i=0;i<items.length();i++){
     JSONArray r=items.optJSONArray(i);seen.add(r.optString(0)+"\n"+r.optString(1));
   }
   JSONArray before=items;
   status.setText("Reading export…");
   new Thread(()->{
     try(InputStream in=a.getContentResolver().openInputStream(uri)){
       PasswordData.Batch batch=PasswordData.read(in,seen);
       handler.post(()->{
         if(locked)return;
         if(batch.added.isEmpty()){status.setText("No new logins. Skipped "+batch.skipped);return;}
         confirm("Add "+batch.added.size()+" HTTPS logins? Skipped "+batch.skipped+" duplicate or unsupported rows. Existing passwords stay unchanged.",()->{
           if(items!=before){status.setText("Vault changed. Import again.");return;}
           JSONArray next=new JSONArray();
           for(int i=0;i<items.length();i++)next.put(items.opt(i));
           for(String[] r:batch.added)next.put(new JSONArray().put(r[0]).put(r[1]).put(r[2]));
           if(commit(next)){refresh();status.setText("Imported "+batch.added.size()+". Remove the unencrypted CSV after verification.");}
         });
       });
     }catch(Exception e){handler.post(()->status.setText("Choose a UTF-8 CSV under 8 MB with url, username and password columns."));}
   }).start();
 }
}
