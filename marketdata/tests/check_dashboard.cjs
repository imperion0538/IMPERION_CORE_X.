// DOM regression test only. The fixture values are never served by the app.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {JSDOM,VirtualConsole}=require(process.env.JSDOM_MODULE_PATH||'jsdom');
const file=path.join(__dirname,'../md/static/panel.html');
const html=fs.readFileSync(file,'utf8');
const source=html.split('<script>')[1].split('</script>')[0];
let fixtures={
 coins:{coins:['BTC','ETH','SOL']},tickers:{BTC:{price:100,age_seconds:1}},
 analysis:{coin:'BTC',price:100,generated_utc:new Date().toISOString(),market24h:{high:110,low:90,volume_base:123},price_change_pct:{'1h':1,'4h':2,'24h':3},derivatives:{venues:{},oi_total_usd:1000,oi_change_pct:{'4h':0},funding_8h_weighted:.00001,funding_ann_pct:1},flows:{'4h':{cvd:{spot:{buy:20,sell:10,delta:10},perp:{buy:5,sell:10,delta:-5}},whales:{buy_usd:100,sell_usd:20,net_usd:80},liquidations:{long:10,short:0},coverage:{expected_minutes:240,sources:[]}}},options:{dvol:50,expiries:[]},price_structure:{frames:{}}},
 intelligence:{dossier:{watch:'BEKLE',headline_tr:'Test fixture',ilgi:[]}},
 advanced:{options_flow:{status:'observed',call_premium_usd:10,put_premium_usd:20,put_call_premium_ratio:2},cascade:{score:0,level:'LOW',status:'estimated',components:{proximity:0}},anomalies:[]},
 depth:{walls:{bid:[{price:99,usd:1000}],ask:[{price:101,usd:2000}]},bands:{'1':{bid_usd:10,ask_usd:20,imbalance:-.3}}},
 cvd:[{hour:new Date().toISOString(),market:'spot',delta:10}],whale:{trades:[],by_venue_market:[],coverage:{sources:[]}},alts:[],
 candles:{candles:[{t:1,o:100,h:102,l:99,c:101,v:10,closed:true}]},
 heatmap:{price:100,bins:[{lo:90,hi:100,mid:95,long_usd:1000,short_usd:0},{lo:100,hi:110,mid:105,long_usd:0,short_usd:2000}],clusters:[],venues_used:{binance:2}},
 'liquidations/map':{},onchain:{status:'unavailable',limitations:[]},health:{data_status:'active',status:'ok',streams:{}}
};
if(process.env.DASHBOARD_OBSERVED_FIXTURE){const r=JSON.parse(fs.readFileSync(process.env.DASHBOARD_OBSERVED_FIXTURE,'utf8'));fixtures={...r,'whale-flow':r.whale,heatmap:r.heat,'liquidations/map':r.liqmap};}
async function check(mode){
 const errors=[];const vc=new VirtualConsole();vc.on('jsdomError',e=>errors.push(e.message));
 const dom=new JSDOM(html,{url:'https://dashboard.example/panel',runScripts:'outside-only',pretendToBeVisual:true,virtualConsole:vc});
 const w=dom.window;w.console.error=(...args)=>errors.push(args.join(' '));
 w.HTMLCanvasElement.prototype.getContext=function(){return new Proxy({},{get:()=>()=>{}})};
 Object.defineProperty(w.HTMLElement.prototype,'clientWidth',{get(){return this.id==='viewport'?1536:400}});
 Object.defineProperty(w.HTMLElement.prototype,'clientHeight',{get(){return this.id==='viewport'?864:140}});
 w.setInterval=()=>0;
 w.fetch=async url=>{if(mode==='offline')throw Error('fixture offline');const u=new URL(url,w.location);const key=u.pathname==='/health'?'health':u.pathname.replace('/api/','');const mapped=key==='whale-flow'?'whale':key;return {ok:true,status:200,json:async()=>structuredClone(fixtures[key]??fixtures[mapped]??{}),headers:{get:()=>null}}};
 w.eval(source+';window.__panelTest={openDetail,closeDetail,render,utc,getSnapshot:()=>snapshot};');await new Promise(r=>setTimeout(r,30));
 assert.equal(w.__panelTest.utc('2026-11-28 20:39'),'20:39:00');
 assert.equal(w.document.querySelectorAll('.nav button').length,14);
 const homeLink=w.document.getElementById('chartbeyond-home');assert(homeLink&&!homeLink.hidden);assert.equal(homeLink.textContent,'ChartBeyond ↗');assert.equal(homeLink.href,'https://chartbeyond.com/app');assert.equal(homeLink.target,'_blank');
 assert.equal(w.document.querySelectorAll('#tiles .tile').length,14);
 assert.equal(w.document.querySelectorAll('body > a').length,0,'no floating link over the original dashboard');
 assert.equal(w.document.getElementById('stage').style.transform,'scale(1)');
 const pages=['overview','terminal','flow','derivatives','options','whales','signals','risk','heat','onchain','all','portfolio','alerts','sentiment','candles','correlation','anomaly','trades','health'];
 for(const page of pages){w.__panelTest.openDetail(page);assert(w.document.querySelector('#detail.open'));assert(w.document.querySelector('#detailbody').children.length>0,page);const cb=w.document.getElementById('chartbeyond');assert.equal(cb.hidden,!['overview','terminal','flow','derivatives','heat','candles','signals','book','all'].includes(page));assert.equal(cb.getAttribute('href'),'https://chartbeyond.com/app');assert.equal(cb.target,'_blank');assert(cb.rel.includes('noopener')&&cb.rel.includes('noreferrer'));assert.equal(w.document.querySelectorAll('iframe').length,0);w.__panelTest.closeDetail()}
 if(mode==='online'){
  assert(w.document.getElementById('heat').querySelector('canvas'));
  w.__panelTest.getSnapshot().transfers={status:'sampled',source:'public test',threshold_native:10,events:[{timestamp:1795930000,amount:20,usd_estimate:1200000,from:['sender'],to:['receiver'],txid:'a'.repeat(64),explorer_url:'https://mempool.space/tx/'+'a'.repeat(64)}]};w.__panelTest.openDetail('onchain');assert(w.document.querySelector('#detailbody a[href^="https://mempool.space/tx/"]'));assert(w.document.getElementById('detailbody').textContent.includes('ÜCRETSİZ BÜYÜK TRANSFERLER'));w.__panelTest.closeDetail();
  if(!process.env.DASHBOARD_OBSERVED_FIXTURE)assert(w.document.getElementById('overview').textContent.includes('110'));
  if(w.__panelTest.getSnapshot().analysis.options)w.__panelTest.getSnapshot().analysis.options.stale=true;w.__panelTest.getSnapshot().depth.stale=true;w.__panelTest.render();
  w.__panelTest.openDetail('options');assert(w.document.getElementById('detailbody').textContent.includes('Opsiyon snapshot eski'));w.__panelTest.closeDetail();
  const snap=w.__panelTest.getSnapshot();snap.intelligence={assessment:{state:'ÇELİŞKİLER VAR',observations:['Test gözlemi'],counter_evidence:['Spot/vadeli ters yön'],blockers:[]},timeframes:{}};w.__panelTest.render();assert(w.document.getElementById('signals').textContent.includes('ÇELİŞKİLER VAR'));w.__panelTest.openDetail('signals');assert(w.document.getElementById('detailbody').textContent.includes('Spot/vadeli ters yön'));w.__panelTest.closeDetail();
  if(!process.env.DASHBOARD_OBSERVED_FIXTURE)assert(!w.document.getElementById('book').textContent.includes('2,000'));
 }
 assert.deepEqual(errors,[],mode+' runtime errors');
 dom.window.close();console.log('Dashboard DOM: '+mode+', 19 module views passed');
}
(async()=>{await check('online');await check('offline')})().catch(e=>{console.error(e);process.exit(1)});
