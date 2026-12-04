'use strict';
// Real workspace: the established same-origin backend owns data and confirmations.
const $ = selector => document.querySelector(selector);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const ui = {task:null, csrf:'', page:0, total:0, q:'', filter:'', topic:'', checkKind:'', composing:false,
  request:0, busy:false, detail:null, detailVersion:0, activeTab:'work', preview:null};
const labels = {ready:'可直接处理',pending_check:'待复核',checked:'已复核',incomplete:'待分析'};
const checkLabels={expression:'语义含混',information:'信息缺乏',fact:'事实存疑'};
const active = () => ['queued','running'].includes(ui.task?.status);
const taskPath = () => '/api/tasks/' + encodeURIComponent(ui.task.task_id);
const dialog = $('#review-dialog');

async function api(path, options={}) {
  const response = await fetch(path, {credentials:'same-origin',cache:'no-store',...options,
    headers:{'Content-Type':'application/json','X-CSRF-Token':ui.csrf,...options.headers}});
  const result = await response.json();
  if(!response.ok) throw new Error(result.error?.message || '请求未完成，请稍后重试。');
  return result;
}
function error(message){$('#workspace-error').textContent=message;$('#workspace-error').hidden=!message;}
let toastTimer;
function toast(message){clearTimeout(toastTimer);$('#toast').textContent=message;$('#toast').classList.remove('hidden');toastTimer=setTimeout(()=>$('#toast').classList.add('hidden'),2800);}
function setTheme(theme){document.documentElement.dataset.theme=theme;const b=$('#theme-toggle');b.setAttribute('aria-label',theme==='dark'?'切换到白天模式':'切换到黑夜模式');b.innerHTML=theme==='dark'?'<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/></svg>':'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.5 14A8.5 8.5 0 0 1 10 3.5 8.5 8.5 0 1 0 20.5 14Z"/></svg>';try{localStorage.setItem('xiyan-preview-theme',theme)}catch{}}
try{setTheme(localStorage.getItem('xiyan-preview-theme')==='light'?'light':'dark')}catch{setTheme('dark')}
$('#theme-toggle').onclick=()=>setTheme(document.documentElement.dataset.theme==='dark'?'light':'dark');

function batchHeader(){
  if(!ui.task)return;
  const t=ui.task,s=t.statistics;
  $('#batch-name').textContent=t.name;
  $('#batch-progress').textContent=t.status==='draft'?`${s.total_reviews} 条已导入 · 等待开始分析`:
    `${s.completed_reviews}/${s.total_reviews} 条分析完成${s.failed_reviews?' · '+s.failed_reviews+' 条未完成':''}${active()?' · 分析中':''}`;
  const b=$('#start-analysis');b.hidden=!['draft','partial_failed','failed','interrupted'].includes(t.status);
  b.textContent=t.status==='draft'?'开始分析':'继续未完成分析';b.disabled=ui.busy;
  $('#export-csv').disabled=false;
  const topics=t.statistics.negative_analysis?.categories||[];
  $('#overview-cards').innerHTML=topics.length?topics.map(topic=>`<button class="overview-card ${ui.topic==='category:'+topic.category_id?'active':''}" data-topic="category:${esc(topic.category_id)}"><span>${esc(topic.title)}</span><div class="value"><strong>${topic.mentioned}</strong><small>条评论提及</small></div><div class="bar"><span style="width:${100*topic.mentioned/Math.max(1,s.completed_reviews)}%"></span></div><div class="row"><span>待复核 ${topic.pending_check}</span></div></button>`).join(''):'<p class="empty-overview">分析后显示本批问题概览</p>';
  $('#overview-cards').querySelectorAll('[data-topic]').forEach(b=>b.onclick=()=>{ui.topic=ui.topic===b.dataset.topic?'':b.dataset.topic;ui.page=0;batchHeader();loadRows().catch(e=>error(e.message));});
}

