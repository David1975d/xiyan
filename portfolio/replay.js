'use strict';

const replay = (() => {
  const catalog = new Map();
  const imported = new Map();
  const states = ['ready', 'pending_check', 'checked', 'incomplete'];

  const emptyReply = {text: '', available: false, confirmed: false, stale: false};
  function currentRecord(batch, saved) {
    if (!batch.analyzed) return {...saved, execution: 'pending', processing_state: 'incomplete',
      processing_label: '待分析', display_analysis: null, check_items: [], check_kinds: [], problem_tags: [],
      summary: '', handling_hint: '', reply: emptyReply};
    if (!batch.reviewRevealed && saved.processing_state === 'checked') {
      const check_items = saved.check_items.map(check => ({...check, closed: false, outcome: null}));
      return {...saved, processing_state: 'pending_check', processing_label: '待复核',
        check_items, check_kinds: [...new Set(check_items.map(check => check.kind))], reply: emptyReply};
    }
    return {...saved, reply: batch.replied ? saved.reply : emptyReply};
  }

  function task(batch) {
    const pending = new Set(batch.source.records.filter(row =>
      currentRecord(batch, row).processing_state === 'pending_check').map(row => row.review_id));
    const categories = batch.analyzed ? batch.source.report.categories.map(category => ({
      ...category, pending_check: category.reviews.filter(row => pending.has(row.review_id)).length
    })) : [];
    return {task_id: batch.source.id, name: batch.source.name, analysis_schema: 'negative-v1',
      settings: {workflow: 'replay'}, review_revealed: batch.reviewRevealed, version: batch.version, status: batch.analyzed ? 'completed' : 'draft',
      statistics: {total_reviews: batch.source.records.length,
        completed_reviews: batch.analyzed ? batch.source.records.length : 0, failed_reviews: 0,
        negative_analysis: {categories: categories}}};
  }

  async function request(path, options = {}) {
    const url = new URL(path, location.origin);
    const parts = url.pathname.split('/');
    if (url.pathname === '/api/session') {
      const response = await fetch('batches.json');
      if (!response.ok) throw new Error('无法读取演示批次，请刷新重试。');
      for (const batch of await response.json()) {
        const name = batch.id === 'cpt' ? batch.name.replace('（新版评测）', '') : batch.name;
        catalog.set(batch.id, {...batch, name});
      }
      return {csrf_token: ''};
    }
    if (url.pathname === '/api/tasks') return {tasks: [...imported.values()].map(task)};
    if (url.pathname === '/api/negative/tasks') {
      const {import_id: id} = JSON.parse(options.body);
      const source = catalog.get(id);
      if (!source) throw new Error('请选择演示批次。');
      const batch = {source, version: 1, analyzed: false, reviewRevealed: false, replied: false};
      imported.set(id, batch);
      return task(batch);
    }
    const batch = imported.get(decodeURIComponent(parts[3]));
    if (!batch) throw new Error('请先导入批次。');
    const section = parts[4];
    if (!section) return task(batch);
    if (section === 'start') {
      batch.analyzed = true;
      batch.version++;
      return task(batch);
    }
    if (section === 'reveal-review') {
      if (options.method !== 'POST' || !batch.analyzed) throw new Error('请先开始分析。');
      if (!batch.reviewRevealed) {
        batch.reviewRevealed = true;
        batch.version++;
      }
      return task(batch);
    }
    if (section === 'retrospective') return batch.analyzed ? {...batch.source.report, categories: task(batch).statistics.negative_analysis.categories} : {analyzed_reviews: 0, categories: []};
    if (section === 'replies' && parts[5] === 'generate-ready') {
      const count = batch.replied ? 0 : batch.source.records.filter(row => row.reply.available && (batch.reviewRevealed || row.processing_state !== 'checked')).length;
      batch.replied = true;
      batch.version++;
      return {...task(batch), generated_count: 0, replayed_count: count};
    }
    if (section === 'reviews' && parts[5]) {
      const row = batch.source.records.find(item => item.review_id === decodeURIComponent(parts[5]));
      if (!row) throw new Error('该评论不存在。');
      return {record: currentRecord(batch, row), version: batch.version};
    }
    if (section === 'reviews') {
      const params = url.searchParams;
      const query = (params.get('q') || '').toLowerCase();
      const group = params.get('topic');
      const category = group && batch.source.report.categories.find(item => 'category:' + item.category_id === group);
      const ids = category ? new Set(category.reviews.map(row => row.review_id)) : null;
      const rows = batch.source.records.map(row => currentRecord(batch, row));
      const base = rows.filter(row => (!ids || ids.has(row.review_id)) &&
        [row.main_text, row.followup_text, row.summary, ...row.problem_tags].join(' ').toLowerCase().includes(query));
      const filter = params.get('processing_state');
      const kind = params.get('check_kind');
      const matching = base.filter(row => (!filter || row.processing_state === filter) && (!kind || row.check_kinds.includes(kind)));
      const offset = Number(params.get('offset') || 0);
      const limit = Number(params.get('limit') || 10);
      return {version: batch.version, total: matching.length, batch_total: rows.length,
        state_counts: Object.fromEntries(states.map(state => [state, base.filter(row => row.processing_state === state).length])),
        records: matching.slice(offset, offset + limit).map(row => ({...row, reply_available: row.reply.available}))};
    }
    throw new Error('该操作不可用于演示批次。');
  }

  function exportCsv(id) {
    const batch = imported.get(id);
    const cell = value => '"' + String(value ?? '').replace(/^[=+@\-\t\r\n]/, c => "'" + c).replaceAll('"', '""') + '"';
    const rows = [['评价编号','初评原文','追评','处理状态','细分问题','回复']];
    for (const saved of batch.source.records) {
      const row = currentRecord(batch, saved);
      rows.push([row.review_id,row.main_text,row.followup_text,row.processing_label,row.problem_tags.join('、'),row.reply.text]);
    }
    const blob = new Blob(['\ufeff' + rows.map(row => row.map(cell).join(',')).join('\r\n')], {type:'text/csv;charset=utf-8'});
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = id + '-demo.csv';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return {request, exportCsv, catalog};
})();
