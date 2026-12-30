// A distinct loopback host rejects all live action requests for this document.
(async () => {
  const frame = document.querySelector("iframe");
  const host = await desktopWorkspace(frame);
  if (host.job.mode !== "preview") throw Error("预览模式错误");
  async function check(page, checks) {
    try {
      const issue = await checkStudioPage({
        spec: {workspace:page}, scope:checks.scope, requirement_checks:checks.requirements
      }, checks.previous, new AbortController().signal, checks.custom);
      await host.report(issue || {});
    } catch {
      await host.report({message:"未能完成隔离检查，请重新预览。"});
    }
  }
  await host.mount();
  window.refreshPreviewStyle = async (page, checks) => {
    updateWorkspaceStyle(frame, page);
    await check(page, checks);
  };
  await check(host.job.page, host.job.checks);
})();
