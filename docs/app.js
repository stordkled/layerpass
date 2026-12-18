'use strict';
// Isolated, in-memory demonstration. No real holds, network, wallet or printer.
const el = id => document.getElementById(id);
const messages = {
  title:['3Dプリンターの10分枠','Ten minutes on the printer'],
  hero:['スタッフ立ち会いの準備や初層チェックに。必要な10分だけ。','Reserve a supervised setup slot or check the first layer.'],
  schedule:['開始時刻を選ぶ','Choose a start time'],
  refresh:['更新','Refresh'],free:['空き','Open'],busy:['受付不可','Unavailable'],mine:['自分の予約','Yours'],
  taken:['予約あり','Taken'],closed:['受付終了','Closed'],chosen:['選択中','Selected'],tomorrow:['翌日','+1 day'],
  recent:['あなたの履歴','Your visits'],summary:['予約内容','Your reservation'],
  rate:['1枠・10分','1 slot · 10 min'],left:['仮押さえ残り','Hold remaining'],
  single:['見本・1回限り','Sample pass · one use'],hold:['この枠を仮押さえ','Hold this slot'],
  pay:['入金確認を再現','Simulate Paid'],check:['状態を再表示','Check demo status'],
  cases:['未確定・期限切れを試す','Test an exception'],receive:['受取処理中','Receiving'],outage:['照合不可','Unavailable'],
  expire:['期限切れ','Expire invoice'],another:['別の空き枠を見る','Choose another slot'],audit:['予約の記録','Reservation history'],
  sandbox:['体験版・送金なし','Simulator · No funds'],fiber:['Fiber テストネット','Fiber Testnet'],

  resolve_first:['未確定の予約があります。先に入金状況を確認してください。','Finish the current hold before starting another.'],
  empty:['現在空き枠がありません。','No slots are currently available.'],
  chooseAgain:['選択中の枠は受付を終了しました。新しい時刻を選んでください。','Your selected slot is no longer open. Please select another time.'],
  plan:['入金確認後、受付用のパスを1枚発行します。','Once payment is confirmed, you get a single-use pass.'],
  ISSUING:['請求書を準備中','Preparing invoice'],OPEN:['仮押さえ中','Slot on hold'],RECEIVED:['受取処理中','Receiving'],
  CHECK:['確認待ち','Verification pending'],BOOKED:['予約が確定しました','Booking confirmed'],
  EXPIRED:['期限切れ・枠を解放','Expired · Slot released'],CANCELLED:['請求取消・枠を解放','Cancelled · Slot released'],
  REVIEW:['要確認・パス未発行','Review needed · No pass'],USED:['使用済み','Pass used'],
  openSample:['入金確認の流れを体験してください。','Simulate a successful payment to see the desk pass.'],
  receiver_pending:['受信途中です。支払わずに照合を続けてください。','The receiver is still processing. No pass yet. Do not pay again.'],
  verification_pending:['確認できるまで枠を保持します。支払いや予約を繰り返さないでください。','Your slot stays locked until verified. Do not repeat the payment or booking.'],
  local_deadline_passed:['表示期限を過ぎましたが、失効の証拠は未確認です。再送せず照合してください。','The local timer ended; issuer expiry is unconfirmed. Check the status without paying again.'],
  issuer_terminal:['発行元が終了を確認しました。パスは発行されていません。','The issuer confirmed closure. No pass was issued.'],
  receiver_confirmed:['開始時刻に受付でパスを提示します。','Show the pass to staff at the start of the slot.'],
  recheck:['受付コードを再確認','Show the same pass again'],
  admitted:['受付で使用済みのため、もう一度使うことはできません。','Already redeemed. This pass cannot be used again.'],
  soon:['開始時刻から10分間だけ有効です。','Valid only during your 10-minute slot.'],
  holdRule:['仮押さえは{n}。残り時間がゼロでも、発行側の失効確認までは他の人に枠を渡しません。','Each hold lasts {n}. If the result is uncertain, a timer alone cannot release the slot.'],
  reviewing:['照合中…','Checking…'],wait:['処理中…','Working…']
};

