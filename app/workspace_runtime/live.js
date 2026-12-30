// Trusted entry point for real conversation snapshots. No preview or fixture scripts.
desktopWorkspace(document.querySelector("iframe")).then(host => host.mount()).catch(() => {
  document.body.textContent = "工作台加载失败，请重新打开此会话。";
});