async function refreshHistory(selected){
  const result=await api('/api/tasks?analysis_schema=negative-v1');const tasks=result.tasks.filter(t=>t.analysis_schema==='negative-v1' && t.settings?.workflow);
  $('#batch-select').innerHTML=tasks.map(t=>`<option value="${esc(t.task_id)}">${esc(t.name)}</option>`).join('');
  $('#batch-select').hidden=tasks.length===0;
  if(selected)$('#batch-select').value=selected;
  return tasks;
}
async function chooseTask(id){ui.page=0;ui.filter='';ui.topic='';ui.checkKind='';ui.q='';$('#search-comments').value='';
  ui.task=await api('/api/tasks/'+encodeURIComponent(id));
  const url=new URL(location.href);url.searchParams.set('task',id);history.replaceState(null,'',url);
  $('#batch-select').value=id;batchHeader();await loadRows();if(ui.activeTab==='report')await loadReport();
}
async function refresh(){if(!ui.task)return;ui.task=await api(taskPath());batchHeader();await loadRows();if(ui.activeTab==='report')await loadReport();}
async function loadRows(){
  if(!ui.task)return;
  const ticket=++ui.request;
  const params=new URLSearchParams({offset:String(ui.page*10),limit:'10',view:'summary',q:ui.q});
  if(ui.filter)params.set('processing_state',ui.filter);if(ui.filter==='pending_check'&&ui.checkKind)params.set('check_kind',ui.checkKind);if(ui.topic)params.set('topic',ui.topic);
  const result=await api(taskPath()+'/reviews?'+params);
  if(ticket!==ui.request)return;
  ui.total=result.total;
  if(ui.page>0&&ui.page*10>=ui.total){ui.page=0;return loadRows();}
  $('#list-count').textContent=String(result.total);
  const counts=result.state_counts;
  const items=[['','全部评价',Object.values(counts).reduce((a,b)=>a+b,0)],['ready','可直接处理',counts.ready],['pending_check','待复核',counts.pending_check],['checked','已复核',counts.checked]];
  if(counts.incomplete)items.push(['incomplete','待分析',counts.incomplete]);
  $('#filters').innerHTML='<span class="filter-label">评论类型</span>'+items.map(([key,label,count])=>`<button class="${ui.filter===key?'active':''} ${key==='ready'?'ready-filter':''}" data-filter="${key}">${label} ${count}</button>`).join('');
  if(ui.filter==='pending_check')$('#filters').innerHTML+=`<div class="reason-filters"><span class="filter-label">复核关注</span>${[['','全部原因'],...Object.entries(checkLabels)].map(([k,v])=>`<button class="${ui.checkKind===k?'active':''}" data-kind="${k}">${v}</button>`).join('')}</div>`;
  if(ui.filter==='ready'){
    $('#filters').insertAdjacentHTML('beforeend','<button class="btn primary" id="generate-ready-replies" title="重新生成本批可直接处理评论的回复">一键回复</button>');
    const button=$('#generate-ready-replies');
    button.disabled=ui.replying||active()||!counts.ready;
    if(ui.replying)button.textContent='正在生成…';
    button.onclick=generateReadyReplies;
  }
  $('#filters').querySelectorAll('[data-filter]').forEach(b=>b.onclick=()=>{ui.filter=b.dataset.filter;ui.checkKind='';ui.page=0;loadRows().catch(e=>error(e.message));});
  $('#filters').querySelectorAll('[data-kind]').forEach(b=>b.onclick=()=>{ui.checkKind=b.dataset.kind;ui.page=0;loadRows().catch(e=>error(e.message));});
  $('#review-rows').innerHTML=result.records.map((r,i)=>`<tr><td>${ui.page*10+i+1}</td><td><p class="issue-summary">${esc(listSummary(r))}</p><p class="handling-hint">${esc(listHandling(r))}</p></td><td><div class="table-tags">${r.problem_tags.map(t=>`<span class="tag">${esc(t)}</span>`).join('')||'—'}</div></td><td><span class="status ${['ready','checked'].includes(r.processing_state)?'ready':r.processing_state==='incomplete'?'pending-status':''}">${r.reply_available?'已回复':esc(labels[r.processing_state]||r.processing_label)}</span>${r.processing_state==='pending_check'?'<div class="check-kind-tags">'+(r.check_kinds||[]).map(k=>'<span class="reason-'+k+'">'+esc(checkLabels[k])+'</span>').join('')+'</div>':''}</td><td><button class="btn" data-review="${esc(r.review_id)}" aria-label="查看评论${ui.page*10+i+1}详情">查看</button></td></tr>`).join('');
  $('#review-rows').querySelectorAll('[data-review]').forEach(b=>b.onclick=()=>openDetail(b.dataset.review).catch(e=>error(e.message)));
  const empty=$('#empty-results');empty.hidden=result.records.length>0;
  empty.innerHTML=ui.filter||ui.topic?'<p>未找到匹配评论</p><button class="btn" id="reset-filters">清除筛选，搜索本批全部评论</button>':'未找到匹配评论';
  if($('#reset-filters'))$('#reset-filters').onclick=()=>{ui.filter='';ui.topic='';ui.page=0;batchHeader();loadRows().catch(e=>error(e.message));};
  $('#list-range').textContent=`本批 ${result.batch_total} 条 · 当前匹配 ${result.total} 条${ui.topic?' · '+(ui.task.statistics.negative_analysis?.categories?.find(c=>'category:'+c.category_id===ui.topic)?.title||ui.topic):''}`;
  $('#page-label').textContent=`${ui.page+1} / ${Math.max(1,Math.ceil(result.total/10))}`;
  $('#previous-page').disabled=ui.page===0;$('#next-page').disabled=(ui.page+1)*10>=result.total;
}