Object.assign(messages,{
  reservationLabel:['予約枠','Slot'],receiveLabel:['請求書','Invoice'],
  view:['利用者','View as'],visitorA:['利用者 A','Visitor A'],visitorB:['利用者 B','Visitor B'],
  reset:['最初から','Reset demo'],admit:['開始時の受付を再現','Simulate check-in at start'],
  demoDay:['架空の日時 · 日本時間','Demo day · JST'],sampleUnit:['1 CKB 相当（見本）','1 CKB · sample'],
  history:['受付の記録','Reservation history'], sampleCode:['見本のコード','Sample pass'],
  proof:['加盟店での入金確認方法','How merchant checkout works'],
  fiberFlow:['受付側のFiber受取ノードが、金額・受取先・ハッシュ・予約内容の一致する請求でPaidを確認して初めて、パスを1枚発行します。Receivedはまだ確定ではありません。','The merchant checks its own Fiber receiver. Only Paid on the matching invoice during the hold can issue a single pass. Received is not final.'],
  film:['Testnetでの実証を見る','Watch the Testnet run'],
  filmCaption:['Pudge での支払いと受付の記録','A real Pudge payment and desk check-in.'],
  validation:['QRはこのタブ内で作成した練習用の文字列です。ウォレット用の請求書ではありません。','The static QR contains ordinary text, not a wallet request.'],
  held:['確保中','Held'],confirmed:['予約済み','Booked'],released:['解放','Released'],used:['入場済み','Used'],
  mock:['体験画面のAとBの履歴は、ページを再読み込みすると消えます。','The two practice visitors share this tab. Reloading clears both histories.'],
  foot:['スタッフ立ち会いの受付','Staffed check-in'],
  start:['Aの枠を仮押さえし、Bに切り替えて空き状況を確認できます。','Hold a slot, then switch visitors to see who can book it.'],
  rival:['別の利用者の枠は選べません。コードは本人だけに表示されます。','A taken slot cannot be selected. Its invoice and pass stay in the original view.'],
  waiting:['別の利用者に切り替え、同じ時間が「予約あり」になることを確認できます。','Switch visitors to check that the same slot is now taken.'],
  ready:['同じコードを再確認したり、開始時刻の受付を再現できます。','Recheck the same pass or simulate desk check-in at the start.'],
  resettable:['別の枠を試すか、「最初から」で体験をやり直せます。','Choose another slot or reset the simulation.'],
  timerEnded:['残り時間はゼロですが、発行側の失効確認が必要です。','The timer ended. Simulate issuer expiry to release this slot.'],
  expiredNote:['期限切れを確認しました。別の利用者が再び予約できます。','Expiry is confirmed. A second visitor can now reserve the same time.'],
  resolve:['入金確認を再現','Simulate Paid'],
  checkSame:['同じパスを確認しました。','Same pass confirmed. No new pass issued.'],
  stillOpen:['確認しました。パスは発行されていません。','Checked. No pass issued.'],
  ref:['見本番号','Sample reference'],
  eligibility:['この操作は開始時刻の受付を再現するだけです。','Check-in below simulates the start of the slot.'],
  holder:['利用者','Visitor'], waitingConflict:['進行中の仮押さえを先に完了してください。','Complete your existing hold first.'],
  confirmExpiry:['発行側の失効を再現','Simulate issuer expiry']
});
Object.assign(messages,{
  printerName:['3Dプリンター','3D printer'],printerBadge:['体験・10分','Demo · 10 min'],
  toolsName:['レーザー・防音室','Laser & booths'],toolsBadge:['構想・15〜30分','Preview · 15–30 min'],
  futureName:['端末・GPU','Kiosk / GPU'],futureBadge:['将来案','Roadmap'],
  practiceLabel:['練習用・支払い不可','Practice · Non-payable'],
  practiceField:['請求書の見本文字列','Sample invoice text'],
  copyPractice:['見本をコピー','Copy sample invoice'],
  copied:['練習用の文字列をコピーしました。','Practice text copied.'],
  copyManually:['自動コピーできません。選択中の文字列をコピーしてください。','Copy the selected text manually.'],
  copyHint:['QRと見本の文字列は同じ内容です。','Scan the QR or copy the same text.'],
  retryUsed:['同じパスをもう一度試す','Try to reuse the pass'],
  refused:['再入場は拒否されました。使用済みです。','Reuse denied. The pass has already been consumed.'],
  toolsTag:['受付を共用する設備 / 構想','DESK EXPANSION / CONCEPT'],
  toolsTitle:['同じ受付で、別の時間枠を。','Same desk, different slots.'],
  toolsIntro:['次に検討する設備です。予約や決済はできません。','Proposed time blocks only. No bookings or payments are available here.'],
  laserName:['レーザー加工の準備','Laser setup'],
  laserNote:['材料と加工条件をスタッフが確認。利用資格と機器の安全確認は現場で行います。','A trained operator would review the material and setup. Staff still enforce eligibility and safety checks.'],
  photoName:['撮影ブース','Photo booth'],
  photoNote:['短い製品撮影を想定。準備と次の利用者への引き渡しを枠内に含めます。','A quick product shoot, with setup and handoff time included in the proposed slot.'],
  boothName:['防音ブース','Recording booth'],
  boothNote:['録音前のマイク確認や短い収録に。受付で空き時間と使用後の原状復帰を確認します。','A mic check and short recording. The desk would confirm availability and room reset.'],
  futureTag:['将来案 / 未実装','ROADMAP / NOT IMPLEMENTED'],
  futureTitle:['有人受付の、その先。','Beyond the staffed desk'],
  futureIntro:['無人の解錠、機器の制御、計算処理は行いません。','No unattended access, machine commands or compute jobs are implemented.'],
  kioskName:['セルフ受付端末','Self-service kiosk'],
  kioskNote:['将来の検討対象。本人確認、現場の承認、障害時の有人対応が必要です。決済だけでは入場できません。','An unattended kiosk would need identity checks, local authorization and staffed recovery. Payment alone would not permit access.'],
  gpuName:['短時間のGPU利用','GPU burst'],
  gpuNote:['将来の検討対象。ジョブの分離、利用量の検証と停止処理を別途設計する必要があります。','Short compute sessions would require job isolation, verifiable metering and a separate stop mechanism.'],
  minutes15:['15分','15 min'],minutes20:['20分','20 min'],minutes30:['30分','30 min'],
  clockNote:['プリンターの仮押さえ時間は、この表示中も進みます。','Any active printer hold keeps counting down.'],
  back:['プリンターに戻る','Back to printer'],
  caseLabel:['用途を選ぶ','Use cases'],visitorsLabel:['利用者の切り替え','Visitors']
});
let pageKind='printer', copyGeneration=0;
let lang=1, visitor='A', serial=0;
const slots=Array.from({length:8},(_,i)=>610+i*10);
const records=[],selected={A:slots[0],B:slots[0]},focus={A:null,B:null};
const pending=new Set(['OPEN','CHECK','RECEIVED']);
const t=k=>messages[k][lang], put=(id,s)=>{if(el(id).textContent!==s)el(id).textContent=s;};
const visible=(id,yes)=>{el(id).hidden=!yes;};
const theirs=()=>visitor==='A'?'B':'A';
const stamp=m=>String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0');
const mine=()=>records.filter(r=>r.visitor===visitor).reverse();
const current=()=>mine().find(r=>r.id===focus[visitor]);
const active=slot=>records.find(r=>r.slot===slot&&r.state!=='EXPIRED');
const open=()=>mine().find(r=>pending.has(r.state));
const count=r=>Math.max(0,Math.ceil((r.end-Date.now())/1000));
const node=(tag,cls,text='')=>{const d=document.createElement(tag);d.className=cls;d.textContent=text;return d;};
function notify(msg=''){visible('notice',!!msg);put('notice',msg?t(msg):'');}
function pickFree(){
  const hold=open(); if(hold){focus[visitor]=hold.id;return;}
  const s=slots.find(a=>!active(a));
  if(s===undefined&&mine().length){focus[visitor]=mine()[0].id;return;}
  focus[visitor]=null;selected[visitor]=s;
}
function moveToDesk(){
  if(matchMedia('(max-width:750px)').matches)el('desk').scrollIntoView({block:'start',behavior:'instant'});
  el('desk').focus({preventScroll:true});
}
function see(r){
  notify();focus[visitor]=r.id;selected[visitor]=r.slot;render();moveToDesk();
}
function choose(s){
  const r=active(s);
  if(r){if(r.visitor===visitor)see(r);return;}
  if(open()){see(open());notify('waitingConflict');return;}
  notify();focus[visitor]=null;selected[visitor]=s;render();moveToDesk();
}
function transition(r,key){if(r.state!==key){r.state=key;r.history.push(key);}}
function chooseVisitor(v){
  if(v===visitor)return;
  notify();visitor=v;el('events').open=false;el('lab').open=false;
  if(!current()&&active(selected[visitor]))pickFree();
  render();
}
function timer(){
  const r=current();if(!r||!pending.has(r.state))return;
  const remaining=count(r);
  put('timeLeft',stamp(remaining));el('meter').value=remaining;
  if(!remaining&&r.state!=='CHECK'){transition(r,'CHECK');render();return;}
  if(!remaining){visible('pay',false);el('receive').disabled=true;el('outage').disabled=true;put('description',t('timerEnded'));el('lab').open=true;}
}
// The sample string is generated solely from the active demonstration record.
function sample(r){
  return 'PRACTICE NON-PAYABLE P1 '+r.visitor+' '+stamp(r.slot)+' '+r.id+' 1 CKB';
}
function showInvoice(r){
  ++copyGeneration;
  const text=(pageKind==='printer' && r?.state==='OPEN' && count(r)>0)?sample(r):'';
  visible('mockInvoice',!!text);
  el('invoiceText').value=text;
  el('copyPractice').disabled=!text;
  put('copyResult',text?t('copyHint'):'');
  el('practiceCode').setAttribute('aria-label',t('practiceLabel')+' QR');
  practiceQR.paint(el('practiceCode'),text);
}
async function copySample(){
  const r=current(); const generation=++copyGeneration;
  if(pageKind!=='printer'||r?.state!=='OPEN'||!count(r))return;
  const text=sample(r);
  if(el('invoiceText').value!==text)return;
  try{
    if(!navigator.clipboard?.writeText)throw Error('Unavailable');
    await navigator.clipboard.writeText(text);
    if(generation===copyGeneration)put('copyResult',t('copied'));
  } catch {
    if(generation!==copyGeneration)return;
    el('invoiceText').focus();el('invoiceText').select();
    put('copyResult',t('copyManually'));
  }
}
function setCase(name){
  if(!['printer','tools','future'].includes(name))return;
  pageKind=name;notify();render();
}
function render(){
  const old=document.activeElement?.dataset.slot;
  const r=current();const p=!!r&&pending.has(r.state), booked=r?.state==='BOOKED';
  if(r)selected[visitor]=r.slot;
  if(!r&&(selected[visitor]===undefined||active(selected[visitor])))selected[visitor]=slots.find(s=>!active(s));
  const s=selected[visitor];
  document.documentElement.lang=lang?'en':'ja';
  for(const n of document.querySelectorAll('[data-t]'))n.textContent=t(n.dataset.t);
  for(const key of ['printer','tools','future']){
    el(key+'Case').setAttribute('aria-pressed',String(pageKind===key));
    visible(key+'Panel',pageKind===key);
  }
  document.querySelector('.cases').setAttribute('aria-label',t('caseLabel'));
  el('visitors').setAttribute('aria-label',t('visitorsLabel'));
  document.title='LayerPass · '+t(pageKind==='printer'?'title':pageKind+'Title');
  showInvoice(r);
  visible('retryUsed',r?.state==='USED');
  put('language',lang?'日本語':'EN');el('language').lang=lang?'ja':'en';
  for(const v of ['A','B'])el('visitor'+v).setAttribute('aria-pressed',String(visitor===v));
  put('mode', t('sandbox'));put('calendar',t('demoDay'));
  put('chosenDate',t('visitor'+visitor)+' · JST');put('price',t('sampleUnit'));
  put('hint',t(p?'waiting':booked?'ready':r?'resettable':records.some(x=>x.visitor===theirs()&&x.state!=='EXPIRED')?'rival':'start'));
  put('advice',t('holdRule').replace('{n}',lang?'3 min':'3分'));
  put('range',s===undefined?'—':stamp(s)+' – '+stamp(s+10));
  const buttons=slots.map(a=>{
    const who=active(a), status=who?(who.visitor===visitor?'mine':'taken'):'free';
    const isSelected=a===s&&status!=='taken'&&r?.state!=='EXPIRED';
    const b=node('button','slot '+status+(isSelected?' chosen':''));
    const label=t(status==='free'&&isSelected?'chosen':status);
    b.type='button';b.disabled=status==='taken';b.dataset.slot=a;
    b.setAttribute('aria-pressed',String(isSelected));b.setAttribute('aria-label',stamp(a)+' · '+label);
    b.append(node('span','at',stamp(a)),node('span','lbl',label));
    b.addEventListener('click',()=>choose(a));return b;
  });
  el('slots').replaceChildren(...buttons);
  if(old)buttons.find(b=>b.dataset.slot===old)?.focus({preventScroll:true});
  const recent=mine().slice(0,8).map(row=>{
    const b=node('button','ghost',stamp(row.slot)+' · '+t(row.state));
    b.setAttribute('aria-current',String(r?.id===row.id));b.addEventListener('click',()=>see(row));return b;
  });
  el('recent').replaceChildren(...recent);visible('recentSection',recent.length);
  put('stateLine',r?t(r.state):'');el('stateLine').toggleAttribute('empty',!r);
  el('stateLine').className=booked?'good':'';
  el('desk').classList.toggle('active',!!r);
  const detail={OPEN:'openSample',CHECK:'verification_pending',RECEIVED:'receiver_pending',BOOKED:'receiver_confirmed',USED:'admitted',EXPIRED:'expiredNote'};
  put('description',t(r?detail[r.state]:s===undefined?'empty': 'plan'));
  visible('description',r?.state!=='OPEN');
  visible('reserve',!r);el('reserve').disabled=s===undefined;
  const pairs={OPEN:['held','Open'],RECEIVED:['held','Received'],CHECK:['held','Unknown'],BOOKED:['confirmed','Paid'],USED:['used','Paid'],EXPIRED:['released','Expired']};
  visible('signals',!!r);el('signals').classList.toggle('verified',booked||r?.state==='USED');
  put('bookingState',r?t(pairs[r.state][0]):'');put('receiverState',r?pairs[r.state][1]:'');
  visible('timer',p);visible('pay',p);visible('lab',p);visible('ticket',booked);
  visible('check',p||booked);visible('admit',booked);visible('another',!!r&&!p);
  put('pay',t(r?.state==='OPEN'?'pay':'resolve'));
  put('check',t(booked?'recheck':'check'));put('expire',t('confirmExpiry'));
  el('receive').disabled=r?.state==='RECEIVED';el('outage').disabled=r?.state==='RECEIVED'||r?.state==='CHECK';
  put('code',booked?r.pass:'');put('eligibility',t('eligibility'));
  visible('events',!!r);
  el('audit').replaceChildren(...(r?[node('p','',t('ref')+': '+r.id),...r.history.map((d,i)=>node('p','',(i+1)+' · '+t(d)))]:[]));
  timer();
}
for(const kind of ['printer','tools','future'])el(kind+'Case').onclick=()=>setCase(kind);
for(const kind of ['tools','future'])el(kind+'Back').onclick=()=>{setCase('printer');el('printerCase').focus();};
el('copyPractice').onclick=copySample;
el('retryUsed').onclick=()=>{if(current()?.state==='USED')notify('refused');};
el('language').onclick=()=>{lang=1-lang;notify();render();};
el('visitorA').onclick=()=>chooseVisitor('A');el('visitorB').onclick=()=>chooseVisitor('B');
el('reset').onclick=()=>{
  records.length=0;visitor='A';selected.A=selected.B=slots[0];focus.A=focus.B=null;
  el('events').open=false;el('lab').open=false;notify();render();
};
el('reload').onclick=()=>{notify();render();};
el('reserve').onclick=()=>{
  const s=selected[visitor];if(pageKind!=='printer'||s===undefined||active(s)||open()||current())return;
  const r={visitor,id:'LP-'+String(++serial).padStart(3,'0'),slot:s,state:'OPEN',history:['OPEN'],end:Date.now()+180000,pass:''};
  records.push(r);el('lab').open=false;see(r);
};
el('another').onclick=()=>{notify();pickFree();el('lab').open=false;render();el('slots').querySelector('.slot.free')?.focus();};
for(const action of ['pay','receive','outage','expire']){
  el(action).onclick=()=>{
    const r=current();if(pageKind!=='printer'||!r||!pending.has(r.state))return;
    if(action!=='expire'&&!count(r)){timer();return;}
    if(action==='pay'){transition(r,'BOOKED');r.pass='DEMO-'+r.visitor+String(r.slot).padStart(3,'0')+'-'+r.id.slice(3).padStart(4,'0');}
    if(action==='expire')transition(r,'EXPIRED');
    if(action==='receive')transition(r,'RECEIVED');
    if(action==='outage'&&r.state!=='RECEIVED')transition(r,'CHECK');
    notify();render();moveToDesk();
  };
}
el('check').onclick=()=>{
  const r=current();if(!r)return;timer();
  if(r.state==='BOOKED'){el('events').open=true;notify('checkSame');}
  else notify('stillOpen');
};
el('admit').onclick=()=>{
  const r=current();if(pageKind!=='printer'||!r||r.state!=='BOOKED')return;
  transition(r,'USED'); r.pass=''; notify();render(); moveToDesk();
};
function tick(){
  let dirty=false;
  for(const r of records)if(!count(r)&&['OPEN','RECEIVED'].includes(r.state)){transition(r,'CHECK');dirty=true;}
  if(dirty)render();else timer();
}
setInterval(tick,500);
document.addEventListener('visibilitychange',tick);
render();
