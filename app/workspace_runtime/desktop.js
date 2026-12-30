// Trusted WebView shell. Neither the session cookie nor the login token is
// available to this document. The per-view proof never enters the iframe.
async function desktopWorkspace(frame) {
  const proof = location.hash.slice(1);
  history.replaceState(null, "", "/");
  const request = async (endpoint, body) => {
    const response = await fetch("/"+endpoint, {
      method:"POST", credentials:"omit", redirect:"error",
      headers:{"X-Lab":proof, "Content-Type":"application/json"}, body:JSON.stringify(body)
    });
    if (!response.ok) throw Error("宿主已拒绝请求");
    return response;
  };
  const job = await (await request("job", {})).json();
  const {protocol, instance, epoch, page, mode} = job;
  if (protocol !== 1 || !instance || !Number.isSafeInteger(epoch) ||
      !["preview","live"].includes(mode)) throw Error("工作台协议不匹配");
  const post = (endpoint, data) => request(endpoint, {...data, protocol, instance, epoch});
  async function execute(action, payload, requestId) {
    const result = await (await post("action", {id:action.id, request:requestId, payload})).json();
    if (result.error) throw Error(result.error);
    return result.result;
  }
  frame.bridgeToken = crypto.randomUUID();
  frame.workspaceSpec = page;
  function receive(event) {
    if (event.source !== frame.contentWindow) return routePreviewMessage(event);
    return routeWorkspaceMessage(event, frame, page, mode === "live" ? execute : null);
  }
  window.addEventListener("message", receive);
  window.addEventListener("pagehide", () => {
    frame.bridgeToken = null;
    window.removeEventListener("message", receive);
  }, {once:true});
  return {
    job,
    report: value => post("report", {value}),
    mount: decorate => mountWorkspaceFrame(frame, page, mode, {
      readBackground: async id => (await post("background", {id})).blob(),
      decorate
    })
  };
}