function runSearch(){ui.q=$('#search-comments').value.trim();ui.page=0;loadRows().catch(e=>error(e.message));}
$('#search-form').onsubmit=e=>{e.preventDefault();ui.composing=false;runSearch();};
$('#search-comments').oncompositionstart=()=>{ui.composing=true;};
$('#search-comments').oncompositionend=()=>{ui.composing=false;runSearch();};
$('#search-comments').oninput=e=>{if(!e.isComposing&&!ui.composing)runSearch();};
$('#search-comments').onsearch=runSearch;
$('#search-comments').onkeyup=e=>{if(e.key==='Enter'&&!e.isComposing){ui.composing=false;runSearch();}};
$('#previous-page').onclick=()=>{ui.page--;loadRows().catch(e=>error(e.message));};
$('#next-page').onclick=()=>{ui.page++;loadRows().catch(e=>error(e.message));};
$('#batch-select').onchange=e=>chooseTask(e.target.value).catch(e=>error(e.message));
$('.close').onclick=()=>dialog.close();

function conciseText(value){
  return String(value||'').trim().replace(/^用户(?:表示|认为|反馈|自述|报告|称)/,'').replace(/[。；;]$/,'');
}
function listSummary(r){
  const tags=[...new Set(r.problem_tags||[])];
  if(!tags.length)return r.summary||'等待分析';
  return tags.slice(0,3).join('，')+(tags.length>3?`等${tags.length}项问题`:'');
}
function listHandling(r){
  if(r.processing_state==='incomplete')return r.execution==='failed'?'分析未完成，可继续处理':'等待分析';
  if(r.processing_state==='checked')return '复核已完成，确认最终回复';
  if(r.processing_state==='ready')return '反馈明确，可直接回应具体问题';
  const text=(r.problem_tags||[]).join(' ');
  const actions=[];
  if(/腹泻|不适|胃炎|拉肚子|膝盖/.test(text))actions.push('补充饮用与不适信息');
  if(/赠品|杯子|配件|漏发|未寄齐/.test(text))actions.push('核对承诺与发货记录');
  if(/保质|临期|日期|有效期/.test(text))actions.push('核对日期与购买告知');
  if(/真伪|真假|凝结|质量|品质/.test(text))actions.push('核对鉴定依据与产品差异');
  if(/冲调|冲泡|颗粒|结块|气泡|泡沫/.test(text))actions.push('确认冲调方式与异常表现');
  if(/价格|优惠|贵|性价比/.test(text))actions.push('核对规格与优惠条件');
  if(/物流|快递|配送|破损|签收|未收到商品/.test(text))actions.push('核对物流与收货情况');
  return actions.slice(0,2).join('，')||'补充具体情况，核对相关事实';
}

