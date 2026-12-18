'use strict';

// Only non-sensitive preferences and an unacknowledged request nonce live in sessionStorage.
// Only the merchant receiver’s verified invoice can authorize a pass.
const el = id => document.getElementById(id);
const messages = {
  title:['3Dプリンターの10分枠','Ten minutes on the printer'],
  hero:['試し刷りや初層チェックに。必要な時間だけ、1枠ずつ。','Reserve the shared printer for a test piece or a first-layer check.'],
  schedule:['開始時刻を選ぶ','Choose a start time'],
  refresh:['更新','Refresh'],free:['空き','Free'],busy:['受付不可','Unavailable'],mine:['自分の予約','Yours'],
  taken:['予約あり','Taken'],closed:['受付終了','Closed'],chosen:['選択中','Selected'],tomorrow:['翌日','+1 day'],
  recent:['このブラウザの履歴','On this browser'],summary:['予約内容','Your reservation'],
  rate:['1枠・10分','1 slot · 10 min'],left:['仮押さえ残り','Hold remaining'],
  invoice:['受取ノードのテスト用請求書','Receiver’s testnet invoice'],copy:['請求書をコピー','Copy invoice'],
  copied:['コピーしました','Copied'],manual:['長押し・選択してコピーしてください。','Select the invoice and copy it manually.'],
  single:['受付用・1回限り','Single-use desk pass'],hold:['この枠を仮押さえ','Hold this slot'],
  pay:['支払い成功を再現','Simulate payment'],check:['入金状況を照合','Check receiver'],
  cases:['未確定・期限切れを試す','Test an exception'],receive:['受取処理中','Receiving'],outage:['照合不可','Unavailable'],
  expire:['期限切れ','Expire invoice'],another:['別の空き枠を見る','Choose another slot'],audit:['予約の記録','Reservation history'],
  proof:['公式テストネットでの事前検証を見る','View separate Fiber testnet preflight'],
  qualifier:['予約アプリとは別に、Fiber公式サイトで行った送受信の記録です。この記録でパスは発行できません。','Measured separately in the official Fiber tutorial, not through LayerPass. This record cannot issue a pass.'],
  record:['検証記録（JSON）','Field notes (JSON)'],footer:['LayerPass · 受付用パス','LayerPass · Desk pass'],
  sandbox:['練習モード・決済なし','Sandbox · No funds'],merchant:['Fiber テストネット・受取側','Fiber Testnet · Merchant'],
  demoCaution:['練習用の架空の請求です。実際の送金はありません。','Sample invoice only. No funds move.'],
  liveCaution:['テスト用CKBのみ。自動送金はしません。','Pudge test CKB only. Use a compatible client outside this app.'],
  too_late:['開始間近のため受付を終了しました。別の枠を選んでください。','This slot is too close to its start. Pick another.'],
  slot_taken:['先に別の人が押さえました。空いている枠を選び直してください。','That slot was just taken. Please choose another.'],
  resolve_first:['未確定の予約があります。先に入金状況を確認してください。','Check your existing hold before selecting another.'],
  missing_session:['セッションを復元できません。再読込して履歴を確認してください。','Session unavailable. Reload and check your history.'],
  terminal:['この請求は終了しました。履歴を確認してください。','This invoice is closed. Check your history.'],
  offline:['接続できません。再度支払わず、接続後に状態を更新してください。','Offline. Do not pay again. Refresh your status after reconnecting.'],
  conflict:['状態が変わりました。再送せず、更新して確認してください。','The state changed. Refresh rather than resending.'],
  empty:['現在空き枠がありません。','No slots are currently available.'],
  chooseAgain:['選択中の枠は受付を終了しました。新しい時刻を選んでください。','Your selected slot is no longer open. Please select another time.'],
  plan:['仮押さえの間に入金が確認できると、1回限りのパスが発行されます。','Hold a slot for three minutes. A confirmed receipt unlocks one desk pass.'],
  ISSUING:['請求書を準備中','Preparing invoice'],OPEN:['仮押さえ中','Slot on hold'],RECEIVED:['受取処理中','Receiving'],
  CHECK:['確認待ち','Verification pending'],BOOKED:['予約が確定しました','Booking confirmed'],
  EXPIRED:['期限切れ・枠を解放','Expired · Slot released'],CANCELLED:['請求取消・枠を解放','Cancelled · Slot released'],
  REVIEW:['要確認・パス未発行','Review needed · No pass'],USED:['使用済み','Pass used'],
  issuing:['請求を作成中です。重ねて申し込まず、お待ちください。','Creating your invoice. Do not reserve again.'],
  openSample:['「支払い成功を再現」で受付用パスを確認できます。','Simulate a successful payment to see the desk pass.'],
  openTest:['対応するFiberテストネットクライアントで、QRまたは請求書を読み込んでください。支払う前に金額と宛先を確認してください。','Scan or copy the invoice into a compatible Fiber testnet client. Verify the amount and recipient there.'],
  qrNote:['QRと下のテキストは同じ請求書です。支払い後は再送せず、受取状況を確認してください。','The QR contains the exact text below. After paying once, check the receiver instead of paying again.'],
  qrUnavailable:['QRを表示できません。下の請求書をコピーしてください。','QR unavailable. Copy the invoice below.'],
  receiver_pending:['受信途中です。支払わずに照合を続けてください。','The invoice is being received. Recheck; do not pay twice.'],
  verification_pending:['確認できるまで枠を保持します。支払いや予約を繰り返さないでください。','Your slot stays locked until verified. Do not repeat the payment or booking.'],
  local_deadline_passed:['表示期限を過ぎましたが、失効の証拠は未確認です。再送せず照合してください。','The local timer ended; issuer expiry is unconfirmed. Check the status without paying again.'],
  issuer_terminal:['発行元が終了を確認しました。パスは発行されていません。','The issuer confirmed closure. No pass was issued.'],
  receiver_confirmed:['受付でこのコードを提示してください。プリンターは自動では動きません。','Show this code at the desk. It does not start a machine.'],
  recheck:['受付コードを再確認','Show the same pass again'],
  elapsed:['利用開始時刻までに照合できなかったため、発行を止めました。再送せず受付で確認してください。','The slot started without a verified payment. No pass was issued. Ask the desk; do not pay again.'],
  reviewHelp:['金額・期限または記録を照合できません。再送せず、受付で確認してください。','The amount, deadline or evidence needs review. Contact the desk without paying again.'],
  admitted:['受付で使用済みのため、もう一度使うことはできません。','Already redeemed. This pass cannot be used again.'],
  soon:['開始時刻から10分間だけ有効です。','Valid only during your 10-minute slot.'],
  now:['現在、受付で使用できます。','Ready to use at the desk now.'],
  past:['利用時間は終了しました。','This printer slot has ended.'],
  trace:['受取ノードで入金確認済み','Merchant invoice · Paid'],
  testUnit:['1 テストCKB','1 test CKB'],sampleUnit:['1 CKB 相当（練習）','1 CKB · sample'],
  holdRule:['仮押さえは{n}。残り時間がゼロでも、発行側の失効確認までは他の人に枠を渡しません。','Holds last {n}. The slot stays locked until the issuer confirms expiry, even if the timer reaches zero.'],
  ref:['受付番号','Reference'],paidStatus:['送信成功・受取済み（別検証）','Success / Paid · separate test'],
  reviewing:['照合中…','Checking…'],wait:['処理中…','Working…']
};
let language = sessionStorage.getItem('lp.lang') === 'en' ? 1 : 0;
const t = key => messages[key]?.[language] ?? key;
const pending = new Set(['ISSUING','OPEN','RECEIVED','CHECK']);
const money = s => (s / 100000000).toFixed(8).replace(/\.?0+$/,'');
const pad = v => String(v).padStart(2,'0');
const jst = sec => new Date((sec+9*3600)*1000);
const hhmm = sec => pad(jst(sec).getUTCHours())+':'+pad(jst(sec).getUTCMinutes());
function dateText(sec){
  return new Intl.DateTimeFormat(language?'en-US':'ja-JP',{timeZone:'Asia/Tokyo',month:'short',day:'numeric',weekday:'short'}).format(new Date(sec*1000));
}
function text(id, value){ if (el(id).textContent!==value) el(id).textContent=value; }
const show=(id, yes)=>{el(id).hidden=!yes;};
const make = (tag, content, cls) => {
  const n=document.createElement(tag);
  if(cls) n.className=cls;
  n.textContent=content;
  return n;
};
const randomNonce = ()=> Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('');
let state=null, selected=null, focusRef=null, planning=false, holdBusy=false, loading=false, refreshed=0;
let chooseAgain=false, revision=0;
let lastSlotKey='', lastRecentKey='', field=null, lastNotice=null, online=false;
const present = ()=>planning ? null : state?.current;
const clock = ()=>state?state.now+Math.floor((performance.now()-refreshed)/1000):0;
function notify(key){
  lastNotice=key;
  text('notice',key?t(key):'');
  show('notice',!!key);
}
function languageSync(){
  document.documentElement.lang=language?'en':'ja';
  document.querySelectorAll('[data-t]').forEach(n=>{n.textContent=t(n.dataset.t);});
  text('language',language?'日本語':'EN');
  el('language').lang=language?'ja':'en';
  if(lastNotice) notify(lastNotice);
}
function syncTick(){
  const cur=present(),now=clock();
  if(cur && pending.has(cur.state)){
    const left=Math.max(0,cur.deadline-now);
    text('timeLeft',pad(Math.floor(left/60))+':'+pad(left%60));
    el('meter').max=state.hold;el('meter').value=left;
    if(!left){
      show('invoicePane',false);el('invoice').value='';show('pay',false);show('lab',false);
      show('lab',state.mode==='sandbox'&&cur.state==='CHECK');el('expire').disabled=!online||holdBusy;el('receive').disabled=true;el('outage').disabled=true;
      el('invoiceQr').removeAttribute('src');text('description',t('local_deadline_passed'));
    }
  }
  if(cur?.state==='BOOKED'){
    const remaining=now<cur.slot?'soon':now<cur.slot+state.duration?'now':'past';
    text('eligibility',t(remaining));
    show('code',remaining!=='past'&&!!cur.ticket);
    if(remaining==='past'){
      text('description',t('past'));show('ticket',false);show('check',false);
    }
  }
}
function renderSlots(){
  const key=JSON.stringify([state.slots,selected,language,online,dateText(state.now)]);
  if(key===lastSlotKey)return;
  lastSlotKey=key;
  const old=document.activeElement?.dataset.slot;
  const controls=state.slots.map(({start,status,ref})=>{
    const own=status==='mine',chosen=start===selected&&['free','mine'].includes(status);
    const b=make('button','', 'slot '+status+(chosen?' chosen':''));
    b.type='button';b.dataset.slot=String(start);b.dataset.status=status;
    b.setAttribute('aria-pressed',String(chosen));
    b.disabled=!online||!['free','mine'].includes(status);
    const name=chosen&&!own?'chosen':status;
    b.setAttribute('aria-label',dateText(start)+' '+hhmm(start)+' – '+hhmm(start+state.duration)+' · '+t(name));
    if(dateText(start)!==dateText(state.now))b.append(make('small',t('tomorrow')));
    b.append(make('span',hhmm(start),'at'),make('span',t(name),'lbl'));
    b.addEventListener('click',()=>{
      if(holdBusy)return;
      if(own){loadRef(ref);return;}
      const hasHold=state.recent.find(x=>pending.has(x.state));
      if(hasHold){notify('resolve_first');loadRef(hasHold.id);return;}
      notify(null);revision++;chooseAgain=false;planning=true;focusRef=null;selected=start;render();focusDesk();
    });
    return b;
  });
  el('slots').replaceChildren(...controls);
  if(old) controls.find(b=>b.dataset.slot===old)?.focus({preventScroll:true});
}
function focusDesk(){
  if(matchMedia('(max-width:750px)').matches){
    el('desk').scrollIntoView({block:'start',behavior:'instant'});
  }
  el('desk').focus({preventScroll:true});
}
function renderHistory(){
  const key=JSON.stringify([state.recent,focusRef,language]);
  if(key===lastRecentKey)return;
  lastRecentKey=key;
  const previous=document.activeElement?.dataset.ref;
  const list=state.recent.slice(0,8).map(item=>{
    const b=make('button',hhmm(item.slot)+' · '+t(item.state),'ghost');
    b.type='button';b.dataset.ref=item.id;
    b.setAttribute('aria-current',String(focusRef===item.id));
    b.addEventListener('click',()=>loadRef(item.id));
    return b;
  });
  el('recent').replaceChildren(...list);
  if(previous)list.find(b=>b.dataset.ref===previous)?.focus({preventScroll:true});
  show('recentSection',list.length);
}
function render(){
  if(!state)return;
  const cur=present(), demo=state.mode==='sandbox', now=clock();
  if(cur){selected=cur.slot;chooseAgain=false;}
  if(!cur&&selected!==null&&!state.slots.some(s=>s.start===selected&&s.status==='free')){
    // Never silently change the booking time during a background refresh.
    selected=null;chooseAgain=true;
  }
  if(!cur&&selected===null&&!chooseAgain)selected=state.slots.find(s=>s.status==='free')?.start??null;
  text('mode',t(state.mode));el('mode').classList.toggle('live',!demo);
  text('legendMode',t(demo?'demoCaution':'liveCaution'));el('legendMode').classList.toggle('live',!demo);
  text('calendar',dateText(state.now)+' · JST');
  const duration=(state.hold%60===0?Math.floor(state.hold/60)+(language?' min':'分'):state.hold+(language?' sec':'秒'));
  text('advice',t('holdRule').replace('{n}',duration));
  text('chosenDate',selected!==null?dateText(selected)+' · JST'+(dateText(selected)!==dateText(selected+state.duration)?' / '+(language?'ends next day':'終了は翌日'):''):'JST');
  text('range',selected!==null?hhmm(selected)+' – '+hhmm(selected+state.duration):'—');
  text('price',t(demo?'sampleUnit':'testUnit'));
  renderSlots();renderHistory();
  text('stateLine',cur?t(cur.state):'');
  el('stateLine').toggleAttribute('empty',!cur);
  el('stateLine').className=cur?.state==='BOOKED'?'good':cur?.state==='REVIEW'?'bad':'';
  const desc=!cur?(chooseAgain?'chooseAgain':selected===null?'empty':'plan'):cur.state==='OPEN'?(demo?'openSample':'openTest'):cur.state==='REVIEW'?(cur.detail==='slot_elapsed'?'elapsed':'reviewHelp'):cur.detail;
  text('description',t(desc));
  const awaiting=!!cur&&pending.has(cur.state);
  el('desk').classList.toggle('active', !!cur);
  show('reserve',!cur);el('reserve').disabled=!online||!selected||holdBusy;
  show('timer',awaiting);
  show('pay',demo&&awaiting&&cur.state!=='ISSUING'&&now<cur.deadline);
  text('check',t(cur?.state==='BOOKED'?'recheck':'check'));
  show('check',cur&&['OPEN','RECEIVED','CHECK','EXPIRED','CANCELLED','BOOKED'].includes(cur.state));
  show('lab',demo&&awaiting&&cur.state!=='ISSUING'&&now<cur.deadline);
  show('another',cur&&!awaiting);
  show('ticket',cur?.state==='BOOKED');
  text('code',cur?.state==='BOOKED'&&cur.ticket?cur.ticket.match(/.{4}/g).join('-'):'');
  const invoice=(!demo&&online&&cur?.invoice&&cur.deadline>now)?cur.invoice:'';
  if(el('invoice').value!==invoice)el('invoice').value=invoice;
  show('invoicePane',!!invoice);
  const qr=el('invoiceQr');
  if(!invoice){qr.removeAttribute('src');show('qrError',false);}
  else{
    const src='/api/invoice-qr?ref='+encodeURIComponent(cur.id);
    if(qr.getAttribute('src')!==src){
      show('qrError',false);qr.hidden=false;qr.src=src;
    }
  }
  show('hash',!!cur?.payment_hash);
  const settled=!demo&&cur&&['BOOKED','USED'].includes(cur.state);
  const trace=settled?t('trace')+'\n':'';
  text('hash',cur?.payment_hash?trace+'Fiber payment hash: '+cur.payment_hash:'');
  el('hash').classList.toggle('verified',!!settled);
  show('events',!!cur);
  if(cur){
    el('audit').replaceChildren(make('p',t('ref')+': '+cur.id),...cur.events.map(e=>make('p',hhmm(e.time)+' · '+t(e.state))));
  }
  for(const k of ['pay','receive','outage','expire','check'])el(k).disabled=!online||holdBusy;
  if(cur?.state==='RECEIVED')el('outage').disabled=true;
  if(holdBusy)text('reserve',t('wait'));else text('reserve',t('hold'));
  show('proof',demo);
  syncTick();if(demo)showField();
}
async function api(path,payload){
  const opts={cache:'no-store',signal:AbortSignal.timeout(18500)};
  if(payload!==undefined){
    opts.method='POST';
    opts.headers={'Content-Type':'application/json','X-LayerPass':'local-v2'};
    opts.body=JSON.stringify(payload);
  }
  const result=await fetch(path,opts);
  const data=await result.json();
  if(!result.ok)throw Object.assign(new Error('request failed'),{reason:data.error});
  return data;
}
function apply(data,choose=false){
  const changed=state&&state.mode!==data.mode;
  state=data;refreshed=performance.now();online=true;
  if(changed){planning=false;selected=null;focusRef=null;chooseAgain=false;}
  if(choose||(!planning&&data.current)){
    planning=false;focusRef=data.current?.id??null;
  }
  if(!planning&&data.current)sessionStorage.removeItem('lp.reserve');
  if(lastNotice==='offline')notify(null);
  render();
}
function errorState(err){
  if(!err.reason||err.reason==='unavailable'){
    online=false;notify('offline');render();
  }else{
    notify(messages[err.reason]?err.reason:'conflict');
  }
}
async function read(ref,choose=false){
  if(holdBusy||loading)return false;
  loading=true;
  const requested=revision;
  try{
    const next=await api('/api/state'+(ref?'?ref='+encodeURIComponent(ref):''));
    if(requested!==revision)return false;
    apply(next,choose);
    return true;
  }catch(err){errorState(err);return false;}finally{loading=false;}
}
async function loadRef(ref){
  if(await read(ref,true)) focusDesk();
}
async function perform(path,payload,manual=true){
  if(holdBusy||loading||!online)return;
  if(manual){holdBusy=true;notify(null);render();}
  else loading=true;
  const requestRef=payload.ref;
  try{
    const result=await api('/api/'+path,payload);
    if(path==='reserve')sessionStorage.removeItem('lp.reserve');
    if(!manual && requestRef!==focusRef)return;
    apply(result,true);
    if(manual)focusDesk();
  }catch(err){
    if(err.reason&&err.reason!=='unavailable'&&path==='reserve'){
      sessionStorage.removeItem('lp.reserve');
      if(['slot_taken','too_late'].includes(err.reason)){chooseAgain=true;selected=null;}
    }
    errorState(err);
    if(err.reason){
      try{apply(await api('/api/state'),true);}catch{/* retain the first error */}
    }
  }finally{
    holdBusy=false;loading=false;render();
  }
}
function showField(){
  if(!field)return;
  text('proofText',field.observed_at_jst.slice(0,19).replace('T',' ')+' JST · '+t('paidStatus')+'\n'+
       field.route+'\n'+money(field.amount_shannons)+' test CKB + '+money(field.fee_shannons)+' test CKB fee\nOff-chain hash: '+field.payment_hash);
}
el('proof').addEventListener('toggle',async()=>{
  if(!el('proof').open||field)return;
  try{field=await api('/field-check.json');showField();}
  catch{text('proofText',t('offline'));}
});
el('language').addEventListener('click',()=>{
  language=1-language;sessionStorage.setItem('lp.lang',language?'en':'ja');languageSync();render();
});
el('reserve').addEventListener('click',()=>{
  if(!selected||present())return;
  let memo;
  try{memo=JSON.parse(sessionStorage.getItem('lp.reserve'));}catch{/* regenerate a nonce */}
  const req=(memo?.slot===selected&&/^[a-f0-9]{32}$/.test(memo.nonce))?memo:{slot:selected,nonce:randomNonce()};
  sessionStorage.setItem('lp.reserve',JSON.stringify(req));
  perform('reserve',req);
});
for(const action of ['pay','receive','expire','outage']){
  el(action).addEventListener('click',()=>{
    const c=present();if(c&&state.mode==='sandbox')perform('demo',{ref:c.id,action});
  });
}
el('check').addEventListener('click',()=>{if(present())perform('check',{ref:present().id});});
el('reload').addEventListener('click',async()=>{
  notify(null);await read(focusRef);
});
el('another').addEventListener('click',()=>{
  notify(null);revision++;chooseAgain=false;planning=true;selected=null;focusRef=null;render();
  el('slots').querySelector('.slot.free')?.focus();
});
el('invoiceQr').addEventListener('error',()=>{
  if(!el('invoiceQr').hasAttribute('src'))return;
  show('invoiceQr',false);show('qrError',true);
});
el('copy').addEventListener('click',async()=>{
  if(!present()?.invoice||!online||clock()>=present().deadline||present().state!=='OPEN')return;
  try{await navigator.clipboard.writeText(present().invoice);text('copy',t('copied'));setTimeout(()=>text('copy',t('copy')),1700);}
  catch{el('invoice').select();notify('manual');}
});
async function refresh(){
  if(holdBusy||loading||document.hidden)return;
  const cur=present();
  if(online&&cur&&pending.has(cur.state))await perform('check',{ref:cur.id},false);
  else await read(focusRef);
}
languageSync();read(null,true);
window.addEventListener('online',refresh);
window.addEventListener('offline',()=>errorState({}));
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
setInterval(syncTick,500);
setInterval(refresh,4500);
