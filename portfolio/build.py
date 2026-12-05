"""Build the static portfolio from the real negative-review workspace."""
import gzip
from pathlib import Path
from shutil import copyfile

root = Path(__file__).resolve().parents[1]
output = root / "portfolio-dist"
output.mkdir(exist_ok=True)

page = (root / "frontend" / "negative.html").read_text(encoding="utf-8")
page = page.replace('<script src="/negative.js" defer>',
                    '<script src="/replay.js" defer></script><script src="/negative.js" defer>')
page = page.replace('id="import-open">导入评论', 'id="import-open">导入批次')
page = page.replace(
    '</main>',
    '<footer class="batch-meta" style="margin: 24px 0 12px">'
    '这是析言的作品集演示，分析与回复均回放已有结果。'
    '如需分析自己的评论，可前往 '
    '<a href="https://github.com/David1975d/xiyan/blob/codex/portfolio-release/portfolio/README.md" '
    'style="color: inherit">GitHub 查看从零复现与配置步骤</a>。'
    '</footer></main>',
    1,
)
intro = page.index('<dialog id="import-dialog">')
end = page.index('</dialog>', intro) + len('</dialog>')
page = page[:intro] + """<dialog id="import-dialog"><div class="row"><h2>导入批次</h2>
<button class="close" id="import-close" aria-label="关闭导入">×</button></div>
<label for="import-batch">选择一个已保存批次（每批 50 条）</label>
<select id="import-batch" class="batch-select"></select>
<p id="import-error" role="alert" hidden></p>
<div class="actions"><button class="btn primary" id="import-confirm">确认导入</button></div></dialog>""" + page[end:]
(output / "index.html").write_text(page, encoding="utf-8")

script = (root / "frontend" / "negative.js").read_text(encoding="utf-8")

def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError(f"Workspace integration changed: {before[:70]}")
    return source.replace(before, after, 1)

start = script.index("  const response = await fetch(path")
end = script.index("\n}", start)
script = script[:start] + "  return replay.request(path, options);" + script[end:]
script = replace_once(script, "if(ui.filter==='ready'){", "if(ui.task.status==='completed'){")
script = replace_once(script, 'title="重新生成本批可直接处理评论的回复"', 'title="载入本批已保存的回复"')
script = replace_once(script, "button.disabled=ui.replying||active()||!counts.ready;", "button.disabled=ui.replying||active();")
script = replace_once(script, "total+=result.generated_count;", "total+=result.replayed_count;")
script = replace_once(script, "已生成并保存 ", "已载入 ")
script = replace_once(script, "本批可直接处理的评论已回复", "已恢复本批历史回复")
script = replace_once(script, "r.reply_available?'已回复':", "r.reply_available&&r.processing_state!=='checked'?'已回复':")
script = replace_once(script, "plan.available?'已回复':", "plan.available&&r.processing_state!=='checked'?'已回复':")
script = replace_once(script, "  if(ui.task.status==='completed'){", """  if(ui.filter==='pending_check' && counts.pending_check && !ui.task.review_revealed){
    const path=taskPath();
    $('#filters .reason-filters').insertAdjacentHTML('beforeend','<button class="btn primary" id="reveal-review" style="margin-inline-start:auto">查看复核结果</button>');
    $('#reveal-review').onclick=async e=>{
      e.currentTarget.disabled=true;
      try {
        const result=await api(path+'/reveal-review',{method:'POST'});
        if(taskPath()!==path)return;
        ui.task=result;
        ui.filter='checked';ui.checkKind='';ui.topic='';ui.q='';ui.page=0;
        $('#search-comments').value='';
        batchHeader();
        await loadRows();
        toast('已载入历史复核结果');
      } catch(err) {
        error(err.message);
        await loadRows();
      }
    };
  }
  if(ui.task.status==='completed' && ui.filter!=='pending_check'){""")
start = script.index("  const showError=e=>")
end = script.index("\n}\n\nasync function loadReport", start)
script = script[:start] + """  const human = $('#human');
  human.open = true;
  human.querySelectorAll('textarea').forEach(field => field.readOnly = true);
  human.querySelectorAll('input').forEach(field => field.disabled = true);
  $('#confirm-check')?.remove();
  $('#confirm-reply')?.remove();""" + script[end:]
start = script.index("$('#export-csv').onclick=")
end = script.index("(async()=>", start)
script = script[:start] + """$('#export-csv').onclick=()=>{if(ui.task)replay.exportCsv(ui.task.task_id);};
$('#import-open').onclick=()=>{
  const select=$('#import-batch');
  select.replaceChildren(...[...replay.catalog.values()].map(batch=>new Option(batch.name,batch.id)));
  $('#import-confirm').disabled=!select.options.length;
  $('#import-error').hidden=true;
  $('#import-dialog').showModal();
};
$('#import-close').onclick=()=>$('#import-dialog').close();
$('#import-confirm').onclick=async()=>{
  const button=$('#import-confirm');
  button.disabled=true;
  try {
    const task=await api('/api/negative/tasks',{method:'POST',body:JSON.stringify({import_id:$('#import-batch').value})});
    await refreshHistory(task.task_id);
    document.querySelector('[data-tab="work"]').click();
    await chooseTask(task.task_id);
    $('#import-dialog').close();
    toast('批次已导入，点击开始分析');
  } catch(e) {
    $('#import-error').textContent=e.message;
    $('#import-error').hidden=false;
  } finally {
    button.disabled=false;
  }
};
""" + script[end:]
(output / "negative.js").write_text(script, encoding="utf-8")
copyfile(root / "portfolio" / "replay.js", output / "replay.js")
(output / "batches.json").write_bytes(gzip.decompress((root / "portfolio" / "batches.json.gz").read_bytes()))
copyfile(root / "frontend" / "negative.css", output / "negative.css")

expected = {"index.html", "negative.js", "replay.js", "batches.json", "negative.css"}
# Remove only the two known assets from the earlier portfolio build.
for name in ("demo.js", "samples.json"):
    (output / name).unlink(missing_ok=True)
if {path.name for path in output.iterdir()} != expected:
    raise SystemExit("Unexpected files in portfolio-dist. Build from a clean checkout.")
