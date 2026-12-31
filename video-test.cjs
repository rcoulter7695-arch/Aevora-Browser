const assert=require('node:assert/strict');
const fs=require('node:fs');
global.window=global;
global.document={addEventListener(){}};
global.location=new URL('https://www.youtube.com/watch?v=fixture');
let current;
class FakeXHR {
 constructor(){this.responseType='';this._raw='';this._obj=null;this._xhrRaw='';}
 open(method,url){this.method=method;this.url=url;}
 send(){this._raw=this._xhrRaw;this._obj=this.responseType==='json'?JSON.parse(this._raw):this._raw;}
 get responseText(){return this._raw;}
 get response(){return this.responseType==='json'?this._obj:this._raw;}
}
global.XMLHttpRequest=FakeXHR;
global.fetch=async()=>current;
eval(fs.readFileSync('assets/youtube.js','utf8'));
function sample(path,data) {
 current=new Response(data,{headers:{'content-type':'application/json'}});
 Object.defineProperty(current,'url',{value:new URL(path,location).href});
}
(async()=>{
 const player={videoDetails:{title:'Real content'},streamingData:{id:'preserve'},adPlacements:[1],playerAds:[1],adSlots:[1]};
 sample('/youtubei/v1/player?prettyPrint=false',JSON.stringify(player));
 const actual=await (await fetch()).json();
 assert.deepEqual(actual,{...player,adPlacements:[],playerAds:[],adSlots:[]});
 sample('/youtubei/v1/next',JSON.stringify({playerResponse:player}));
 assert.deepEqual((await (await fetch()).json()).playerResponse,actual);
 sample('/youtubei/v1/next',JSON.stringify([{response:{playerResponse:player}}]));
 assert.deepEqual((await (await fetch()).json())[0].response.playerResponse,actual);
 sample('/youtubei/v1/next',JSON.stringify({response:{player:{...player,adBreaks:[{}]}}}));
 assert.deepEqual((await (await fetch()).json()).response.player.adBreaks,[]);
 const account={loggedOut:false,visitorData:'session-test'};
 sample('/youtubei/v1/next',JSON.stringify({responseContext:account,playerResponses:[player]}));
 const next=await (await fetch()).json();
 assert.deepEqual(next.responseContext,account);
 assert.deepEqual(next.playerResponses,[actual]);
 for (const [url,data] of [['/youtubei/v1/player','broken JSON'],['/youtubei/v1/player','{"noAds":true}'],['/videoplayback',JSON.stringify(player)],['https://other.example/youtubei/v1/player',JSON.stringify(player)]]){
   sample(url,data);assert.equal(await fetch(),current);
 }
 window.ytInitialData={contents:{richGridRenderer:{contents:[{richItemRenderer:{content:{promotedVideoRenderer:{id:'ad'}}}},{richItemRenderer:{content:{videoRenderer:{videoId:'keep'}}}}]}}};
 assert.equal(JSON.stringify(window.ytInitialData).includes('promotedVideoRenderer'),false);
 assert.equal(window.ytInitialData.contents.richGridRenderer.contents.length,1);
 assert.equal(window.ytInitialData.contents.richGridRenderer.contents[0].richItemRenderer.content.videoRenderer.videoId,'keep');
 sample('/youtubei/v1/next',JSON.stringify({player}));
 assert.deepEqual((await (await fetch()).json()).player,actual);
 const feed={response:{contents:{richGridRenderer:{contents:[{richItemRenderer:{content:{promotedVideoRenderer:{id:'ad'}}}},{richItemRenderer:{content:{searchPyvRenderer:{id:'ad2'}}}},{richItemRenderer:{content:{videoRenderer:{videoId:'keep'}}}}]}}}};
 sample('/youtubei/v1/next',JSON.stringify(feed));
 const filtered=await (await fetch()).json();
 assert.equal(JSON.stringify(filtered).includes('promotedVideoRenderer'),false);
 assert.equal(JSON.stringify(filtered).includes('searchPyvRenderer'),false);
 assert.equal(filtered.response.contents.richGridRenderer.contents.length,1);
 assert.equal(filtered.response.contents.richGridRenderer.contents[0].richItemRenderer.content.videoRenderer.videoId,'keep');
 // Early player startup can use XMLHttpRequest instead of fetch.
 const x=new XMLHttpRequest(); x.open('POST','/youtubei/v1/player'); x.responseType='json'; x._xhrRaw=JSON.stringify(player); x.send();
 assert.deepEqual(x.response,actual);
 assert.deepEqual(JSON.parse(x.responseText),actual);
 // YouTube can replace the initial-data property directly. Keep the guard
 // and sanitize both the defined value and later assignments.
 Object.defineProperty(window,'ytInitialPlayerResponse',{value:{...player,adPlacements:[2]},configurable:true,enumerable:true});
 assert.equal(window.ytInitialPlayerResponse.adPlacements.length,0);
 const guard=Object.getOwnPropertyDescriptor(window,'ytInitialPlayerResponse');
 assert.equal(typeof guard.get,'function');
 window.ytInitialPlayerResponse={...player,playerAds:[3]};
 assert.equal(window.ytInitialPlayerResponse.playerAds.length,0);
 assert.equal(window.ytInitialPlayerResponse.streamingData.id,'preserve');
 console.log('Filtered player, next, initial and XHR data. Property replacement, unrelated, invalid and non-ad responses handled.');
})();