function issueExplanation(issue){
  if(String(issue.evidence||'').includes('旧包装'))return '初步理解为包装显旧，具体版本及原因未确认。';
  if(/腹泻|拉肚子|饮用.{0,5}不适/.test(String(issue.topic||''))&&issue.attitude!=='unclear')return '用户自述饮用后不适，具体原因尚不能确认。';
  const clean=value=>String(value||'').trim();
  const parts=[issue.progress,issue.uncertainty].map(clean).filter(Boolean);
  const unique=parts.filter((part,index)=>parts.findIndex(other=>other===part)===index);
  if(unique.length)return unique.join('；');
  if(clean(issue.user_claim))return `“${clean(issue.user_claim)}”是用户提出的判断，是否成立以核查结果为准。`;
  if(issue.attitude==='positive')return '保留这项正面体验，不将其扩大为对整条评价的认可。';
  return '';
}
function issueTitle(issue){
  return conciseText(issue.topic||issue.summary);
}

function reviewNoteTemplate(check,analysis,result){
  const issue=analysis.issues.find(i=>i.issue_id===check.issue_id);
  const topic=issue?.topic||'该项反馈';
  if(result==='unresolved')return `“${topic}”的表达仍存在不同合理理解，当前材料不足以作出确定解读；回复应先澄清具体含义，不将推测写成事实。`;
  const judgment=String(check.model_judgment||check.missing||'').replace(/[。；;]$/,'');
  if(check.kind==='fact')return `已准确识别“${topic}”的反馈。${judgment}。已区分用户陈述与尚未证实的事实，回复应承接诉求，相关业务情况由客服后续核对。`;
  if(check.kind==='information')return `已准确识别“${topic}”及相关信息缺口。${judgment}；回复应先承接反馈，必要信息由客服后续沟通补充。`;
  return `“${topic}”的解读符合原文语境，已识别表达中的歧义并保留判断边界；回复应围绕具体含义澄清，不作过度推断。`;
}

function responseActions(a){
  return a.actions.map(action=>{
    const checks=[...a.checks,...(a.followup_checks||[])].filter(c=>c.issue_id===action.issue_id);
    if(!checks.length)return action;
    const issue=a.issues.find(i=>i.issue_id===action.issue_id);
    return {title:'回应'+conciseText(issue.topic),detail:checks.some(c=>c.kind==='expression')?
      '先确认评论表达的含义；仍有歧义时，用具体问题向用户澄清，不擅自解释。':
      '承接这项反馈，区分用户陈述与尚未确认的事实；在回复中提出必要的后续沟通，不将调查结论或售后结果写成已完成。'};
  });
}

async function generateReadyReplies(){
  if(ui.replying||!ui.task||active())return;
  const path=taskPath();
  let version=ui.task.version,total=0;
  ui.replying=true;
  const button=$('#generate-ready-replies');
  button.disabled=true;
  button.textContent='正在生成…';
  try{
    while(taskPath()===path){
      const result=await api(path+'/replies/generate-ready?offset='+total,{
        method:'POST',body:JSON.stringify({version})
      });
      total+=result.generated_count;
      version=result.version;
      if(taskPath()!==path)break;
      ui.task=result;
      await loadRows();
      if(result.generated_count<5)break;
    }
    toast(total?'已生成并保存 '+total+' 条回复':'本批可直接处理的评论已回复');
  }catch(e){error((total?'已保存 '+total+' 条。':'')+e.message);}
  finally{
    ui.replying=false;
    if(taskPath()===path)await loadRows().catch(()=>{});
  }
}

