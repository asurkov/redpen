
// Each doc's HTML into the element before it (isolated_html()), parsed apart from the page. Its ids and names
// become data-anchor, where follow() finds them, so none takes the place of the page's own ($('words'),
// document.body); by Element's own methods, as a doc's form overrides its own.
{const get=Element.prototype.getAttribute,set=Element.prototype.setAttribute,drop=Element.prototype.removeAttribute;
for(const j of document.querySelectorAll('script.html')){const t=j.previousElementSibling;t.innerHTML=JSON.parse(j.textContent);j.remove();
for(const e of (t.content||t).querySelectorAll('[id],[name]')){set.call(e,'data-anchor',get.call(e,'id')??get.call(e,'name'));drop.call(e,'id');drop.call(e,'name');}}}
const $=id=>document.getElementById(id),body=document.body,repo=body.dataset.repo,W=JSON.parse($('words').textContent);
// A sessionStorage or localStorage key of this review's: every review's page shares the server's origin.
const sk=k=>k+'@'+location.pathname.replace(/[^/]*$/,'');
// The words for accepting change x (null: none current); a plugin may set its own, per change.
let wordsOf=x=>W;
// Runs before changes xs are accepted (accepting) or taken back, one or a whole file's; a plugin may set
// its own, to act on what is on them.
let onAccept=async(xs,accepting)=>{};
// Runs once changes of a file are shown accepted, or taken back, in place (restate()): a plugin redraws what
// it drew of them.
let onRestate=file=>{};
const pos=$('pos'),next=$('next'),prev=$('prev'),acc=$('acc'),rev=$('rev'),rp=$('rp'),rq=$('rq'),rt=$('rt'),pop=$('pop'),pa=$('pa'),pr=$('pr');
// The status line is one line, cut short where narrow: its title holds it whole.
new MutationObserver(()=>pos.title=pos.textContent).observe(pos,{childList:true,characterData:true,subtree:true});
// The changes of base to head, each reviewed (accepted, x.done: class done) or still to review (see states()).
const groups=[],byG=new Map(),dones=new Map([...document.querySelectorAll('script.done')].map(j=>[j.closest('section'),new Set(JSON.parse(j.textContent))]));
for(const e of document.querySelectorAll('.v-diff .chg')){let x=byG.get(e.dataset.g);if(!x){const s=e.closest('section');
x={k:e.dataset.k,file:s.dataset.file,sec:s,view:'diff',done:!!dones.get(s)?.has(e.dataset.k),els:[]};byG.set(e.dataset.g,x);groups.push(x);}
x.els.push(e);if(x.done)e.classList.add('done');}
// The changes of the version last reviewed to the head, in the Since view: n and p step through them all,
// with no filter (each is new).
const sinceGroups=[];{const byS=new Map();for(const e of document.querySelectorAll('.v-since .chg')){let x=byS.get(e.dataset.g);
if(!x){const s=e.closest('section');x={k:e.dataset.k,file:s.dataset.file,sec:s,view:'since',els:[]};byS.set(e.dataset.g,x);sinceGroups.push(x);}x.els.push(e);}}
// What changed since the last review (see news()): per doc, the changes it touched, each with the changes
// of last review to now in it (x.since). Each is new: a blue edge on it, or on the block it is in; of a change
// in several boxes, on the boxes those touched (on).
const rounds=new Map([...document.querySelectorAll('script.round')].map(j=>[j.closest('section'),JSON.parse(j.textContent)]));
const blocks='p,li,dt,dd,td,th,h1,h2,h3,h4,h5,h6,pre,blockquote,figcaption';
for(const x of groups){const r=rounds.get(x.sec),on=r?.boxes?.[x.k];x.since=r?.fresh[x.k]||null;
if(x.since)x.els.forEach((e,i)=>{if(on&&!on.includes(i))return;e.classList.add('fresh');if(!e.classList.contains('blk'))e.closest(blocks)?.classList.add('fresh-b');});}
// A change of the Since view lies in changes of base to head (x.diffs, those whose x.since names it): accepting
// it accepts them, whole, and it reads as reviewed while they all are.
for(const x of sinceGroups){x.diffs=groups.filter(y=>y.sec===x.sec&&y.since?.includes(x.k));
x.done=x.diffs.length>0&&x.diffs.every(y=>y.done);if(x.done)x.els.forEach(e=>e.classList.add('done'));}
// The filter: which changes n and p step through and the status counts, all of them, the ones to review or
// the reviewed ones; ● new (onlyNew), pressed, narrows it to the ones in it new since the last review. It
// hides nothing (the body's class only-new says it is pressed, for styles). ● new counts the ones in the
// filter on; each filter's title says how many of its own are new. Beside it, the picker of the version last
// reviewed (see last_picker()): a pick posts it, and the page reloads into the rebuild.
const fb=$('fresh'),pk=$('lastp'),fresh=groups.some(x=>x.since),lasts=[...new Set([...rounds.values()].map(r=>r.last))],
since=pk?.dataset.last||(lasts.length===1?lasts[0]:'last review');
const fbs=[...document.querySelectorAll('#filt button')],inF={all:x=>true,todo:x=>!x.done,done:x=>x.done},
named={all:'changes',todo:'to review',done:W.accepted},count=(f,n)=>groups.filter(x=>inF[f](x)&&(!n||x.since)).length;
if(fresh)fb.onclick=()=>filter(filt,!onlyNew);
else if(pk?.dataset.last)Object.assign(fb,{textContent:'0 new',disabled:true,title:'Nothing changed since '+since});else fb.remove();
// The picker's list: each version with its subject, author, date and the lines the docs change from it to
// the head; ↑ ↓ (Home, End) move, ↵ picks, esc or a click elsewhere closes.
if(pk){const{versions,last,head}=JSON.parse(pk.dataset.versions),tb=pk.querySelector('button'),was=versions.find(v=>v.id===last),
ce=(t,c,x)=>Object.assign(document.createElement(t),{className:c},x),
when=d=>{const t=new Date(d);return isNaN(t)?'':t.toLocaleString(undefined,{month:'short',day:'numeric',
...(t.getFullYear()===new Date().getFullYear()?{hour:'2-digit',minute:'2-digit'}:{year:'numeric'})});},
tags={base:'base · all new',head:'head · nothing new',gone:'no longer in this diff'};
tb.title=was?'New marks: what changed from '+was.short+(was.date?' ('+when(was.date)+')':'')+' to the head, '+head+'. Click to pick another version':
'Pick the version you last reviewed: what changed from it to the head shows as new';
let menu=null;
const close=back=>{if(!menu)return;menu.remove();menu=null;tb.setAttribute('aria-expanded','false');if(back)tb.focus();};
const pick=async v=>{close();if(v.id===last)return;tb.textContent='since '+v.short+'…';tb.disabled=true;
try{await post('reviewed-at',{rev:v.id});location.reload();}catch(e){tb.disabled=false;tb.textContent=was?'since '+was.short:'new since…';pos.textContent='not saved: '+e.message;}};
const openMenu=()=>{menu=ce('div','lpm ui');menu.setAttribute('role','listbox');menu.setAttribute('aria-label','Version last reviewed');
menu.append(ce('div','lph',{textContent:'What changed after the version you pick, up to the head ('+head+'), shows as new. On the right: the lines changed since it.'}));
const rows=versions.map(v=>{const r=ce('div','lpo',{tabIndex:-1,title:v.subject}),on=v.id===last,top=ce('div','lpt'),st=ce('div','lpd');
r.setAttribute('role','option');r.setAttribute('aria-selected',on);
top.append(ce('code','',{textContent:v.short}),ce('span','lps',{textContent:v.subject||'(not in this clone)'}));
const meta=ce('div','lpw n',{textContent:[v.author,when(v.date)].filter(Boolean).join(' · ')});
for(const g of [v.tag&&tags[v.tag],on&&'last reviewed'].filter(Boolean))meta.append(ce('span','lpg'+(g==='last reviewed'?' lpg-on':''),{textContent:g}));
if(v.lines){const[a,d]=v.lines;if(a||d)st.append(ce('span','lpa',{textContent:'+'+a}),' ',ce('span','lpr',{textContent:'−'+d}));else st.textContent='none';}
r.append(ce('span','lpk',{textContent:on?'✓':''}),top,st,meta);
r.onclick=()=>pick(v);return r;});
menu.append(...rows);
menu.onkeydown=e=>{e.stopPropagation();const i=rows.indexOf(document.activeElement),k=e.key;
if(k==='ArrowDown'||k==='ArrowUp'){e.preventDefault();rows[Math.max(0,Math.min(rows.length-1,i+(k==='ArrowDown'?1:-1)))].focus();}
else if(k==='Home'||k==='End'){e.preventDefault();rows[k==='Home'?0:rows.length-1].focus();}
else if(k==='Enter'||k===' '){e.preventDefault();if(i>=0)pick(versions[i]);}
else if(k==='Escape'){e.preventDefault();close(true);}else if(k==='Tab')close();};
pk.append(menu);tb.setAttribute('aria-expanded','true');
const b=pk.getBoundingClientRect();menu.style.left=Math.max(8,Math.min(b.left,innerWidth-8-menu.offsetWidth))-b.left+'px';
(rows.find(r=>r.getAttribute('aria-selected')==='true')||rows[rows.length-1]).focus();};
tb.onclick=()=>menu?close():openMenu();
tb.addEventListener('keydown',e=>{if(e.key==='ArrowDown'&&!menu){e.preventDefault();e.stopPropagation();openMenu();}});
document.addEventListener('mousedown',e=>{if(menu&&!pk.contains(e.target))close();},true);}
// The versions compared (see timeline()): the views' and the points' dates, the page's counts under the
// line, and each point a way in: the base and the head open their views, the last reviewed the picker.
{const day=d=>{const t=new Date(d);return isNaN(t)?'':t.toLocaleDateString(undefined,{month:'short',day:'numeric',
...(t.getFullYear()===new Date().getFullYear()?{}:{year:'numeric'})});},tl=document.querySelector('.tl'),
view=v=>()=>document.querySelector('#views button[data-v='+v+']').click();
for(const b of document.querySelectorAll('#views button[data-date]'))b.title+=', '+day(b.dataset.date);
if(tl){const n=groups.length,m=groups.filter(x=>x.since).length,go=(cls,f,said)=>{const p=tl.querySelector(cls);if(!p)return;
p.querySelector('.tlw').textContent=p.dataset.date?' · '+day(p.dataset.date):'';if(f){p.dataset.go='';p.onclick=f;p.title+=' · '+said;}};
go('.tl-base',view('old'),'click to see it clean');go('.tl-head',view('new'),'click to see it clean');
go('.tl-last',pk&&(()=>pk.querySelector('button').click()),'click to pick another version');
// Under each span, its view and that view's own count of changes; with no view of its own, how many of the
// Diff's are new.
const ns=n=>n+' change'+(n===1?'':'s'),sv=document.querySelector('#views button[data-v=since]');
$('tl-all').textContent='Diff: '+ns(n);if($('tl-new'))$('tl-new').textContent=sv?sv.textContent+': '+ns(sinceGroups.length):m?m+' new':'nothing new';
// The counts under the line open the views of those diffs: the base's to the head, and the last reviewed's.
for(const[id,v]of[['tl-all','diff'],['tl-new','since']]){const s=$(id),b=document.querySelector('#views button[data-v='+v+']');
if(s&&b)Object.assign(s,{title:b.title+' · click to see it',onclick:view(v)}).dataset.go='';}}}
for(const b of fbs){const f=b.dataset.f,n=count(f),m=fresh&&count(f,true);b.dataset.label=b.textContent;b.append(' '+n);
if(m)b.title=n+' '+named[f]+', '+m+' of them new since '+since;
b.onclick=()=>filter(f);}
let cur=body.dataset.view,c=null,anchor=null,mark=null,req=null,filt='todo',onlyNew=false;
const listed=()=>cur==='since'?sinceGroups:groups,gi=x=>(x.view==='since'?sinceGroups:groups).indexOf(x),
L=()=>cur==='since'?sinceGroups:groups.filter(x=>x.view===cur&&inF[filt](x)&&(!onlyNew||x.since)),said=()=>(onlyNew?'new ':'')+named[filt];
function filter(f,o=onlyNew){filt=f;onlyNew=fresh&&o;body.classList.toggle('only-new',onlyNew);fbs.forEach(b=>b.setAttribute('aria-pressed',b.dataset.f===f));
if(fresh){const n=count(f),m=count(f,true);fb.textContent=m+' new'+(pk?'':' since '+since);fb.setAttribute('aria-pressed',onlyNew);fb.disabled=!m&&!onlyNew;
fb.title=onlyNew?'Stepping through the '+m+' of the '+n+' '+named[f]+' that are new since '+since+'; click for all '+n:'Step through only the '+m+' of the '+n+' '+named[f]+' that are new since '+since;}
status();}
// A change's removed (-) or added (+) text: an inline <del>/<ins>, or a whole block's old/new part.
const part=(e,s)=>e.classList.contains('blk')?e.querySelector(s==='-'?'.old':'.now')?.textContent||'':e.tagName===(s==='-'?'DEL':'INS')?e.textContent:'';
const txt=(x,s)=>x.els.map(e=>part(e,s)).join(' ').replace(/\s+/g,' ').trim();
function summary(x){const d=txt(x,'-'),i=txt(x,'+');return [d&&'−'+d,i&&'+'+i].filter(Boolean).join(' ').slice(0,300);}
// n and p step from the current change; with none, from the height clicked last (mark, in page
// coordinates) or else the change current last, while on screen; otherwise from the top of the screen.
function step(d){const l=L(),top=document.querySelector('header').getBoundingClientRect().bottom;
const m=c&&c.view===cur?c:mark===null&&anchor&&anchor.view===cur&&inView(anchor)?anchor:null;
if(m)return (d>0?l.find(x=>gi(x)>gi(m)):l.findLast(x=>gi(x)<gi(m)))||null;
const y=mark!==null&&mark-scrollY>top&&mark-scrollY<innerHeight?mark-scrollY:top,r=x=>x.els.find(e=>e.offsetParent)?.getBoundingClientRect();
return (d>0?l.find(x=>r(x)?.bottom>y):l.findLast(x=>r(x)?.top<y))||null;}
// The doc a change is in, where there are several. With nothing current, the filter's counts say it all.
const where=x=>new Set(groups.map(y=>y.file)).size>1?' · '+x.file:'';
// Accept (a) reads by the current change: accept on one to review, unaccept on a reviewed one.
function status(){const l=L(),i=l.indexOf(c);prev.disabled=!step(-1);next.disabled=!step(1);
const w=wordsOf(c),un=!!c?.done;acc.disabled=!accepts(c);acc.textContent=un?w.unaccept:w.accept;acc.classList.toggle('primary',!un);
acc.title=un?w.unaccept_title:w.accept_title;
pos.textContent=cur==='since'?(i>=0?(i+1)+' of ':'')+l.length+' change'+(l.length===1?'':'s')+' since '+since+(c?.done?' · '+W.accepted:'')+(c?where(c):''):
cur!=='diff'?W.select:i>=0?(i+1)+' of '+l.length+' '+said()+where(c):
c?'change '+(gi(c)+1)+' of '+groups.length+' · '+(c.done?W.accepted:'to review')+(c.since?' · new':'')+where(c):'';pos.title=pos.textContent;}
function focus(x,scroll=true){hidePop();if(c)c.els.forEach(e=>e.classList.remove('cur'));c=x;if(x){anchor=x;mark=null;}
if(c){c.els.forEach(e=>e.classList.add('cur'));if(scroll)c.els.find(e=>e.offsetParent)?.scrollIntoView({block:'center',behavior:'smooth'});}status();}
function go(d){const x=step(d);if(x)focus(x);}
async function post(url,data){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
if(!r.ok)throw new Error(url+' '+r.status);return r.json();}
// An accept moves the change into the accepted copy, an unaccept takes it back out, in one request, and the
// page shows it so in place (moveIn()). It stays where it is: the next change in the filter becomes current
// only if it is already in view; otherwise nothing is current and n goes to it.
// In the Since view, it moves the changes of base to head the current one lies in, the ones not yet as it goes.
function accepts(x){return !!x&&x.view===cur&&(cur==='diff'||cur==='since'&&x.diffs.length>0);}
async function accept(){if(!accepts(c))return;const x=c,l=L(),nx=l.find(y=>gi(y)>gi(x))||l.findLast(y=>gi(y)<gi(x))||null,
xs=x.view==='since'?x.diffs.filter(y=>y.done===x.done):[x];
try{await onAccept(xs,!x.done).catch(()=>{});await moveIn(x.done?'unaccept':'accept',x.file,{keys:xs.map(y=>y.k)});}catch(e){pos.textContent='not saved: '+e.message+' (is the docdiff server running?)';return;}
focus(nx&&inView(nx)?nx:null,false);if(!c)anchor=x;}
// Moves changes of a file into the accepted copy, or out of it, and shows the file's changes as they then
// stand, by the keys the server says read as accepted; it rebuilds the page behind, under a build the page
// takes as its own (builds), so it does not load again.
async function moveIn(a,file,data){const r=await post(a,{file,...data});builds.add(r.build);restate(file,r.done);}
function restate(file,done){const ks=new Set(done);
for(const x of groups)if(x.file===file){x.done=ks.has(x.k);x.els.forEach(e=>e.classList.toggle('done',x.done));}
for(const x of sinceGroups)if(x.file===file){x.done=x.diffs.length>0&&x.diffs.every(y=>y.done);x.els.forEach(e=>e.classList.toggle('done',x.done));}
recount();onRestate(file);filter(filt);}
// The counts the build wrote, made again from the changes as they stand: the filter's, each doc's line at
// the top (its first text; plugins add to the rest) and its bar's buttons, and the publish and commit
// buttons' files.
function recount(){for(const b of fbs){const f=b.dataset.f,n=count(f),m=fresh&&count(f,true);b.textContent=b.dataset.label+' '+n;
if(m)b.title=n+' '+named[f]+', '+m+' of them new since '+since;}
const per=new Map();for(const x of groups){const p=per.get(x.file)||[0,0];p[x.done?1:0]++;per.set(x.file,p);}
for(const s of document.querySelectorAll('section[data-file]')){const[t,d]=per.get(s.dataset.file)||[0,0],
t0=document.querySelector('.files a[href="#'+s.id+'"]+.n')?.firstChild;
if(t0?.nodeType===3&&t0.textContent)t0.textContent=t+' to review · '+d+' '+W.accepted;
s.querySelectorAll('.accf').forEach(b=>b.hidden=b.dataset.a==='accept'?!t:!d);}
const pb=$('pub');if(pb){const fs=[...per].filter(([,[,d]])=>d).map(([f,[,d]])=>[f,d]);
Object.assign(pb,{hidden:!fs.length,textContent:'⇪ publish accepted ('+fs.reduce((a,[,d])=>a+d,0)+')',title:'Publish the accepted changes of '+fs.length+' file(s)'});pb.dataset.files=JSON.stringify(fs);}
const cb=$('cmt');if(cb){const fs=[...per].filter(([,[t,d]])=>d&&!t).map(([f])=>f),ws=[...per].filter(([,[t,d]])=>d&&t).map(([f,[t]])=>[f,t]);
Object.assign(cb,{hidden:!fs.length,textContent:'⇪ commit accepted ('+fs.length+')',title:'Commit the '+fs.length+' file(s) whose changes are all accepted, as they read on disk'});
cb.dataset.files=JSON.stringify(fs);cb.dataset.waiting=JSON.stringify(ws);}}
function inView(x){const top=document.querySelector('header').getBoundingClientRect().bottom;
return x.els.some(e=>{const r=e.getBoundingClientRect();return e.offsetParent&&r.bottom>top&&r.top<innerHeight;});}
document.querySelectorAll('.accf').forEach(b=>b.onclick=async()=>{const s=b.closest('section'),a=b.dataset.a==='accept';
try{await onAccept(groups.filter(x=>x.sec===s&&x.done!==a),a).catch(()=>{});await moveIn(b.dataset.a,s.dataset.file,{all:true});}
catch(e){pos.textContent='not saved: '+e.message;}});
// A doc's bar copies the doc (see copy_options()). One option is the button itself. Several open from it
// as a strip of icons beside it, over the bar, so nothing moves (a click or ↵; ← → move, esc or a click
// elsewhere closes), and what the pointed or focused one copies shows under it; a copied one turns ✓ and
// says what went, then the strip closes. An option holds its text, or where to ask for it ({text, html,
// said}), asked as soon as it is pointed at, so the copy on its click need not wait.
{const tick='<svg viewBox="0 0 24 24"><path fill="currentColor" d="M 20.292969 5.2929688 L 9 16.585938 L 4.7070312 12.292969 L 3.2929688 13.707031 L 9 19.414062 L 21.707031 6.7070312 L 20.292969 5.2929688 z"/></svg>';
const held=x=>x.held||(x.held=x.dataset.get?fetch(x.dataset.get).then(r=>{if(!r.ok)throw new Error(r.status);return r.json();}):Promise.resolve({text:x.dataset.text}));
const copied=async x=>{try{const g=await held(x);return await copy(g.text,g.html)&&g;}catch(e){return null;}finally{x.held=null;}};
document.querySelectorAll('button.cpath:not([aria-haspopup])').forEach(b=>{const words=b.textContent;
b.onclick=async()=>{b.textContent=await copied(b)?'copied':'copying failed';setTimeout(()=>b.textContent=words,1500);};});
let shut=null;
document.querySelectorAll('.cpy').forEach(w=>{const b=w.firstElementChild,o=b.nextElementSibling,items=[...o.children];let t=null,timer=0,busy=false;
// Kept inside the window, where the bar leaves no room beside the button.
const fit=x=>{x.style.marginLeft='';const over=x.getBoundingClientRect().right-(document.documentElement.clientWidth-8);if(over>0)x.style.marginLeft=-over+'px';};
const tip=(lead,rest)=>{t?.remove();t=null;if(!lead||o.hidden)return;t=document.createElement('span');t.className='cpt';
t.append(Object.assign(document.createElement('b'),{textContent:lead}),' '+rest);w.append(t);fit(t);};
const say=x=>tip(x.getAttribute('aria-label'),x.dataset.note);
const open=(on,keyed)=>{if(on&&shut&&shut!==open)shut(false);shut=on?open:null;clearTimeout(timer);o.hidden=!on;w.classList.toggle('open',on);b.setAttribute('aria-expanded',on);
for(const x of items){x.held=null;if(x.icon){x.innerHTML=x.icon;x.icon=null;x.classList.remove('ok');}}tip();if(on){fit(o);if(keyed)items[0].focus();}};
b.onclick=e=>open(o.hidden,!e.detail);
for(const x of items){x.onmouseenter=x.onfocus=()=>{if(busy||x.icon)return;say(x);held(x).catch(()=>{});};
x.onmouseleave=()=>{if(busy||items.some(y=>y.icon))return;x.held=null;const f=items.find(y=>y===document.activeElement);f?say(f):tip();};
x.onclick=async()=>{const had=w.contains(document.activeElement);busy=true;tip('copying…','');const g=await copied(x);if(had&&!w.contains(document.activeElement))x.focus();busy=false;
if(o.hidden)return;if(!g){tip('copying failed','');return;}clearTimeout(timer);for(const y of items)if(y.icon){y.innerHTML=y.icon;y.icon=null;y.classList.remove('ok');}
x.icon=x.innerHTML;x.innerHTML=tick;x.classList.add('ok');tip('✓ copied',g.said||x.getAttribute('aria-label'));
timer=setTimeout(()=>{const within=w.contains(document.activeElement);open(false);if(within)b.focus();},1100);};}
w.addEventListener('keydown',e=>{const i=items.indexOf(document.activeElement),n=items.length,k=e.key;
if(k==='Escape'&&!o.hidden){open(false);b.focus();}
else if(i>=0&&(k==='ArrowRight'||k==='ArrowDown'))items[(i+1)%n].focus();
else if(i>=0&&(k==='ArrowLeft'||k==='ArrowUp'))items[(i+n-1)%n].focus();
else if(i>=0&&k==='Home')items[0].focus();else if(i>=0&&k==='End')items[n-1].focus();
else if(e.target===b&&o.hidden&&(k==='ArrowRight'||k==='ArrowDown'))open(true,true);
else return;e.preventDefault();e.stopPropagation();});
w.addEventListener('focusout',e=>{if(!busy&&!o.hidden&&e.relatedTarget&&!w.contains(e.relatedTarget))open(false);});});
document.addEventListener('click',e=>{if(shut&&!e.target.closest('.cpy.open'))shut(false);});}
// Publish runs the --publish command on each file's accepted changes in turn. Its panel asks first, shows
// which file is being published, then what each printed; the page reloads on Done. (No confirm() or
// alert(): an embedded browser may block them, and then nothing would happen.)
const pb=document.getElementById('pub');if(pb){const pp=document.getElementById('pp'),pt=document.getElementById('pt'),
pc=document.getElementById('pc'),ps=document.getElementById('ps');let fs=[];
pb.onclick=()=>{fs=JSON.parse(pb.dataset.files);pt.textContent='Publish the accepted changes?\n\n'+fs.map(([f,n])=>f+': '+n+' change(s)').join('\n');pp.hidden=false;ps.focus();};
pc.onclick=()=>{pp.hidden=true;};
ps.onclick=async()=>{if(ps.dataset.done){location.reload();return;}pc.hidden=true;ps.disabled=pb.disabled=true;const said=[];
for(const[i,[f]]of fs.entries()){pb.textContent=ps.textContent='publishing '+(i+1)+' of '+fs.length+'…';pt.textContent=[...said,'Publishing '+f+'…'].join('\n\n');
try{const r=await fetch('publish',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({file:f})});
said.push((r.ok?'✓ Published ':'✗ Not published ')+f+'\n'+(await r.text()).trim());}catch(e){said.push('✗ Not published '+f+': '+e.message);}}
pt.textContent=said.join('\n\n');ps.textContent='Done';ps.disabled=false;ps.dataset.done=1;ps.focus();};}
// Commit accepted, with --commit: its panel lists the files it commits, as they read on disk, and the ones
// still waiting on changes to review; the message is editable (↵ commits); the page reloads on Done.
const cb=document.getElementById('cmt');if(cb){const cp=document.getElementById('cmp'),cx=document.getElementById('cmx'),cm=document.getElementById('cmm'),
cc=document.getElementById('cmc'),cs=document.getElementById('cms');let fs=[],ws=[];
cb.onclick=()=>{fs=JSON.parse(cb.dataset.files);ws=JSON.parse(cb.dataset.waiting);cx.textContent='Commit, as they read on disk:\n'+fs.join('\n')+(ws.length?'\n\nNot these, with changes still to review:\n'+ws.map(([f,n])=>f+': '+n).join('\n'):'');
cm.value=cm.value||'Update '+fs.join(', ');cp.hidden=false;cm.focus();};cc.onclick=()=>{cp.hidden=true;};
cs.onclick=async()=>{if(cs.dataset.done){location.reload();return;}cs.disabled=cb.disabled=true;cs.textContent='committing…';let t;
try{const r=await fetch('commit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({files:fs,message:cm.value})});t=(r.ok?'✓ ':'✗ ')+(await r.text()).trim();}
catch(e){t='✗ '+e.message;}cx.textContent=t;cs.textContent='Done';cs.disabled=false;cs.dataset.done=1;cc.hidden=true;cs.focus();};
cm.addEventListener('keydown',e=>{e.stopPropagation();if(e.key==='Enter'){e.preventDefault();cs.click();}if(e.key==='Escape')cc.click();});}
function hidePop(){pop.hidden=true;popX=null;}
if(fresh)fb.title='Changed since your last review, at '+lasts.join(', ')+': n and p step through these alone. '+
'Once every new change is reviewed, the next update counts from the version you have now.';
// A new change's diff since its last review: the blocks of last review to now that it holds, in a card under it.
const sc=$('since'),psn=$('psn');
function showSince(x){if(!x?.since)return;const t=x.sec.querySelector('template.since'),bs=[];hidePop();
for(const k of x.since)for(const e of t.content.querySelectorAll('.chg[data-k="'+k+'"]')){let b=e;
while(b.parentNode!==t.content&&!(b.tagName==='LI'&&b.parentNode.parentNode===t.content))b=b.parentNode;if(!bs.includes(b))bs.push(b);}
const h=document.createElement('div'),bd=document.createElement('div'),close=document.createElement('button');let list=null;
h.className='sch';h.textContent='What changed here since your review at '+rounds.get(x.sec).last;close.textContent='×';close.title='Close (esc)';
close.onclick=()=>{sc.hidden=true;};h.append(close);bd.className='scb';
for(const b of bs){if(b.tagName!=='LI'){list=null;bd.append(b.cloneNode(true));continue;}
if(!list||list.from!==b.parentNode){list=b.parentNode.cloneNode(false);list.from=b.parentNode;bd.append(list);}list.append(b.cloneNode(true));}
sc.replaceChildren(h,bd);sc.hidden=false;const r=(x.els.find(e=>e.offsetParent)||x.els[0]).getBoundingClientRect(),w=Math.min(760,innerWidth-16);
sc.style.width=w+'px';sc.style.maxHeight=Math.max(160,innerHeight*.6)+'px';sc.style.left=Math.max(8,Math.min(r.left,innerWidth-w-8))+scrollX+'px';
sc.style.top=r.bottom+scrollY+6+'px';sc.scrollTop=0;sc.scrollIntoView({block:'nearest',behavior:'smooth'});}
document.addEventListener('click',e=>{if(!e.target.closest('#since,#pop'))sc.hidden=true;});
// Plugins' buttons per change (see load_plugins): [label, key, href], href opened in a new tab.
const acts=new Map([...document.querySelectorAll('script.acts')].map(j=>[j.closest('section'),JSON.parse(j.textContent)]));
const actsOf=x=>x&&acts.get(x.sec)?.[x.k]||[];let popX=null;
// Under a clicked change x: accept, revisit and the plugins' buttons. Under the end of a text selection: revisit only.
function showPop(r,withAccept,x){pa.hidden=!withAccept;psn.hidden=!x?.since;if(x?.since){const l=rounds.get(x.sec).last;
psn.textContent='Δ since '+l;psn.title='What changed in it since your review at '+l+' (s)';}pa.textContent=x?.done?'↺':'✓';pa.title=x?.done?wordsOf(x).unaccept_key:wordsOf(x).accept_key;popX=x||null;
pop.querySelectorAll('.act').forEach(b=>b.remove());
for(const[label,key,href]of actsOf(x)){const b=document.createElement('a');b.className='act';b.textContent=label;b.title=label+' ('+key+')';
b.href=href;b.target='_blank';b.rel='noopener';b.onmousedown=e=>e.preventDefault();b.onclick=hidePop;pop.append(b);}
pop.hidden=false;
pop.style.left=Math.max(8,Math.min(r.left,innerWidth-pop.offsetWidth-8))+scrollX+'px';pop.style.top=r.bottom+scrollY+4+'px';}
// A link opens elsewhere or leads back. One to the web opens in the default browser (the server opens it, as
// the page may be in an embedded browser), or failing that in a new tab; one to docdiff's own pages
// (127.0.0.1) in a new tab; in the doc, one into the doc goes to its target (follow()), and one to another doc
// (links are not rewritten) does nothing. With a modifier key the browser follows any link as usual.
document.addEventListener('click',e=>{const a=e.target.closest('a[href]');if(!a||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey||e.button)return;
const web=/^https?:/.test(a.getAttribute('href'));
if(web&&!['127.0.0.1','localhost'].includes(new URL(a.href).hostname)){e.preventDefault();
fetch('open',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:a.href})})
.then(r=>{if(!r.ok)throw new Error(r.status);}).catch(()=>window.open(a.href,'_blank','noopener'));return;}
if(!a.closest('main')||a.classList.contains('lnk'))return;e.preventDefault();if(web)window.open(a.href,'_blank','noopener');else follow(a);},true);
// A link into the doc goes to its target in the view on screen, flashed: the shown copy (not one a change
// removed), by its data-anchor (its id or name in the doc). The history entry it leaves holds where
// the page was, so Back returns there; until then a chip offers the same.
const back=Object.assign(document.createElement('button'),{id:'ddback',className:'ui',textContent:'↩ Back to where you were',hidden:true});
back.onclick=()=>history.back();body.append(back);
function follow(a){const h=a.getAttribute('href');if(!h.startsWith('#')||h.length<2)return;const id=CSS.escape(decodeURIComponent(h.slice(1))),
ts=[...(document.querySelector('.v-'+cur)||document).querySelectorAll('[id="'+id+'"],[data-anchor="'+id+'"]')],seen=x=>x.getClientRects().length,
t=ts.find(x=>seen(x)&&!x.closest('del,.was'))||ts.find(seen);if(!t)return;
history.replaceState({...history.state,ddY:scrollY},'');history.pushState({ddAway:1},'');
t.scrollIntoView({block:'center',behavior:'smooth'});t.classList.add('ddhit');setTimeout(()=>t.classList.remove('ddhit'),1600);back.hidden=false;}
addEventListener('popstate',e=>{if(e.state?.ddY!=null){scrollTo({top:e.state.ddY,behavior:'smooth'});back.hidden=true;}else back.hidden=!e.state?.ddAway;});
// A link to another of the project's links (class lnk: the strip of versions, a doc's counts) opens it at
// the doc being read, at the paragraph on the reading line (near: how it starts; by: how far the line is
// into it), or else as far into the doc.
const leaves=s=>[...s.querySelectorAll('.v-'+cur+' :is(p,li,h1,h2,h3,h4,h5,h6,pre,tr)')].filter(x=>x.offsetParent&&!x.querySelector('p,li,pre,tr'));
const reads=(x,drop)=>{const y=x.cloneNode(true);y.querySelectorAll(drop).forEach(z=>z.remove());return y.textContent.replace(/\s+/g,' ').trim();};
document.addEventListener('click',e=>{const a=e.target.closest('a.lnk');if(!a)return;a.dataset.href=a.dataset.href||a.getAttribute('href');
if(a.dataset.href.includes('#'))return;const at=place();let to='';
if(at&&at.r>0){const s=[...document.querySelectorAll('section')].find(s=>s.dataset.file===at.file);
const x=leaves(s).find(x=>x.getBoundingClientRect().bottom>80),near=x&&(reads(x,'del')||reads(x,'ins')).slice(0,48);
to='#file='+encodeURIComponent(at.file)+'&at='+at.r.toFixed(3)+(near?'&near='+encodeURIComponent(near)+'&by='+Math.round(80-x.getBoundingClientRect().top):'');}
a.setAttribute('href',a.dataset.href+to);},true);
// Clicks on the page's controls (plugins mark theirs .ui) are not clicks on the text.
document.addEventListener('click',e=>{if(e.target.closest('header,.what,.files,#pop,.panel,.ui')||!getSelection().isCollapsed)return;
// A removed block's summary only folds and unfolds it.
if(e.target.closest('summary')){hidePop();return;}
const t=e.target.closest('.v-'+cur+' .chg');
if(t){focus(listed().find(x=>x.view===cur&&x.els.includes(t)),false);showPop(t.getBoundingClientRect(),accepts(c),c);}
else{mark=e.clientY+scrollY;focus(null,false);}});
// Without a current change, where n and p start moves with the screen.
addEventListener('scroll',()=>{if(!c)status();},{passive:true});
// Runs once the click has settled: clicking inside a selection clears it only after the click handler.
document.addEventListener('mouseup',e=>{if(e.target.closest('header,.what,.files,#pop,.panel,.ui'))return;setTimeout(()=>{const s=getSelection();
if(s.isCollapsed||!s.rangeCount){if(!popX)hidePop();return;}
if(!s.anchorNode.parentElement?.closest('main .v'))return;
mark=e.clientY+scrollY;if(!c)status();
const rs=s.getRangeAt(0).getClientRects();if(rs.length)showPop(rs[rs.length-1],false);});});
[pa,pr,psn].forEach(b=>b.onmousedown=e=>e.preventDefault());
pa.onclick=()=>{hidePop();accept();};pr.onclick=()=>{hidePop();openRev(grab());};psn.onclick=()=>showSince(popX);
const vb=[...document.querySelectorAll('.seg button[data-v]')],views=vb.map(b=>b.dataset.v);
function view(v){if(v===cur)return;hidePop();sc.hidden=true;
const secs=[...document.querySelectorAll('section')];let s=secs[0],r=0;
for(const x of secs){const b=x.getBoundingClientRect();if(b.bottom>80){s=x;r=Math.max(0,80-b.top)/Math.max(1,b.height);break;}}
body.classList.replace('show-'+cur,'show-'+v);cur=v;vb.forEach(b=>b.setAttribute('aria-pressed',b.dataset.v===v));
if(c&&c.view!==v)focus(null,false);else status();
if(s){const b=s.getBoundingClientRect();scrollTo(0,scrollY+b.top+r*b.height-80);}}
// The selected text as it now reads: deleted words and folded old blocks left out, unless that is
// all the selection holds.
function quoteOf(s){const f=s.getRangeAt(0).cloneContents();f.querySelectorAll('del,.was').forEach(e=>e.remove());
return f.textContent.replace(/\s+/g,' ').trim()||s.toString().trim();}
function grab(){const s=getSelection();
if(!s.isCollapsed&&s.rangeCount&&!rp.contains(s.anchorNode))return{quote:quoteOf(s),el:s.anchorNode.parentElement};
return c?{quote:summary(c),el:c.els[0],key:c.k}:null;}
function heading(el){const v=el.closest('.v');if(!v)return '';
const h=[...v.querySelectorAll('h1,h2,h3,h4')].filter(h=>h.compareDocumentPosition(el)&Node.DOCUMENT_POSITION_FOLLOWING).pop();
if(!h)return '';const k=h.cloneNode(true);k.querySelectorAll('del').forEach(d=>d.remove());return k.textContent.trim();}
// g: the text revisited (quote), an element in it (el), its change's key, fields plugins add to the
// request, and words on what it goes on from (context), shown above the quote. A part of the quote the
// ask is about (focus) shows in its place; Claude gets the whole quote, and the part after it.
function openRev(g){const s=g&&g.el.closest('section');if(!s){pos.textContent='select text, or step to a change, then press r';return;}
req={file:s.dataset.file,section:heading(g.el),quote:g.quote,view:cur,key:g.key,...g.fields,...(g.focus?{focus:g.focus}:{})};rq.textContent=g.focus||g.quote;
const x=[g.context,g.focus&&'on the part you selected'].filter(Boolean).join(', ');$('rx').textContent=x;$('rx').hidden=!x;rp.hidden=false;rt.focus();}
function closeRev(){rp.hidden=true;rt.value='';req=null;}
// Text for the clipboard; with h, that as formatted text (HTML) beside it, for a paste that keeps formatting.
async function copy(t,h){try{await(h?navigator.clipboard.write([new ClipboardItem({'text/plain':new Blob([t],{type:'text/plain'}),'text/html':new Blob([h],{type:'text/html'})})]):navigator.clipboard.writeText(t));return true;}
catch(e){const a=document.createElement('textarea'),both=e=>{e.clipboardData.setData('text/plain',t);e.clipboardData.setData('text/html',h);e.preventDefault();};
a.value=t;body.append(a);a.select();if(h)document.addEventListener('copy',both);const done=document.execCommand('copy');document.removeEventListener('copy',both);a.remove();return done;}}
// The request as Claude reads it: what it is about (a plugin may lead it its own way: lead), the quote, the ask.
async function send(){const ask=rt.value.trim();if(!ask||!req)return;
const q=t=>'> '+t.replace(/\n/g,'\n> '),text=(req.lead||W.prompt+repo+'/'+req.file+(req.section?', section "'+req.section+'"':'')+(req.view==='old'?' (old version)':''))+':\n'+q(req.quote)+
(req.focus?'\n\nAbout this part of it:\n'+q(req.focus):'')+'\n\n'+ask;
let queued=true,got={};try{got=await post('revisit',{...req,prompt:ask,text});}catch(e){queued=false;}
// The server says whether Claude is watching (watched), and else when it reaches the session that ran the
// review (delivery: at once, as its turn ends, or with your next message); with neither, the clipboard is the way in.
const watched=queued&&got.watched,goes={now:'goes to Claude at once',turn:'goes to Claude when its turn ends',
message:'goes to Claude with your next message in the chat'}[queued&&got.delivery];
closeRev();pos.textContent=W.sent+': '+(watched?'sent, Claude is watching':goes?'sent, '+goes:await copy(text)?
'copied; nobody is watching, paste it in the chat':'not sent: nobody is watching and copying failed');}
rev.onmousedown=e=>e.preventDefault();rev.onclick=()=>openRev(grab());
$('rs').onclick=send;$('rc').onclick=closeRev;
rt.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send();}if(e.key==='Escape')closeRev();});
next.onclick=()=>go(1);prev.onclick=()=>go(-1);acc.onclick=accept;vb.forEach(b=>b.onclick=()=>view(b.dataset.v));
document.addEventListener('keydown',e=>{if(e.target.closest('input,textarea')||e.metaKey||e.ctrlKey||e.altKey)return;
if(e.key==='Escape'){hidePop();sc.hidden=true;}
if(e.key==='v')view(views[(views.indexOf(cur)+1)%views.length]);
if(e.key==='r'){e.preventDefault();openRev(grab());}
if(cur==='old'||cur==='new')return;
if(e.key==='n'||e.key==='j')go(1);if(e.key==='p'||e.key==='k')go(-1);if(e.key==='a')accept();if(e.key==='s')showSince(c);
const a=actsOf(c).find(a=>a[1]===e.key);if(a)open(a[2],'_blank','noopener');});
// Every reload keeps the view, the filter, the current change and the place in the doc; a rebuild reloads
// the page, unless a panel is open (a revisit, or a plugin's, being typed).
history.scrollRestoration='manual';
function place(){const secs=[...document.querySelectorAll('section')];
for(const x of secs){const b=x.getBoundingClientRect();if(b.bottom>80)return{file:x.dataset.file,r:Math.max(0,80-b.top)/Math.max(1,b.height)};}return null;}
addEventListener('pagehide',()=>{try{sessionStorage.setItem(sk('docdiff'),JSON.stringify({view:cur,filter:filt,fresh:onlyNew,at:place(),c:c&&[c.file,c.k],ci:c?L().indexOf(c):-1,a:anchor&&[anchor.file,anchor.k]}));}catch(e){}});
// The views before the filter, To review, Reviewed and Diff, are its filters now; the filter new before ● new
// was the filter All with ● new.
const was={review:'todo',acc:'done',diff:'all'};
function restore(){let st=null;try{st=JSON.parse(sessionStorage.getItem(sk('docdiff')));}catch(e){}if(!st)return;
const find=p=>p&&listed().find(x=>x.view===cur&&x.file===p[0]&&x.k===p[1])||null;
if(views.includes(st.view)&&st.view!==cur){body.classList.replace('show-'+cur,'show-'+st.view);cur=st.view;vb.forEach(b=>b.setAttribute('aria-pressed',b.dataset.v===cur));}
const f=st.filter==='new'?'all':st.filter||was[st.view];if(inF[f])filt=f;onlyNew=fresh&&(!!st.fresh||st.filter==='new');
anchor=find(st.a);const x=find(st.c)||(st.c&&L()[Math.min(st.ci,L().length-1)]);if(x)focus(x,false);
const back=()=>{const s=st.at&&[...document.querySelectorAll('section')].find(z=>z.dataset.file===st.at.file);
if(s){const b=s.getBoundingClientRect();scrollTo(0,scrollY+b.top+st.at.r*b.height-80);}};
document.readyState==='complete'?back():addEventListener('load',back);}
// The page's own builds: the one it loaded and those its accepts made behind it (moveIn()). Another is the
// repo's or docdiff's having moved on, and the page loads it.
const builds=new Set([body.dataset.build]);
setInterval(()=>fetch('build.json').then(r=>r.json()).then(b=>{if(!builds.has(b.id)&&!document.querySelector('.panel:not([hidden])'))location.reload();}).catch(()=>{}),1500);
restore();filter(filt);
// A link to #file=<name> (from gdocsync's docs list, say) opens the page at that doc, just below the header,
// or &at=<part of it, 0 to 1> into it, or at its paragraph that starts &near, the reading line &by pixels
// into it (of the ones that start so, the one nearest &at); and &view=<view> in that view, or with the
// filter that view was before (review, acc, diff).
{const at=()=>{const q=new URLSearchParams(location.hash.slice(1)),want=q.get('file')||'',s=want&&[...document.querySelectorAll('section')].find(s=>s.dataset.file===want);
if(!want)return;history.replaceState(null,'',location.pathname);const v=q.get('view');
if(was[v]){view('diff');filter(was[v],false);}else if(views.includes(v))view(v);
const r=Math.min(1,Math.max(0,parseFloat(q.get('at'))||0)),near=q.get('near');
const go=()=>{const sb=s.getBoundingClientRect(),off=x=>Math.abs((x.getBoundingClientRect().top-sb.top)/Math.max(1,sb.height)-r);
const x=near&&leaves(s).filter(x=>['del','ins','none'].some(d=>reads(x,d).startsWith(near))).sort((a,b)=>off(a)-off(b))[0];
scrollTo(0,scrollY+(x?x.getBoundingClientRect().top+(parseFloat(q.get('by'))||0)-80:sb.top+(r?r*sb.height-80:-document.querySelector('header').offsetHeight-8)));};
if(s)document.readyState==='complete'?go():addEventListener('load',go);};at();addEventListener('hashchange',at);}
