document.querySelector('#go').onclick = async function () {
  const out = document.querySelector('#out'), sdk = window.agentSDK;
  this.disabled = true;
  try {
    const title = document.querySelector('#term').value;
    const item = await sdk.save_record('op0', {data:{title}});
    const rows = await window.agentAction('op1');
    if (rows.records[0].data.title !== title) throw Error('读取失败');
    await sdk.delete_record('op2', {record_id:item.record.record_id});
    if ((await sdk.list_records('op1')).records.length) throw Error('删除失败');
    const reply = await sdk.generate_text('op3', {prompt:title, use_rag:false});
    const refs = await sdk.retrieve_knowledge('op4', {query:title});
    const file = await sdk.export_text('op5', {filename:'lab.txt', content:title});
    if (!reply.text || !Array.isArray(refs.evidence) || file.content !== title) throw Error('响应错误');
    sdk.markdown(out, '**六项通过** · ' + reply.text);
  } catch (error) {
    out.textContent = '操作未完成 · ' + error.message;
  } finally {
    this.disabled = false;
  }
};