async function openDetail(id){
  const response=await api(taskPath()+'/reviews/'+encodeURIComponent(id));
  ui.detail=response.record;ui.detailVersion=response.version;
  const r=ui.detail,a=r.display_analysis||r.analysis,plan=r.reply;
  $('#detail').innerHTML=`<div class="detail-top"><h2>评价详情</h2><span class="badge ${['ready','checked'].includes(r.processing_state)?'ready':''}">${plan.available?'已回复':esc(labels[r.processing_state])}</span></div><section class="section"><h2>原始评价</h2><p class="original">${esc(r.main_text)}</p>${r.followup_text?'<h3>追评</h3><p class="original">'+esc(r.followup_text)+'</p>':''}<p class="source-meta">${esc(r.specification)}<br>${esc(r.review_id)}</p></section><section class="section"><h2>评价理解与依据</h2>${a?`<div class="tags">${r.problem_tags.map(t=>`<span class="tag">${esc(t)}</span>`).join('')}</div>${a.issues.map(i=>`<div class="issue"><h3>${esc(issueTitle(i))}</h3>${issueExplanation(i)?'<p>'+esc(issueExplanation(i))+'</p>':''}<p class="quote">${esc(i.evidence)}</p></div>`).join('')}`:'<p>尚未分析</p>'}</section><section class="section"><h2>核查与处理</h2>${!a?'<p>开始分析后提供处理要点与回复推荐。</p>':`${r.check_kinds?.length?'<div class="check-reasons"><h3>复核关注</h3>'+r.check_kinds.map(k=>'<span class="tag reason-'+k+'">'+esc(checkLabels[k])+'</span>').join('')+'</div>':''}<h3>处理要点</h3><ol class="steps">${responseActions(a).map(x=>`<li><strong>${esc(x.title)}</strong>：${esc(x.detail)}</li>`).join('')}</ol>${r.check_items.length||a.followup_checks?.length?'<details class="subsection"><summary>客服后续沟通</summary><ul class="steps">'+[...new Set([...r.check_items.map(c=>c.followup_action),...(a.followup_checks||[]).map(c=>c.action)].filter(Boolean))].map(t=>'<li>'+esc(t)+'</li>').join('')+'</ul></details>':''}<details class="subsection" id="human"><summary>${r.check_items.length?'人工复核与最终回复':'最终回复'}</summary>${r.check_items.map((c,i)=>`<fieldset class="check-row" data-check="${esc(c.check_id)}"><legend>${i+1}. ${esc(c.model_judgment||c.missing)}</legend><span class="tag reason-${c.kind}">${esc(checkLabels[c.kind])}</span><div class="check-options" role="radiogroup" aria-label="${esc(c.missing)}核查结果">${[['confirmed','判断准确'],['contradicted','判断有误'],['unresolved','暂难判断']].map(([v,t])=>`<label><input type="radio" name="check-result-${i}" data-check-result value="${v}" ${(c.outcome?.result||'confirmed')===v?'checked':''}> ${t}</label>`).join('')}</div><label class="field-label" for="note-${i}">复核说明</label><textarea id="note-${i}" name="conclusion">${esc(c.outcome?.conclusion||'')}</textarea></fieldset>`).join('')}<label for="final-reply" class="field-label">最终回复</label><textarea id="final-reply">${esc(plan.text)}</textarea></details><p id="detail-error" class="inline-error" role="alert" hidden></p><div class="actions">${r.check_items.length?'<button class="btn" id="confirm-check">确认复核</button>':''}<button class="btn primary" id="confirm-reply">确认回复</button></div>`}</section>`;
  if(!dialog.open)dialog.showModal();
  if(!a)return;
  const showError=e=>{$('#detail-error').textContent=e.message;$('#detail-error').hidden=false;};
  let checksDirty=false;
  const finalButton=$('#confirm-reply');
  finalButton.disabled=active()||r.processing_state==='pending_check'||plan.stale||plan.confirmed;
  $('#final-reply').oninput=()=>{finalButton.disabled=active()||checksDirty||r.processing_state==='pending_check'||!$('#final-reply').value.trim();};
  async function save(changes){
    const updated=await api(taskPath()+'/reviews/'+encodeURIComponent(id)+'/processing',{method:'PATCH',body:JSON.stringify({version:ui.detailVersion,change_reason:'工作台人工确认',...changes})});
    ui.task=updated;batchHeader();await loadRows();await openDetail(id);
  }
  if($('#confirm-check')){
    $('#confirm-check').disabled=active()||r.processing_state==='checked';
    $('#human').querySelectorAll('[data-check] input,[data-check] textarea').forEach(field=>{field.addEventListener('input',()=>{checksDirty=true;$('#confirm-check').disabled=active();finalButton.disabled=true;});});

    $('#human').querySelectorAll('[data-check]').forEach(row=>{
      const check=r.check_items.find(c=>c.check_id===row.dataset.check);
      const field=row.querySelector('[name=conclusion]');
      const selected=()=>row.querySelector('input[data-check-result]:checked')?.value;
      let generated='';
      const generateNote=()=>{
        if(!field.value.trim()||field.value===generated){
          generated=reviewNoteTemplate(check,a,selected());
          field.value=generated;
        }
      };
      row.querySelectorAll('input[data-check-result]').forEach(input=>input.addEventListener('change',generateNote));
      generateNote();
      field.addEventListener('input',()=>{
        if(field.value!==generated&&selected()!=='unresolved'){
          row.querySelector('input[value="contradicted"]').checked=true;
        }
      });
    });
    $('#confirm-check').onclick=async()=>{try{
      const check_updates=Array.from($('#human').querySelectorAll('[data-check]')).map(row=>({check_id:row.dataset.check,review_scope:'model_interpretation',result:row.querySelector('input[data-check-result]:checked')?.value||'open',conclusion:row.querySelector('[name=conclusion]').value}));
      if(check_updates.some(c=>c.result==='open'||!c.conclusion.trim())){$('#human').open=true;throw new Error('请逐项选择复核结果并填写说明。');}
      if(check_updates.some(c=>c.result==='contradicted'&&c.conclusion===reviewNoteTemplate(r.check_items.find(x=>x.check_id===c.check_id),a,'confirmed'))){throw new Error('请修改判断有误项的复核说明后再确认。');}
      await save({check_updates,reply_text:$('#final-reply').value,reply_confirmed:false});toast(ui.detail.processing_state==='checked'?'复核已完成':'已保存，请完成其余复核项');
    }catch(e){showError(e);}};
  }
  finalButton.onclick=async()=>{try{await save({reply_text:$('#final-reply').value,reply_confirmed:true});toast('回复已确认');}catch(e){showError(e);}};
}

