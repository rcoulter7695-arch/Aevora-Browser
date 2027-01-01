package org.aegis.preview;
import java.io.*;
import java.util.*;
public class PasswordDataTest{
 public static void main(String[] a)throws Exception{
   byte[] salt=PasswordData.bytes(16),key=PasswordData.derive("test passphrase here".toCharArray(),salt);
   byte[] raw=PasswordData.seal(key,salt,new byte[]{1,2});
   assert Arrays.equals(PasswordData.open(key,raw),new byte[]{1,2});
   raw[30]^=1;
   try{PasswordData.open(key,raw);throw new AssertionError();}catch(javax.crypto.AEADBadTagException expected){}
   String csv="\ufeffname,url,username,password,note\r\nx,https://Example.org/login,alice,\"a,b\"\"c\",\"multi\nline\"\r\nx,https://example.org/,alice,new,\nx,http://example.org/,bob,p,\n";
   PasswordData.Batch b=PasswordData.read(new ByteArrayInputStream(csv.getBytes("UTF-8")),new HashSet<>());
   assert b.added.size()==1&&b.skipped==2&&b.added.get(0)[2].equals("a,b\"c");
   assert PasswordData.site("https://user@example.org").isEmpty();
   byte[] items="[[\"https://example.org\",\"alice\",\"secret\"]]".getBytes("UTF-8");
   byte[] pepper=PasswordData.bytes(32), pepperId=PasswordData.bytes(16);
   PasswordData.V2Doc doc=PasswordData.newV2(items,"master passphrase 1234","1234",pepper,pepperId);
   byte[] v2=PasswordData.serialize(doc);
   assert PasswordData.isV2(v2);
   assert Arrays.equals(PasswordData.unlockPassword(v2,"master passphrase 1234").items,items);
   assert Arrays.equals(PasswordData.unlockPin(v2,"1234",pepper).items,items);
   try{PasswordData.unlockPassword(v2,"wrong passphrase 0000");throw new AssertionError();}catch(javax.crypto.AEADBadTagException expected){}
   try{PasswordData.unlockPin(v2,"0000",pepper);throw new AssertionError();}catch(javax.crypto.AEADBadTagException expected){}
   // Copied vault without the Keystore-wrapped pepper cannot test guesses.
   try{PasswordData.unlockPin(v2,"1234",PasswordData.bytes(32));throw new AssertionError();}catch(javax.crypto.AEADBadTagException expected){}
   byte[] tampered=Arrays.copyOf(v2,v2.length);tampered[30]^=1;
   try{PasswordData.unlockPassword(tampered,"master passphrase 1234");throw new AssertionError();}catch(Exception expected){}
   PasswordData.addPassword(doc,"second master passphrase 5678");
   byte[] changed=PasswordData.serialize(doc);
   try{PasswordData.unlockPassword(changed,"master passphrase 1234");throw new AssertionError();}catch(javax.crypto.AEADBadTagException expected){}
   assert Arrays.equals(PasswordData.unlockPassword(changed,"second master passphrase 5678").items,items);
   byte[] newPepper=PasswordData.bytes(32), newId=PasswordData.bytes(16);
   PasswordData.addPin(doc,"4321",newPepper,newId);byte[] repinned=PasswordData.serialize(doc);
   assert Arrays.equals(PasswordData.unlockPin(repinned,"4321",newPepper).items,items);
   try{PasswordData.unlockPin(repinned,"1234",pepper);throw new AssertionError();}catch(javax.crypto.AEADBadTagException expected){}
   PasswordData.removePin(doc);byte[] noPin=PasswordData.serialize(doc);
   try{PasswordData.unlockPin(noPin,"4321",newPepper);throw new AssertionError();}catch(Exception expected){}
   assert Arrays.equals(PasswordData.unlockPassword(noPin,"second master passphrase 5678").items,items);
   // PIN-only vault cannot remove the last PIN without a password backup.
   PasswordData.V2Doc pinOnly=PasswordData.newV2(items,null,"1234",pepper,pepperId);
   try{PasswordData.removePin(pinOnly);throw new AssertionError();}catch(IllegalArgumentException expected){}
   System.out.println("Java crypto, v2 vault and import tests passed");
 }
}
