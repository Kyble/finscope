'use strict';
const $=id=>document.getElementById(id),all=s=>Array.from(document.querySelectorAll(s));
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const icons={
 layers:'M2 7l10-5 10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5',
 arrow:'M5 12h14m-6-6 6 6-6 6',glint:'M12 3c0 6-3 9-9 9 6 0 9 3 9 9 0-6 3-9 9-9-6 0-9-3-9-9Zm7-2v5m-2.5-2.5h5',
 copy:'M8 8h12v13H8zM4 16V4h11',file:'M5 2h10l5 5v15H5z M14 2v6h6 M9 12h7M9 16h7',
 book:'M12 6C8 3 5 3 2 4v15c4-1 7 0 10 2 3-2 6-3 10-2V4c-3-1-6-1-10 2v15',
 zoom:'M10 4a6 6 0 1 1 0 12 6 6 0 1 1 0-12 M15 15l6 6M7 10h6m-3-3v6',
 ask:'M4 4h16v13H9l-5 4z M8 9h8m-8 4h5',bars:'M4 20v-8m6 8V4m6 16V8m5 12H2'};
const icon=(k,s=18)=>'<svg width="'+s+'" height="'+s+'" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" fill="none" aria-hidden="true"><path d="'+icons[k]+'"/></svg>';
all('[data-icon]').forEach(x=>x.innerHTML=icon(x.dataset.icon));
const form=$('search'),qbox=$('question');
let meta,companies={},current,review,ascending=false,openPage,active=0;
const samples=['四家整车与电池企业的研发投入占营收比例从高到低怎么排？','12 家公司中营收增速最高的三家是谁？','宁德时代的境外营业收入和境外营收占比是多少？','阳光电源如何应对汇率波动风险？'];
const fmt=(v,u)=>v==null?'—':v.toLocaleString('zh-CN',{minimumFractionDigits:u==='人'?0:2,maximumFractionDigits:u==='人'?0:u==='元/股'?4:2})+u;
const groupLabel=r=>r.group+' · '+r.code;
const img=(code,n,mark='',kind='page')=>'/'+kind+'/'+code+'/'+n+'.png?mark='+encodeURIComponent(mark);
function signal(){
 let s='<defs><linearGradient id="grad"><stop stop-color="#3574f7"/><stop offset=".55" stop-color="#38b9cc"/><stop offset="1" stop-color="#77f2bf"/></linearGradient></defs>';
 for(let j=0;j<23;j++){
  let pts=[];
  for(let i=0;i<=720;i+=6){
    let x=i/720,y=101+20*Math.sin(x*10-j*.10)+40*Math.sin(x*5+.05*j)+Math.cos(x*13+j*.09)*18+(j-11)*2.15;
    pts.push((i?'L':'M')+i+' '+y.toFixed(1));
    if((i+j*6)%60===0)s+='<circle cx="'+i+'" cy="'+y.toFixed(1)+'" r="1.05" fill="#6befcc" opacity=".65"/>';
  }
  s+='<path d="'+pts.join('')+'" fill="none" stroke="url(#grad)" stroke-width=".85" opacity="'+(.2+.27*j/23)+'"/>';
 }
 $('signal').innerHTML=s;
}
function route(){
 const next=['ask','compare','library','review'].includes(location.hash.slice(1))?location.hash.slice(1):'ask';
 all('.view').forEach(x=>x.hidden=x.id!==next);
 all('nav a').forEach(a=>a.classList.toggle('chosen',a.hash==='#'+next));
 if(next==='review')renderReview();
 if(next==='compare')renderCompare();
 if(next==='library')renderLibrary();
 window.scrollTo(0,0);
}
function showPage(code,n,mark=''){
 let c=companies[code];if(!c||n<1||n>c.pages)return;
 openPage={code,n};$('vname').textContent=c.name+'  ·  2025 年年度报告';$('pg').textContent=n+' / '+c.pages;
 $('prev').disabled=n===1;$('next').disabled=n===c.pages;
 $('vlink').href=c.url+'#page='+n;
 $('scan').src=img(code,n,mark);$('paper').scrollTop=0;
 if(!$('viewer').open)$('viewer').showModal();
}
$('close').onclick=()=>$('viewer').close();
$('viewer').addEventListener('click',e=>{if(e.target===$('viewer'))$('viewer').close()});
$('next').onclick=()=>showPage(openPage.code,openPage.n+1);
$('prev').onclick=()=>showPage(openPage.code,openPage.n-1);
document.addEventListener('keydown',e=>{if(!$('viewer').open)return;if(e.key==='ArrowRight')$('next').click();if(e.key==='ArrowLeft')$('prev').click()});
function evidence(n){
 let refs=current.refs,ref=refs[n];if(!ref)return;
 active=n;let c=companies[ref.code],f=c.cells[ref.key];
 let mark=f?(ref.key==='margin'?c.cells.profit.raw:current.year==='2024'&&f.prior?f.prior:f.raw):ref.text.match(/[一-鿿]{6,10}/)?.[0]||'';
 let raw=f?'<div class="krow"><span>'+esc(f.label)+'</span><small>'+esc(f.source)+'</small></div><div class="raw">'+esc(f.raw)+(f.raw.endsWith('%')?'':(' '+esc(f.scale)))+'</div><small>'+(ref.key==='margin'?'按归母净利润与营业收入计算，标注分子。':(f.prior?'2024 年　'+esc(f.prior)+(f.prior.endsWith('%')?'':' '+esc(f.scale)):'上年同口径数据未提取'))+'</small>':'<p>'+esc(ref.text)+'</p>';
 $('evidence').innerHTML='<div class="section"><div class="cap">'+icon('book')+'原文依据</div><div class="right"><span class="tiny">'+(n+1)+' / '+refs.length+'</span><button data-ref="'+((n+refs.length-1)%refs.length)+'" aria-label="上一条来源" '+(refs.length===1?'disabled':'')+'>←</button><button data-ref="'+((n+1)%refs.length)+'" aria-label="下一条来源" '+(refs.length===1?'disabled':'')+'>→</button></div></div>'+
 '<div class="chips">'+refs.map((x,i)=>'<button class="'+(n===i?'chosen':'')+'" data-ref="'+i+'">'+(i+1)+'　'+(x.code===ref.code&&x.key&&refs.filter(r=>r.code===x.code).length>1?esc(meta.metrics[x.key]):esc(x.name))+'</button>').join('')+'</div>'+
 '<div class="doc"><div class="cap">'+icon('file')+esc(c.name)+' 2025 年年度报告</div><div class="tiny">第 '+ref.page+' 页　/　'+esc(ref.section)+'</div><button class="preview" id="zoom" aria-label="查看完整 PDF 页"><img src="'+img(ref.code,ref.page,mark,'clip')+'" alt="财报页面局部"><span>'+icon('zoom',19)+'</span></button><div class="source">'+raw+'</div>'+
 '<div class="tile-link"><button id="expand">查看第 '+ref.page+' 页 '+icon('zoom',15)+'</button><a href="'+esc(c.url)+'#page='+ref.page+'" target="_blank" rel="noreferrer">巨潮资讯原文 ↗</a></div></div>';
 $('expand').onclick=$('zoom').onclick=()=>showPage(ref.code,ref.page,mark);
 all('.answer [data-ref]').forEach(t=>{t.classList.toggle('on',Number(t.dataset.ref)===n);t.classList.toggle('active',Number(t.dataset.ref)===n)});
}
function buildVisual(r){
 if(!r.rows?.length)return '';
 if(r.rows.length===1&&r.scope.length===1){
  return '<div class="kpis">'+r.rows[0].items.map(it=>'<button class="kpi" data-ref="'+(it.ref-1)+'"><span>'+it.label+'</span><strong>'+it.display+'</strong><span class="'+(it.growth<0?'neg':'pos')+'">'+(r.year==='2025'?'同比 '+it.change:'上年比较列')+'</span></button>').join('')+'</div>';
 }
 if(r.metrics.length>1){
  return '<div class="hbars scroller"><table><thead><tr><th>公司</th>'+r.metrics.map(k=>'<th>'+esc(meta.metrics[k])+'</th>').join('')+'</tr></thead><tbody>'+r.rows.map(o=>'<tr><td>'+o.name+'</td>'+o.items.map(it=>'<td><button data-ref="'+(it.ref-1)+'">'+(r.growth?it.change:it.display)+' <small>['+it.ref+']</small></button></td>').join('')+'</tr>').join('')+'</tbody></table></div>';
 }
 let max=Math.max(1e-8,...r.rows.map(o=>Math.abs(o.items[0].sort||0)));
 return '<div class="hbars"><div class="legend">'+icon('bars',15)+'<span>'+esc(meta.metrics[r.metrics[0]])+(r.growth?'同比变动':'')+'</span><span>'+r.year+' 年  ·  '+r.rows.length+' 家</span></div>'+
 r.rows.map((o,i)=>{let it=o.items[0];return '<button class="barrow" data-ref="'+(it.ref-1)+'"><span class="num">'+String(i+1).padStart(2,'0')+'</span><span class="corp">'+o.name+'</span><span class="bar"><i class="'+(it.sort<0?'negative':'')+'" style="width:'+Math.min(100,Math.abs(it.sort||0)/max*100)+'%"></i></span><b>'+(r.growth?it.change:it.display)+'</b><span class="idx">['+it.ref+']</span></button>'}).join('')+'</div>';
}
function renderResult(r){
 current=r;const kind=r.mode==='facts'?'财务指标核对':r.mode==='passage'?'年报原文摘录':'检索提示';
 let response=esc(r.answer).split('\n').map(p=>'<p>'+p.replace(/\[(\d+)\]/g,(_,i)=>'<button data-ref="'+(Number(i)-1)+'" class="refnum" aria-label="查看来源 '+i+'">'+i+'</button>')+'</p>').join('');
 let label=r.rows?'数值按年报原单位换算。上年有调整时使用调整后数据。':r.mode==='passage'?'引用为年报原文节选。打开对应页面可阅读上下文。':'';
 if(r.missing?.length)label+=' 未纳入同口径比较的公司有'+r.missing.join('、')+'。';
 if(r.rows&&r.rows.some(o=>o.items[0].sort<0))label+=' 条形长度按绝对值展示，负值用红色标示。';
 let trace=(r.trace||[]).map(v=>'<li><code>'+esc(v.id)+'</code>　'+v.name+' · 第 '+v.page+' 页　BM25 '+v.bm.toFixed(2)+'　向量 '+v.cos.toFixed(3)+'<br>'+esc(v.text.slice(0,72))+'…</li>').join('');
 let labelTrace=r.checked?'　·　核对 '+r.checked.length+' 条指标记录':'';
 $('workspace').innerHTML='<article class="panel answer"><div class="section"><div class="cap">'+icon('glint',21)+kind+'</div><div class="right"><span class="tiny">'+r.ms+' ms</span><button id="copy">'+icon('copy',14)+'复制</button></div></div>'+
 '<div class="body"><div class="qline">'+icon('ask',16)+esc(r.question)+'</div><h2>'+esc(r.title)+'</h2><div class="summary">'+response+'</div>'+buildVisual(r)+'<div class="note">'+esc(label)+'</div></div>'+
 (trace?'<details class="traces"><summary>混合检索记录　·　BGE + BM25'+labelTrace+'</summary><p class="note">融合排序的前 8 条候选。指标题额外按公司和科目取数，原文题再对句子排序。</p><ul>'+trace+'</ul></details>':'')+'</article><aside class="panel evidence" id="evidence"></aside>';
 if(!r.refs.length)$('evidence').innerHTML='<div class="section cap">检索范围</div><div class="body">本库收录 12 家企业的 2025 年度报告。<a class="tile-link" href="#library">选择一家企业 →</a></div>';
 else evidence(0);
 $('copy').onclick=async()=>{
   let txt=r.question+'\n'+r.answer+'\n'+r.refs.map((v,i)=>'['+(i+1)+'] '+v.name+' 2025 年报，第 '+v.page+' 页 '+companies[v.code].url+'#page='+v.page).join('\n');
   try{await navigator.clipboard.writeText(txt);$('copy').textContent='已复制'}catch{$('copy').textContent='请手动复制'}
 };
}
$('workspace').onclick=e=>{let b=e.target.closest('[data-ref]');if(b){evidence(Number(b.dataset.ref));if(innerWidth<831)$('evidence').scrollIntoView({behavior:'smooth'})}};
let pending=0;
async function ask(q,company=''){
 if(!q.trim()){qbox.focus();return}
 let id=++pending;$('message').textContent='';$('go').disabled=true;$('go').firstChild.textContent='检索中';$('workspace').classList.add('loading');
 try{
  const res=await fetch('/query',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({q,company})});
  const r=await res.json();if(id!==pending)return;
  if(!res.ok)throw Error(r.error);
  renderResult(r);
 }catch(e){$('message').textContent=e.message||'无法连接本机服务。'}finally{if(id===pending){$('go').disabled=false;$('go').firstChild.textContent='提问';$('workspace').classList.remove('loading')}}
}
form.onsubmit=e=>{e.preventDefault();ask(qbox.value,$('company').value)};
function querySample(q){qbox.value=q;$('company').value='';location.hash='ask';ask(q)}
all('[data-sample]').forEach(b=>b.onclick=()=>querySample(samples[+b.dataset.sample]));
function renderCompare(){
 let k=$('measure').value,group=$('industry').value;
 let data=meta.reports.filter(c=>!group||c.group===group).sort((a,b)=>!a.cells[k]?1:!b.cells[k]?-1:(a.cells[k].value-b.cells[k].value)*(ascending?1:-1));
 $('grid').innerHTML='<div class="scroller"><table><thead><tr><th>排名</th><th>公司</th><th>2025 年</th><th>2024 年</th><th>同比变动</th><th>年报页码</th></tr></thead><tbody>'+data.map((c,i)=>{
  let f=c.cells[k],y=f?f.change:'—';
  return '<tr><td class="num">'+(f?String(i+1).padStart(2,'0'):'—')+'</td><td><b>'+c.name+'</b><small>'+c.code+'</small></td>'+(f?'<td><button data-code="'+c.code+'">'+fmt(f.value,f.unit)+'</button></td><td>'+fmt(f.prev,f.unit)+'</td><td class="'+(y.startsWith('-')?'neg':y==='—'?'':'pos')+'">'+y+'</td><td><button data-code="'+c.code+'">P. '+f.page+' ↗</button></td>':'<td colspan="4">未提取同口径数据</td>')+'</tr>'
 }).join('')+'</tbody></table></div>';
 all('#grid button').forEach(b=>b.onclick=()=>{let f=companies[b.dataset.code].cells[k];showPage(b.dataset.code,f.page,k==='margin'?'':f.raw)})
}
$('industry').onchange=$('measure').onchange=renderCompare;
$('order').onclick=()=>{ascending=!ascending;$('order').textContent=ascending?'从低到高 ↑':'从高到低 ↓';renderCompare()};
function renderLibrary(){
 let keyword=$('filter').value.trim(),rows=meta.reports.filter(c=>(c.code+c.group+c.name).includes(keyword));
 $('books').innerHTML=rows.map(c=>'<article class="book panel"><img src="'+img(c.code,1,'','cover')+'" alt="'+c.name+'年报封面"><div><h3>'+c.name+'</h3><p>'+groupLabel(c)+'</p><p>'+c.pages+' 页　·　'+c.chunks.toLocaleString()+' 个块</p><div class="right"><button data-ask="'+c.code+'">提问 ↗</button><button data-page="'+c.code+'">阅读年报</button></div></div></article>').join('')||'没有匹配的企业。';
 all('[data-ask]').forEach(b=>b.onclick=()=>{let code=b.dataset.ask;$('company').value=code;location.hash='ask';qbox.value=companies[code].name+' 2025 年营业收入和归母净利润是多少？';ask(qbox.value,code);qbox.focus()});
 all('[data-page]').forEach(b=>b.onclick=()=>showPage(b.dataset.page,1));
}
$('filter').oninput=renderLibrary;
async function renderReview(){
 review=await (await fetch('/reviews')).json();
 if(!review.length){$('audit').textContent='尚未生成评测记录。';return}
 let good=review.filter(r=>r.pass).length;
 $('audit').innerHTML='<div class="stats panel"><span><b>'+good+' / '+review.length+'</b> 本轮核验通过</span><span><b>'+review.filter(r=>r.category.startsWith('跨公司')).length+'</b> 跨公司题</span><span>开发评测集　·　同一组题复测，不能代表任意提问的准确率</span></div>'+
 review.map((r,i)=>'<details class="panel"><summary><span class="tag">'+(r.pass?'通过':'需复核')+'</span> '+(i+1)+'. '+esc(r.question)+'</summary><p>'+esc(r.answer)+'</p><p>'+esc(r.note)+'</p><code>引用块　'+esc(r.used.join(' · '))+'</code><p><button data-retry="'+i+'">重新检索 ↗</button></p></details>').join('');
 all('[data-retry]').forEach(b=>b.onclick=()=>querySample(review[+b.dataset.retry].question));
}
(async()=>{
 signal();try{
 meta=await(await fetch('/meta')).json();companies=Object.fromEntries(meta.reports.map(c=>[c.code,c]));
 $('running').textContent='本地索引就绪';
 $('counts').innerHTML='<span><b>'+meta.reports.length+'</b> 家上市公司</span><i></i><span><b>'+meta.reports.reduce((a,b)=>a+b.pages,0).toLocaleString()+'</b> 页年报</span><i></i><span><b>'+meta.blocks.toLocaleString()+'</b> 个索引块</span>';
 for(let c of meta.reports)$('company').add(new Option(c.name,c.code));
 for(let k of Object.keys(meta.groups))$('industry').add(new Option(k,k));
 for(let [k,t] of Object.entries(meta.metrics))$('measure').add(new Option(t,k));
 window.addEventListener('hashchange',route);route();
 qbox.value=samples[0]; await ask(samples[0])
 }catch(e){$('running').textContent='离线';$('message').textContent='索引尚未就绪，请先运行数据准备脚本。'}
})();
