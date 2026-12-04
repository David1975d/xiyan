'use strict';

const $ = id => document.getElementById(id);
const escapeHtml = text => String(text).replace(/[&<>"']/g, char =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[char]);
const labels = {all:'全部', ready:'可直接处理', pending:'待复核', checked:'已复核', replied:'已确认回复'};
let samples = [];
let records = [];
let filter = 'all';

function renderList() {
  $('filters').innerHTML = Object.entries(labels).map(([value, label]) => {
    const count = records.filter(item => value === 'all' || item.state === value).length;
    return `<button data-filter="${value}" aria-pressed="${value === filter}" class="${value === filter ? 'active' : ''}">${label} ${count}</button>`;
  }).join('');
  const visible = records.filter(item => filter === 'all' || item.state === filter);
  $('rows').innerHTML = visible.map(item => `<tr>
    <td>${escapeHtml(item.text)}</td><td>${escapeHtml(item.topic)}</td>
    <td><span class="status ${item.state === 'pending' ? 'pending-status' : 'ready'}">${labels[item.state]}</span></td>
    <td><button class="btn" data-review="${item.id}">查看</button></td>
  </tr>`).join('') || '<tr><td colspan="4">暂无匹配评论</td></tr>';
}

function renderReport() {
  const categories = new Map();
  for (const item of records) {
    if (!categories.has(item.category)) categories.set(item.category, []);
    categories.get(item.category).push(item);
  }
  $('report').innerHTML = '<h2 class="report-heading">本批核心问题</h2>' +
    [...categories].sort((a,b) => b[1].length - a[1].length).map(([category, items]) =>
      `<section class="section report-category">
        <div class="row"><h3>${escapeHtml(category)}</h3><span class="category-count">${items.length} 条</span></div>
        <p>${items.filter(item => item.state === 'pending').length} 条待复核</p>
        <h3>行动建议</h3><ul class="steps">${items.map(item => `<li>${escapeHtml(item.action)}</li>`).join('')}</ul>
        <details><summary>查看评论依据</summary>${items.map(item => `<p><button class="btn" data-review="${item.id}">${escapeHtml(item.evidence)}</button></p>`).join('')}</details>
      </section>`).join('');
}

function openReview(item) {
  const pending = item.state === 'pending';
  $('detail').innerHTML = `<section class="section"><h2>原始评价</h2><p class="original">${escapeHtml(item.text)}</p></section>
    <section class="section"><h2>${escapeHtml(item.topic)}</h2><p class="quote">${escapeHtml(item.evidence)}</p><p>${escapeHtml(item.action)}</p></section>
    <section class="section"><h2>复核与回复</h2>
      ${item.check ? `<p>${escapeHtml(item.check)}</p>` : ''}
      ${pending ? '<label for="note">复核说明</label><textarea id="note" required>已核对评论原文，保留待客服核实的事项。</textarea><button id="confirm-check" class="btn">确认复核</button>' : ''}
      <label for="reply">最终回复</label><textarea id="reply" ${pending ? 'disabled' : ''}>${escapeHtml(item.reply)}</textarea>
      <button class="btn primary" id="confirm-reply" ${pending ? 'disabled' : ''}>确认回复</button>
      <p id="feedback" role="status">${escapeHtml(item.note || '')}</p>
    </section>`;
  if (!$('review-dialog').open) $('review-dialog').showModal();
  if (pending) $('confirm-check').onclick = () => {
    const note = $('note').value.trim();
    if (!note) { $('note').reportValidity(); return; }
    item.note = note;
    item.state = 'checked';
    renderList();
    renderReport();
    openReview(item);
  };
  $('confirm-reply').onclick = () => {
    const reply = $('reply').value.trim();
    if (!reply) { $('feedback').textContent = '请填写回复。'; return; }
    item.reply = reply;
    item.state = 'replied';
    renderList();
    renderReport();
    $('feedback').textContent = '已保存本次演示回复。';
  };
}

function reset() {
  records = samples.map(item => ({...item, state: item.check ? 'pending' : 'ready'}));
  filter = 'all';
  renderList();
  renderReport();
}

$('reset').onclick = reset;
$('review-dialog').querySelector('.close').onclick = () => $('review-dialog').close();
document.addEventListener('click', event => {
  const button = event.target.closest('button');
  if (!button) return;
  if (button.dataset.filter) { filter = button.dataset.filter; renderList(); }
  if (button.dataset.review) openReview(records.find(item => item.id === button.dataset.review));
});
for (const [tab, panel] of [['work-tab', 'work'], ['report-tab', 'report']]) {
  $(tab).onclick = () => {
    for (const [button, content] of [['work-tab', 'work'], ['report-tab', 'report']]) {
      $(button).classList.toggle('active', button === tab);
      $(button).setAttribute('aria-pressed', String(button === tab));
      $(content).hidden = content !== panel;
    }
  };
}
fetch('samples.json').then(response => {
  if (!response.ok) throw new Error('样本加载失败');
  return response.json();
}).then(data => { samples = data; reset(); }).catch(() => {
  $('error').textContent = '无法加载演示样本，请刷新后重试。';
  $('error').hidden = false;
});
