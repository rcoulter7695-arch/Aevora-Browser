// Copyright © 2026 Randall Coulter — GPL-3.0
package org.aegis.preview;
import java.io.*;
import java.net.URI;
import java.nio.*;
import java.nio.charset.*;
import java.security.*;
import java.util.*;
import javax.crypto.*;
import javax.crypto.spec.*;

final class PasswordData {
 static final SecureRandom random=new SecureRandom();
 static byte[] bytes(int n){byte[] b=new byte[n];random.nextBytes(b);return b;}
 static byte[] derive(char[] pass,byte[] salt)throws Exception{
   PBEKeySpec spec=new PBEKeySpec(pass,salt,600000,256);
   try{return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).getEncoded();}
   finally{Arrays.fill(pass,'\0');spec.clearPassword();}
 }
 static byte[] seal(byte[] key,byte[] salt,byte[] data)throws Exception{
   byte[] nonce=bytes(12);
   Cipher c=Cipher.getInstance("AES/GCM/NoPadding");
   c.init(Cipher.ENCRYPT_MODE,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,nonce));
   return ByteBuffer.allocate(44+data.length).put(salt).put(nonce).put(c.doFinal(data)).array();
 }
 static byte[] open(byte[] key,byte[] raw)throws Exception{
   Cipher c=Cipher.getInstance("AES/GCM/NoPadding");
   c.init(Cipher.DECRYPT_MODE,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,raw,16,12));
   return c.doFinal(raw,28,raw.length-28);
 }

 // --- RC16 vault format v2 ---------------------------------------------
 // A random 256-bit vault key encrypts saved logins.  Password and PIN
 // wrappers protect that key.  PIN wrapping mixes a random pepper that is
 // wrapped by the Android Keystore, so a copied vault file cannot be
 // brute-forced offline with a four-digit PIN.
 static final byte[] V2_MAGIC="AEVORA-PWv2\0".getBytes(StandardCharsets.US_ASCII);
 static final int V2_ITERATIONS=600000;
 static final int WRAP_PASSWORD=1,WRAP_PIN=2;
 static final class V2Wrap {
   int mode; int iterations; byte[] salt; byte[] pepperId; byte[] blob;
 }
 static final class V2Doc {
   byte[] id; byte[] data; byte[] rk; byte[] items;
   ArrayList<V2Wrap> wraps=new ArrayList<>();
 }
 static byte[] concat(byte[]... parts){
   int n=0;for(byte[] p:parts)n+=p.length;
   ByteBuffer b=ByteBuffer.allocate(n);
   for(byte[] p:parts)b.put(p);
   return b.array();
 }
 static byte[] aadData(byte[] id){return concat(V2_MAGIC,id);}
 static byte[] aadWrap(int mode,byte[] id,int iterations){
   return concat(V2_MAGIC,new byte[]{(byte)mode},id,ByteBuffer.allocate(4).putInt(iterations).array());
 }
 static boolean isV2(byte[] raw){
   if(raw==null||raw.length<V2_MAGIC.length+2)return false;
   for(int i=0;i<V2_MAGIC.length;i++)if(raw[i]!=V2_MAGIC[i])return false;
   return true;
 }
 static byte[] gcmEncrypt(byte[] key,byte[] data,byte[] aad)throws Exception{
   byte[] nonce=bytes(12);
   Cipher c=Cipher.getInstance("AES/GCM/NoPadding");
   c.init(Cipher.ENCRYPT_MODE,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,nonce));
   c.updateAAD(aad);
   byte[] body=c.doFinal(data);
   return concat(nonce,body);
 }
 static byte[] gcmDecrypt(byte[] key,byte[] blob,byte[] aad)throws Exception{
   if(blob==null||blob.length<28)throw new AEADBadTagException();
   Cipher c=Cipher.getInstance("AES/GCM/NoPadding");
   c.init(Cipher.DECRYPT_MODE,new SecretKeySpec(key,"AES"),new GCMParameterSpec(128,blob,0,12));
   c.updateAAD(aad);
   return c.doFinal(blob,12,blob.length-12);
 }
 static byte[] pbkdf2(String secret,byte[] salt,int iterations)throws Exception{
   PBEKeySpec spec=new PBEKeySpec(secret.toCharArray(),salt,iterations,256);
   try{return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).getEncoded();}
   finally{spec.clearPassword();}
 }
 static byte[] pinKey(String pin,byte[] salt,int iterations,byte[] pepper)throws Exception{
   if(pepper==null||pepper.length!=32)throw new IllegalArgumentException("PIN key unavailable");
   Mac mac=Mac.getInstance("HmacSHA256");
   mac.init(new SecretKeySpec(pepper,"HmacSHA256"));
   return mac.doFinal(pbkdf2(pin,salt,iterations));
 }
 static V2Wrap passwordWrap(byte[] rk,String password,byte[] id)throws Exception{
   V2Wrap w=new V2Wrap();w.mode=WRAP_PASSWORD;w.iterations=V2_ITERATIONS;w.salt=bytes(16);
   w.pepperId=new byte[16];
   byte[] key=pbkdf2(password,w.salt,w.iterations);
   w.blob=gcmEncrypt(key,rk,aadWrap(w.mode,id,w.iterations));
   return w;
 }
 static V2Wrap pinWrap(byte[] rk,String pin,byte[] id,byte[] pepper,byte[] pepperId)throws Exception{
   if(pepperId==null||pepperId.length!=16)throw new IllegalArgumentException("Invalid PIN key id");
   V2Wrap w=new V2Wrap();w.mode=WRAP_PIN;w.iterations=V2_ITERATIONS;w.salt=bytes(16);
   w.pepperId=Arrays.copyOf(pepperId,16);
   byte[] key=pinKey(pin,w.salt,w.iterations,pepper);
   w.blob=gcmEncrypt(key,rk,aadWrap(w.mode,id,w.iterations));
   return w;
 }
 static V2Doc newV2(byte[] itemsJson,String password,String pin,byte[] pepper,byte[] pepperId)throws Exception{
   V2Doc d=new V2Doc();d.id=bytes(16);d.rk=bytes(32);d.items=itemsJson;
   d.data=gcmEncrypt(d.rk,itemsJson,aadData(d.id));
   if(password!=null)d.wraps.add(passwordWrap(d.rk,password,d.id));
   if(pin!=null)d.wraps.add(pinWrap(d.rk,pin,d.id,pepper,pepperId));
   if(d.wraps.isEmpty())throw new IllegalArgumentException("Protection required");
   return d;
 }
 static void addPassword(V2Doc d,String password)throws Exception{
   for(int i=d.wraps.size()-1;i>=0;i--)if(d.wraps.get(i).mode==WRAP_PASSWORD)d.wraps.remove(i);
   d.wraps.add(passwordWrap(d.rk,password,d.id));
 }
 static V2Wrap addPin(V2Doc d,String pin,byte[] pepper,byte[] pepperId)throws Exception{
   for(int i=d.wraps.size()-1;i>=0;i--)if(d.wraps.get(i).mode==WRAP_PIN)d.wraps.remove(i);
   V2Wrap w=pinWrap(d.rk,pin,d.id,pepper,pepperId);d.wraps.add(w);return w;
 }
 static void removePin(V2Doc d)throws Exception{
   boolean password=false;
   for(int i=d.wraps.size()-1;i>=0;i--)if(d.wraps.get(i).mode==WRAP_PIN)d.wraps.remove(i);
   for(V2Wrap w:d.wraps)if(w.mode==WRAP_PASSWORD)password=true;
   if(!password)throw new IllegalArgumentException("Add a master password before removing the PIN");
 }
 static V2Wrap find(V2Doc d,int mode){
   for(V2Wrap w:d.wraps)if(w.mode==mode)return w;
   return null;
 }
 static V2Doc openV2(byte[] raw)throws Exception{
   if(!isV2(raw))throw new IOException("Not a v2 vault");
   DataInputStream in=new DataInputStream(new ByteArrayInputStream(raw,V2_MAGIC.length,raw.length-V2_MAGIC.length));
   if(in.readUnsignedByte()!=2)throw new IOException("Unsupported vault version");
   V2Doc d=new V2Doc();
   d.id=readExact(in,16);
   d.data=readBlob(in);
   int count=in.readUnsignedByte();
   if(count<1||count>2)throw new IOException("Invalid vault");
   boolean[] seen=new boolean[3];
   for(int i=0;i<count;i++){
     V2Wrap w=new V2Wrap();
     w.mode=in.readUnsignedByte();
     if(w.mode!=WRAP_PASSWORD&&w.mode!=WRAP_PIN)throw new IOException("Invalid vault");
     if(seen[w.mode])throw new IOException("Invalid vault");
     seen[w.mode]=true;
     w.iterations=in.readInt();
     if(w.iterations<100000||w.iterations>10000000)throw new IOException("Invalid vault");
     w.salt=readExact(in,16);
     w.pepperId=readExact(in,16);
     w.blob=readBlob(in);
     if(w.blob.length<60||w.blob.length>256)throw new IOException("Invalid vault");
     d.wraps.add(w);
   }
   if(in.available()!=0)throw new IOException("Invalid vault");
   return d;
 }
 static byte[] readBlob(DataInputStream in)throws IOException{
   int length=in.readInt();
   if(length<0||length>100000000)throw new IOException("Invalid vault");
   return readExact(in,length);
 }
 static byte[] readExact(DataInputStream in,int length)throws IOException{
   byte[] out=new byte[length];in.readFully(out);return out;
 }
 static byte[] serialize(V2Doc d)throws Exception{
   ByteArrayOutputStream bytes=new ByteArrayOutputStream();
   DataOutputStream out=new DataOutputStream(bytes);
   out.write(V2_MAGIC);out.writeByte(2);out.write(d.id);
   out.writeInt(d.data.length);out.write(d.data);
   out.writeByte(d.wraps.size());
   for(V2Wrap w:d.wraps){
     out.writeByte(w.mode);out.writeInt(w.iterations);out.write(w.salt);
     out.write(w.pepperId==null?new byte[16]:w.pepperId);
     out.writeInt(w.blob.length);out.write(w.blob);
   }
   out.flush();
   return bytes.toByteArray();
 }
 static byte[] unwrap(V2Doc d,V2Wrap w,String secret,byte[] pepper)throws Exception{
   byte[] key=w.mode==WRAP_PIN?pinKey(secret,w.salt,w.iterations,pepper):pbkdf2(secret,w.salt,w.iterations);
   byte[] rk=gcmDecrypt(key,w.blob,aadWrap(w.mode,d.id,w.iterations));
   if(rk.length!=32)throw new AEADBadTagException();
   return rk;
 }
 static V2Doc unlockPassword(byte[] raw,String password)throws Exception{
   V2Doc d=openV2(raw);
   V2Wrap w=find(d,WRAP_PASSWORD);
   if(w==null)throw new AEADBadTagException();
   d.rk=unwrap(d,w,password,null);
   d.items=gcmDecrypt(d.rk,d.data,aadData(d.id));
   return d;
 }
 static V2Doc unlockPin(byte[] raw,String pin,byte[] pepper)throws Exception{
   V2Doc d=openV2(raw);
   V2Wrap w=find(d,WRAP_PIN);
   if(w==null)throw new AEADBadTagException();
   d.rk=unwrap(d,w,pin,pepper);
   d.items=gcmDecrypt(d.rk,d.data,aadData(d.id));
   return d;
 }
 static void openWithKey(V2Doc d,byte[] rk)throws Exception{
   d.rk=rk;d.items=gcmDecrypt(rk,d.data,aadData(d.id));
 }
 static byte[] itemsFor(V2Doc d,byte[] rk,byte[] itemsJson)throws Exception{
   return gcmEncrypt(rk,itemsJson,aadData(d.id));
 }

 static String hex(byte[] data){
   StringBuilder out=new StringBuilder(data.length*2);
   for(byte b:data)out.append(String.format(Locale.ROOT,"%02x",b&255));
   return out.toString();
 }
 static byte[] unhex(String text){
   if(text==null||(text.length()&1)!=0)throw new IllegalArgumentException();
   byte[] out=new byte[text.length()/2];
   for(int i=0;i<out.length;i++){
     int hi=Character.digit(text.charAt(i*2),16),lo=Character.digit(text.charAt(i*2+1),16);
     if(hi<0||lo<0)throw new IllegalArgumentException();
     out[i]=(byte)((hi<<4)|lo);
   }
   return out;
 }
 static byte[] openItems(byte[] key,byte[] raw)throws Exception{
   if(isV2(raw)){V2Doc d=openV2(raw);openWithKey(d,key);return d.items;}
   return open(key,raw);
 }
 static String site(String url){
   try{
     URI u=new URI(url);
     String host=u.getHost();
     if(!"https".equalsIgnoreCase(u.getScheme())||u.getRawUserInfo()!=null||host==null||u.getPort()>65535)return "";
     return "https://"+host.toLowerCase(Locale.ROOT)+(u.getPort()<0||u.getPort()==443?"":":"+u.getPort());
   }catch(Exception e){return "";}
 }
 static final class Batch{
   int skipped;
   List<String[]> added=new ArrayList<>();
 }
 static Batch read(InputStream input,Set<String> seen)throws Exception{
   ByteArrayOutputStream raw=new ByteArrayOutputStream();
   byte[] buffer=new byte[8192];int n;
   while((n=input.read(buffer))!=-1){
     if(n+raw.size()>8000000)throw new IOException();
     raw.write(buffer,0,n);
   }
   String csv=StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(raw.toByteArray())).toString();
   Batch batch=new Batch();
   ArrayList<String> fields=new ArrayList<>();
   StringBuilder field=new StringBuilder();
   int size=0,s=-1,u=-1,p=-1;
   boolean quoted=false,closed=false;
   for(int i=csv.startsWith("\ufeff")?1:0;i<=csv.length();i++){
     char ch=i==csv.length()?'\n':csv.charAt(i);
     if(quoted){
       if(ch!='"')field.append(ch);
       else if(i+1<csv.length()&&csv.charAt(i+1)=='"'){field.append('"');i++;}
       else{quoted=false;closed=true;}
       continue;
     }
     if(ch==','||ch=='\r'||ch=='\n'){
       if(fields.size()>256)throw new IOException();
       fields.add(field.toString());field.setLength(0);closed=false;
       if(ch==',')continue;
       if(fields.size()==1&&fields.get(0).isEmpty()){fields.clear();continue;}
       if(size==0){
         size=fields.size();
         for(int j=0;j<size;j++)fields.set(j,fields.get(j).trim().toLowerCase(Locale.ROOT));
         s=fields.indexOf("url");u=fields.indexOf("username");p=fields.indexOf("password");
         if(s<0||u<0||p<0)throw new IOException();
       }else if(fields.size()!=size)batch.skipped++;
       else{
         String host=site(fields.get(s)),user=fields.get(u),pass=fields.get(p);
         if(host.isEmpty()||user.trim().isEmpty()||user.indexOf('\n')>=0||user.indexOf('\r')>=0||user.indexOf(0)>=0||pass.isEmpty()||!seen.add(host+"\n"+user))batch.skipped++;
         else batch.added.add(new String[]{host,user,pass});
       }
       fields.clear();
     }else if(closed)throw new IOException();
     else if(ch=='"'&&field.length()==0)quoted=true;
     else field.append(ch);
   }
   if(quoted||size==0)throw new IOException();
   return batch;
 }
}
