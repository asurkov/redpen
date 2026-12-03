
// Each doc's name, and its counts on the page's own link, scroll to its section, just below the sticky
// header; a doc with no section (nothing changed on this link) is plain text.
for(const a of document.querySelectorAll('.docs .dl')){const s=[...document.querySelectorAll('section')].find(s=>s.dataset.file===a.dataset.file);
if(!s){a.replaceWith(a.textContent);continue;}
a.onclick=e=>{e.preventDefault();scrollTo({top:s.getBoundingClientRect().top+scrollY-document.querySelector('header').offsetHeight-8,behavior:'smooth'});};}
