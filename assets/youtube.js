// Copyright © 2026 Randall Coulter — GPL-3.0
(() => {
  'use strict';
  const hosts = new Set(['www.youtube.com','youtube.com','m.youtube.com','music.youtube.com','www.youtube-nocookie.com','youtube-nocookie.com']);
  if (location.protocol !== 'https:' || !hosts.has(location.hostname) || window.__aegisVideo062) return;
  Object.defineProperty(window,'__aegisVideo062',{value:true});
  const nativeDefine=Object.defineProperty;
  const AD_KEYS=['adPlacements','playerAds','adSlots','adBreaks'];
  const AD_RENDERERS=new Set(['promotedSparklesWebRenderer','promotedSparklesTextRenderer',
    'promotedSparklesTextSearchRenderer','promotedVideoRenderer','displayAdRenderer',
    'adSlotRenderer','inFeedAdLayoutRenderer','actionCompanionAdRenderer',
    'companionAdRenderer','adActionCompanionAdRenderer','promotedVideoRenderer',
    'compactPromotedVideoRenderer','compactVideoRendererPromoted',
    'searchPyvRenderer','bannerPromoRenderer','brandVideoShelfRenderer',
    'brandVideoSingletonRenderer','videoMastheadAdV3Renderer','mastheadAdV3Renderer',
    'adSlotAndLayoutRenderer','playerLegacyDesktopWatchAdsRenderer']);
  function clean(player) {
    if (!player || typeof player !== 'object' || !(player.videoDetails || player.streamingData)) return false;
    let changed = false;
    // Leave playback heartbeat/config objects alone. They drive YouTube's
    // player state machine; removing pieces there can make an ad run without
    // its skip controls. Only clear the explicit ad break/slot lists.
    for (const key of AD_KEYS) {
      if (Array.isArray(player[key]) && player[key].length) {
        try { player[key] = []; changed = true; } catch (_) {}
      }
    }
    return changed;
  }
  function isAdItem(item) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) return false;
    const keys=Object.keys(item);
    if (!keys.length) return false;
    if (keys.every(k=>AD_RENDERERS.has(k)||k==='trackingParams')) return true;
    if (keys.length===1 && (keys[0]==='richItemRenderer'||keys[0]==='richSectionRenderer')) {
      const c=item[keys[0]];
      if (!c || typeof c!=='object') return false;
      const inner=c.content??c.contents;
      if (Array.isArray(inner)) return inner.length>0 && inner.every(isAdItem);
      if (inner && typeof inner==='object') {
        const vals=Object.values(inner);
        return isAdItem(inner) || (vals.length===1 && isAdItem(vals[0]));
      }
    }
    return false;
  }
  function prune(node, depth) {
    if (!node || typeof node!=='object' || depth>40) return false;
    let changed=false;
    if (Array.isArray(node)) {
      for (let i=node.length-1; i>=0; i--) {
        if (isAdItem(node[i])) { node.splice(i,1); changed=true; continue; }
        if (prune(node[i], depth+1)) changed=true;
      }
      return changed;
    }
    for (const key of Object.keys(node)) {
      if (AD_RENDERERS.has(key)) {
        try { delete node[key]; changed=true; } catch (_) {}
        continue;
      }
      if (AD_KEYS.includes(key)) {
        if (Array.isArray(node[key]) && node[key].length) {
          try { node[key]=[]; changed=true; } catch (_) {}
        }
        continue;
      }
      if (prune(node[key], depth+1)) changed=true;
    }
    return changed;
  }
  function filter(obj, deep) {
    let changed = clean(obj);
    if (obj && typeof obj === 'object') {
      if (clean(obj.player)) changed=true;
      if (clean(obj.response?.player)) changed=true;
      if (clean(obj.response?.playerResponse)) changed=true;
      if (clean(obj.playerResponse)) changed = true;
      if (Array.isArray(obj.playerResponses)) for (const p of obj.playerResponses) {
        if (clean(p)) changed=true;
      }
      if (Array.isArray(obj)) for (const part of obj) {
        if (clean(part?.response?.playerResponse)) changed=true;
        if (part && clean(part.playerResponse)) changed = true;
      }
    }
    if (deep && prune(obj,0)) changed=true;
    return changed;
  }
  // Initial player and page data on full navigations and late injections.
  function sanitize(name,value) {
    if (name==='ytInitialPlayerResponse') clean(value);
    prune(value,0);
  }
  function guardInitial(name) {
    let desc;
    try { desc=Object.getOwnPropertyDescriptor(window,name); } catch (_) { desc=null; }
    if (desc && desc.configurable===false) {
      try { sanitize(name,window[name]); } catch (_) {}
      return;
    }
    let value;
    try { value=window[name]; } catch (_) { value=undefined; }
    try { sanitize(name,value); } catch (_) {}
    try {
      nativeDefine.call(Object,window,name,{configurable:true,enumerable:true,
        get(){return value;},
        set(data){try{sanitize(name,data);}catch(_){ };value=data;}
      });
    } catch (_) {}
  }
  function initial() {
    guardInitial('ytInitialPlayerResponse');
    guardInitial('ytInitialData');
  }
  function cleanInitial() {
    try {
      const player=window.ytInitialPlayerResponse;
      if (player) sanitize('ytInitialPlayerResponse',player);
      const data=window.ytInitialData;
      if (data) prune(data,0);
    } catch (_) {}
    // Some player builds define a plain data property and replace our
    // accessor. Put the guard back and clean the current value as well.
    try {
      const d=Object.getOwnPropertyDescriptor(window,'ytInitialPlayerResponse');
      if (!d || (!d.get && !d.set)) guardInitial('ytInitialPlayerResponse');
      const n=Object.getOwnPropertyDescriptor(window,'ytInitialData');
      if (!n || (!n.get && !n.set)) guardInitial('ytInitialData');
    } catch (_) {}
  }
  initial();
  // YouTube may define initial data directly instead of assigning it.
  try {
    Object.defineProperty=function(target,key,descriptor){
      if (target===window && (key==='ytInitialPlayerResponse' || key==='ytInitialData')) {
        try {
          if (descriptor && Object.prototype.hasOwnProperty.call(descriptor,'value')) {
            sanitize(key,descriptor.value);
            if (descriptor.configurable!==false) {
              let value=descriptor.value;
              return nativeDefine.call(Object,target,key,{configurable:true,
                enumerable:descriptor.enumerable!==false,
                get(){return value;},
                set(data){try{sanitize(key,data);}catch(_){ }value=data;}
              });
            }
          }
        } catch (_) {}
      }
      return nativeDefine.call(Object,target,key,descriptor);
    };
  } catch (_) {}
  function jsonText(text,deep) {
    const prefix=text.startsWith(")]}'") ? text.slice(0,4) : '';
    const data=JSON.parse(text.slice(prefix.length));
    if (!filter(data,deep)) return null;
    return prefix+JSON.stringify(data);
  }
  // Restrict response handling to YouTube's metadata, never media files.
  const nativeFetch=window.fetch;
  if (nativeFetch) window.fetch=async function(...args) {
    const response=await Reflect.apply(nativeFetch,this,args);
    try {
      if (!response.ok || !response.url) return response;
      const u=new URL(response.url);
      if (u.origin!==location.origin || !/^\/youtubei\/v1\/(player|next)$/.test(u.pathname)) return response;
      if (!(response.headers.get('content-type')||'').includes('json')) return response;
      const text=await response.clone().text();
      const filtered=jsonText(text,u.pathname.endsWith('/next'));
      if (filtered===null) return response;
      const headers=new Headers(response.headers);
      headers.delete('content-length');headers.delete('content-encoding');
      const out=new Response(filtered,{status:response.status,statusText:response.statusText,headers});
      Object.defineProperty(out,'url',{value:response.url});
      return out;
    } catch (_) {return response;}
  };
  // Early player initialization can use XMLHttpRequest rather than fetch.
  if (typeof XMLHttpRequest!=='undefined' && XMLHttpRequest.prototype) {
    const proto=XMLHttpRequest.prototype;
    const nativeOpen=proto.open,nativeSend=proto.send;
    proto.open=function(method,url,...rest){
      this.__aevoraYTAdFilter=false;
      try {
        const u=new URL(String(url),location.href);
        if (u.origin===location.origin && /^\/youtubei\/v1\/(player|next)$/.test(u.pathname)) {
          this.__aevoraYTAdFilter=true;
          this.__aevoraYTNext=u.pathname.endsWith('/next');
        }
      } catch (_) {}
      return nativeOpen.call(this,method,url,...rest);
    };
    proto.send=function(...args){
      if (this.__aevoraYTAdFilter && !this.__aevoraXHRHooked) {
        this.__aevoraXHRHooked=true;
        try {
          const textDesc=Object.getOwnPropertyDescriptor(proto,'responseText');
          if (textDesc && textDesc.get) nativeDefine.call(Object,this,'responseText',{configurable:true,get(){
            const raw=textDesc.get.call(this);
            try{const out=jsonText(raw,this.__aevoraYTNext);if(out!==null)return out;}catch(_){}
            return raw;
          }});
          const responseDesc=Object.getOwnPropertyDescriptor(proto,'response');
          if (responseDesc && responseDesc.get) nativeDefine.call(Object,this,'response',{configurable:true,get(){
            const raw=responseDesc.get.call(this);
            try{if(this.responseType==='json' && raw && typeof raw==='object')filter(raw,this.__aevoraYTNext);}catch(_){}
            return raw;
          }});
        } catch (_) {}
      }
      return nativeSend.apply(this,args);
    };
  }
  // Only alter media inside a player explicitly marked as playing an ad.
  let active=null,timer=0;
  const clicked=new WeakMap();
  function restore(){
    if(!active)return;
    const {video,muted,rate,badge,fast}=active;
    active=null;
    clearInterval(timer);
    try{video.removeAttribute('data-aegis-ad');}catch(_){}
    try{badge.remove();}catch(_){}
    // Always restore the speed captured before the ad. YouTube can reset
    // playbackRate to 1 while switching between ad and content.
    if(fast && Number.isFinite(rate) && rate>0){
      try{video.playbackRate=rate;}catch(_){}
    }
    if(!muted && video.muted){
      try{video.muted=false;}catch(_){}
    }
  }
  function currentVideoId(){
    try {
      const u=new URL(location.href);
      const v=u.searchParams.get('v');
      if(v)return v;
      const m=u.pathname.match(/^\/(?:embed|shorts|live|v)\/([A-Za-z0-9_-]{6,})/);
      return m?m[1]:null;
    } catch (_) {return null;}
  }
  function suppress(player,video){
    if(!active){
      const badge=document.createElement('span');
      badge.textContent='Aevora • Ad handling';
      badge.style.cssText='position:absolute;top:12px;left:12px;pointer-events:none;z-index:40;background:#101d26;color:#67e2c5;padding:7px 12px;border-radius:6px;font:14px sans-serif';
      active={video,badge,rate:video.playbackRate,muted:video.muted,fast:false};
      video.setAttribute('data-aegis-ad','watch');
      player.appendChild(badge);
      timer=setInterval(skip,250);
    }
    if(!video.muted)video.muted=true;
    // Avoid seeking and never hide an ad unless it is a separate short clip
    // that we can safely finish quickly. Unskippable or unknown ads stay
    // visible and keep their YouTube Skip Ad control.
    let details=window.ytInitialPlayerResponse?.videoDetails;
    if(!details && typeof player.getVideoData==='function'){
      try{details=player.getVideoData();}catch(_){}
    }
    const id=currentVideoId();
    const contentId=details?.videoId || details?.video_id;
    const contentLength=Number(details?.lengthSeconds ?? details?.length_seconds);
    if(!active.fast && id && contentId===id && video.readyState>=1 &&
       video.duration>0 && Number.isFinite(video.duration) && video.duration<=120 &&
       contentLength>video.duration+5){
      try{
        video.playbackRate=16;
        active.fast=true;
        video.setAttribute('data-aegis-ad','fast');
        badge.textContent='Aevora • Ad muted';
      }catch(_){}
    }
  }
  function usable(b){
    if (b.closest?.('[hidden],[inert],[aria-hidden="true"],[aria-disabled="true"]') || b.disabled || b.getAttribute('aria-disabled')==='true' || !b.getClientRects().length) return false;
    const style=getComputedStyle(b);
    return style.visibility==='visible' && style.pointerEvents!=='none' && style.opacity!=='0';
  }
  function press(b) {
    const now=Date.now();
    if(clicked.has(b) && now-clicked.get(b)<900)return false;
    clicked.set(b,now);b.click();return true;
  }
  const SKIP_SELECTOR='button.ytp-skip-ad-button,button.ytp-ad-skip-button,button.ytp-ad-skip-button-modern,button.ytp-ad-skip-button-slot,button.ytp-ad-skip-button-mobile,button.ytp-skip-ad-button-mobile,button.ytp-skip-ad-button-modern,.ytp-ad-skip-button-container button,.ytp-skip-ad-button-container button,.ytp-skip-ad-button[role="button"],.ytp-ad-skip-button-modern[role="button"],ytm-skip-ad-button-renderer button,ytm-ad-skip-button-renderer button,.ytp-ad-skip-button-slot button,button.ytp-ad-skip-button-v2,button.ytp-skip-ad-button-v2,ytm-skip-ad-renderer button,.ytp-ad-skip-button-modern button,button.ytp-ad-skip-button-slot button';
  function findSkip(player){
    for (const b of player.querySelectorAll(SKIP_SELECTOR)) {
      if (usable(b)) return b;
    }
    for (const b of player.querySelectorAll('button,[role="button"]')) {
      const text=((b.className && typeof b.className==='string' ? b.className : '')+' '+
                  (b.getAttribute('aria-label')||'')+' '+(b.textContent||'')).toLowerCase();
      if (!/skip/.test(text) || /skip (navigation|intro)/.test(text)) continue;
      if (usable(b)) return b;
    }
    return null;
  }
  function skip() {
    const player=document.querySelector('#movie_player.ad-showing, .html5-video-player.ad-showing, .html5-video-player.ad-interrupting');
    const video=player?.querySelector('video.html5-main-video') || player?.querySelector('video');
    if(active && (active.video!==video || !player?.contains(active.badge)))restore();
    if(!player)return;
    if(video)suppress(player,video);
    const skipButton=findSkip(player);
    if(skipButton) press(skipButton);
    for (const b of player.querySelectorAll('.ytp-ad-overlay-close-button,.ytp-ad-overlay-close-container,.ytp-ad-image-overlay .ytp-ad-overlay-close-button')) {
      if (!usable(b)) continue;
      press(b);break;
    }
  }
  function start(){
    if (document.createElement && document.documentElement) {
      const style=document.createElement('style');
      // Never hide the whole ad player overlay: it contains YouTube's Skip Ad
      // controls. Hide only ad creative/overlay pieces and keep controls usable.
      style.textContent='video[data-aegis-ad="fast"]{opacity:0!important}ytm-promoted-sparkles-web-renderer,ytm-in-feed-ad-layout-renderer,ytm-display-ad-renderer,ytd-promoted-sparkles-text-search-renderer,ytm-promoted-video-renderer,ytd-ad-slot-renderer,ytd-action-companion-ad-renderer,ytm-companion-ad-renderer,ytd-statement-banner-renderer[is-ad],ytd-in-feed-ad-layout-renderer,ytm-ad-slot-renderer,ytd-companion-slot-renderer,ytd-display-ad-renderer,ytd-promoted-sparkles-web-renderer,ytd-promoted-video-renderer,ytd-search-pyv-renderer,ytd-banner-promo-renderer,ytd-brand-video-shelf-renderer,ytd-brand-video-singleton-renderer,ytd-video-masthead-ad-v3-renderer,#masthead-ad,.ytp-ad-text-overlay,.ytp-ad-image-overlay,.ytp-ad-overlay-slot,.ytp-paid-content-overlay,.ytp-ad-player-overlay-instream-info,.ytp-ad-persistent-progress-bar-container,ytmusic-mealbar-promo-renderer,ytmusic-you-there-renderer{display:none!important}';
      style.textContent+=' .ytp-ad-skip-button,.ytp-skip-ad-button,.ytp-ad-skip-button-modern,.ytp-skip-ad-button-modern,.ytp-ad-skip-button-slot,ytm-skip-ad-button-renderer{pointer-events:auto!important;visibility:visible!important}';
      document.documentElement.appendChild(style);
    }
    document.addEventListener('playing',skip,true);
    document.addEventListener('loadedmetadata',skip,true);
    document.addEventListener('durationchange',skip,true);
    document.addEventListener('emptied',e=>{if(active?.video===e.target)restore();},true);
    document.addEventListener('ended',e=>{if(active?.video===e.target)restore();},true);
    window.addEventListener('pagehide',restore);
    window.addEventListener('pageshow',()=>{cleanInitial();skip();});
    document.addEventListener('yt-navigate-start',()=>{cleanInitial();skip();});
    document.addEventListener('yt-navigate-finish',()=>{cleanInitial();skip();});
    document.addEventListener('yt-page-data-updated',()=>{cleanInitial();skip();});
    document.addEventListener('yt-player-updated',()=>{cleanInitial();skip();});
    document.addEventListener('DOMContentLoaded',()=>{cleanInitial();skip();},{once:true});
    skip();
    // Cover the first player startup before any navigation or player event.
    let readiness=0;
    const early=setInterval(()=>{cleanInitial();readiness++;if(readiness>=60)clearInterval(early);},250);
    let pending=false;
    const observer=new MutationObserver(records=>{
      if(!active && records.length){
        const player=document.querySelector('#movie_player,.html5-video-player');
        const relevant=records.some(r=>{
          if(r.type==='attributes') return !!r.target.closest?.('#movie_player,.html5-video-player');
          if(r.type==='childList'){
            if(player) return true;
            return [...r.addedNodes,...r.removedNodes].some(n=>n.nodeType===1 && (
              n.matches?.('#movie_player,.html5-video-player,[class*="ad-"],[class*="ad_"],ytd-companion-slot-renderer,ytd-ad-slot-renderer,ytd-promoted-sparkles-web-renderer,ytd-promoted-video-renderer,ytm-promoted-video-renderer,ytm-promoted-sparkles-web-renderer') ||
              n.querySelector?.('#movie_player,.html5-video-player,[class*="ad-"],ytd-companion-slot-renderer,ytd-ad-slot-renderer')));
          }
          return false;
        });
        if(!relevant) return;
      }
      if(active && (!active.video.isConnected || !active.video.closest('.ad-showing,.ad-interrupting')))restore();
      if(pending)return;
      pending=true;
      setTimeout(()=>{pending=false;skip();},30);
    });
    observer.observe(document.documentElement,{subtree:true,childList:true,attributes:true,attributeFilter:['class','disabled','aria-disabled','hidden','inert','aria-hidden']});
  }
  if(document.documentElement)start();else document.addEventListener('DOMContentLoaded',start,{once:true});
})();