async function loadReport(){
  if(!ui.task){$('#report').innerHTML='<p class="section">请先导入评论。</p>';return;}
  const r=await api(taskPath()+'/retrospective');
  const categories=r.categories||[];
  $('#report').innerHTML=`<section class="section report-introduction"><h2 class="report-heading">本批核心问题</h2><p>${r.analyzed_reviews?`已分析 ${r.analyzed_reviews} 条评论，归纳为 ${categories.length} 类问题。`:'尚未完成分析，暂无复盘结论。'}</p></section>${categories.map((c,categoryIndex)=>`<section class="section report-category"><div class="row"><h2>${esc(c.title)}</h2><span class="category-count">${c.mentioned} 条评论</span></div>${categoryIndex===0?`<span class="priority-note">${c.priority==='check_first'?'优先核对验证材料':'本批重点'}</span>`:''}<p class="category-summary">${esc(c.summary)}${c.comparison?` <strong>${esc(c.comparison.summary)}</strong>`:''}</p><div class="core-problems">${c.core_problems.map((p,index)=>`<span class="tag">${categoryIndex===0&&index===0?`<strong>${esc(p.problem)} ${p.mentioned}</strong>`:`${esc(p.problem)} ${p.mentioned}`}</span>`).join('')}</div><h3>行动建议</h3><div class="report-actions">${c.action_suggestions.map((a,index)=>`<details class="action-detail"><summary><span>${index+1}. ${esc(a.title)}</span><span class="action-toggle" aria-hidden="true"></span></summary><p>${esc(a.detail)}</p></details>`).join('')}</div>${c.manual_actions?.length?`<h3>已记录行动</h3>${c.manual_actions.map(a=>`<p>${esc(a.owner_name)}：${esc(a.action)}${a.stale?'（依据有更新，需重新核对）':''}</p>`).join('')}`:''}<details class="category-evidence"><summary>查看具体反馈与依据</summary>${(c.reviews||[]).map(e=>`<div class="evidence-row"><span class="evidence-number">${e.sequence}</span><span class="evidence-summary">${esc(listSummary(e))}</span><button class="btn" data-evidence="${esc(e.review_id)}" aria-label="查看评论${e.sequence}详情">查看评价</button></div>`).join('')}</details></section>`).join('')}${r.analyzed_reviews?'<p class="report-note">仅反映本批样本；分类数不超过五类，同一评论可涉及多个问题。品质与安全疑虑不等于已确认缺陷。</p>':''}`;
  $('#report').querySelectorAll('[data-evidence]').forEach(b=>b.onclick=()=>openDetail(b.dataset.evidence).catch(e=>error(e.message)));
}
document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{ui.activeTab=b.dataset.tab;document.querySelectorAll('[data-tab]').forEach(x=>x.classList.toggle('active',x===b));$('#work').classList.toggle('hidden',ui.activeTab!=='work');$('#report').classList.toggle('hidden',ui.activeTab!=='report');if(ui.activeTab==='report')loadReport().catch(e=>error(e.message));});

