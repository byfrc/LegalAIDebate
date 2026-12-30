"""CI fixtures only. Build two synthetic packages without reading private archives."""
from app.agent_package import pack
from app.agent_spec import AgentSpec
from app.teaching_builder import component_page, starter

HTML = """
<main id="app">
  <h2>证据练习</h2>
  <p id="current-step-num"></p>
  <p id="material-card"></p>
  <button id="btn-direct">直接证据</button><button id="btn-indirect">间接证据</button>
  <button id="btn-next">下一题</button>
  <p id="score-display"></p>
  <button id="btn-retry">重练</button>
</main>"""
SCRIPT = """
const byId = id => document.getElementById(id);
let step = 0, points = 0, chosen = false;
const questions = ['目击取走物品的证人证言', '门上的指纹', '拍到取走物品的完整视频'];
function render() {
  byId('current-step-num').textContent = String(step+1);
  byId('material-card').textContent = questions[step] || '';
  byId('score-display').textContent = step===3 ? points+' / 3' : '';
}
function choose(direct) {
  if (step >= 3 || chosen) return;
  if ((step !== 1) === direct) points++;
  chosen = true;
}
byId('btn-direct').onclick = () => choose(true);
byId('btn-indirect').onclick = () => choose(false);
byId('btn-next').onclick = () => { if(chosen){step++;chosen=false;render();} };
byId('btn-retry').onclick = () => {step=0;points=0;chosen=false;render();};
render();
"""


def archives():
    plan = starter().model_copy(update={'mode': 'explain', 'title': '测试概念讲解'})
    quiz = dict(files=[dict(path='index.html', content=HTML),
                       dict(path='styles.css', content='#app{padding:12px}'),
                       dict(path='script.js', content=SCRIPT)], capabilities=[])
    for key, workspace in [('civil', component_page(plan)), ('quiz', quiz)]:
        spec = AgentSpec(name='CI ' + key, instructions='仅用于本地测试', workspace=workspace,
                         schema_version=3)
        yield key, pack(spec, 'law', 1, {}, None)
