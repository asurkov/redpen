
// Specs not rendered yet: each side loads in a frame on localhost, another origin than this page's
// 127.0.0.1, so the spec's own scripts cannot reach this page or post to the server. ReSpec renders it
// there and RENDER posts the result up, which comes into this page only cleaned of anything that runs.
// The server keeps the renders and rebuilds, and the page reloads into the diff.
const frames=[...document.querySelectorAll('iframe.render')];
if(frames.length)Promise.all(frames.map(f=>new Promise(ok=>{const state=f.closest('section').querySelector('.state');
const fail=m=>{state.textContent='· not rendered: '+m;ok(null);},late=setTimeout(()=>fail('timed out'),120000);
addEventListener('message',e=>{if(e.source!==f.contentWindow)return;clearTimeout(late);
typeof e.data?.html==='string'?ok({id:f.dataset.id,html:inert(e.data.html)}):fail(e.data?.error||'no result');});
f.src='http://localhost:'+location.port+location.pathname.replace(/[^/]*$/,'')+f.dataset.src;}))).then(rs=>{rs=rs.filter(Boolean);
if(rs.length)post('rendered',{renders:rs}).catch(e=>{pos.textContent='renders not saved: '+e.message;});});
function inert(h){const d=new DOMParser().parseFromString(h,'text/html');
d.querySelectorAll('script,iframe,frame,object,embed,base,meta,link,style,form').forEach(e=>e.remove());
for(const e of d.body.querySelectorAll('*'))for(const a of [...e.attributes])
if(/^on/i.test(a.name)||/^\s*javascript:/i.test(a.value))e.removeAttribute(a.name);
return d.body.innerHTML;}
// A suggestion's render (see suggested() on the server): the spec in a frame of its own, as a side renders,
// its result posted to the server in place. Resolves once the server has it; rejects with why not.
function renderSuggested(id,src){return new Promise((ok,no)=>{const f=document.createElement('iframe'),
done=m=>{clearTimeout(late);removeEventListener('message',on);f.remove();m?no(new Error(m)):ok();},late=setTimeout(()=>done('timed out'),120000),
on=e=>{if(e.source!==f.contentWindow)return;typeof e.data?.html==='string'?post('suggested',{renders:[{id,html:inert(e.data.html)}]}).then(()=>done(),x=>done(x.message)):done(e.data?.error||'no result');};
f.className='render';f.setAttribute('sandbox','allow-scripts allow-same-origin');addEventListener('message',on);document.body.append(f);
f.src='http://localhost:'+location.port+location.pathname.replace(/[^/]*$/,'')+src;});}