$('#start-analysis').onclick=async()=>{if(ui.busy||!ui.task)return;ui.busy=true;batchHeader();try{ui.task=await api(taskPath()+(ui.task.status==='draft'?'/start':'/resume'),{method:'POST',body:JSON.stringify({version:ui.task.version})});await refresh();}catch(e){error(e.message);}finally{ui.busy=false;batchHeader();}};
$('#export-csv').onclick=()=>{if(!ui.task)return;const params=new URLSearchParams({format:'csv',version:String(ui.task.version)});location.href=taskPath()+'/export?'+params;};
$('#import-open').onclick=()=>$('#import-dialog').showModal();
$('#import-close').onclick=()=>$('#import-dialog').close();
$('#import-file').onchange=async e=>{ui.preview=null;$('#import-confirm').disabled=true;$('#import-error').hidden=true;try{const file=e.target.files[0];if(!file)return;ui.preview=await api('/api/imports/preview',{method:'POST',body:JSON.stringify({csv_text:await file.text()})});$('#import-preview').textContent=`已识别 ${ui.preview.count} 条评论；确认导入后进入待分析。`;$('#import-confirm').disabled=false;}catch(e){$('#import-error').textContent=e.message;$('#import-error').hidden=false;}};
$('#import-confirm').onclick=async()=>{if(!ui.preview)return;const button=$('#import-confirm');button.disabled=true;try{
  const name=$('#import-product').value.trim();if(!name)throw new Error('请填写商品名称。');
  const task=await api('/api/negative/tasks',{method:'POST',body:JSON.stringify({import_id:ui.preview.import_id,request_id:ui.preview.import_id,name,product_scope:[name,$('#import-context').value.trim()].filter(Boolean).join('。'),dataset_kind:'user_supplied',platform:$('#import-platform').value.trim(),product_name:name,start_analysis:false})});
  await refreshHistory(task.task_id);await chooseTask(task.task_id);$('#import-dialog').close();toast('评论已导入，等待开始分析');
}catch(e){$('#import-error').textContent=e.message;$('#import-error').hidden=false;}finally{button.disabled=false;}};

(async()=>{try{ui.csrf=(await api('/api/session')).csrf_token;const tasks=await refreshHistory();const requested=new URL(location.href).searchParams.get('task');if(tasks.length)await chooseTask(tasks.find(t=>t.task_id===requested)?.task_id||tasks[0].task_id);else{$('#batch-progress').textContent='尚未导入评论';$('#empty-results').hidden=false;$('#page-label').textContent='1 / 1';$('#previous-page').disabled=true;$('#next-page').disabled=true;}}catch(e){error(e.message);}})();
setInterval(()=>{if(active())refresh().catch(e=>error(e.message));},2500);
