// Open the local WoW: Forever install and wait for the game data, without going to the Characters tab.
// For exporting other things than his character (a building for a backdrop, say). Send with wx.ps1 after the app starts.
const v = core.view, wait = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (fn, ms = 60000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { try { if (fn()) return true; } catch (e) {} await wait(250); } return false; };
if (!v.casc) {
  const link = [...document.querySelectorAll("#module-container span.link")].find((e) => /World of Warcraft \(Forever\)/.test(e.textContent));
  if (link) link.click();
  await wait(1500);
  if (v.sourceSelectShowBuildSelect) {
    const b = [...document.querySelectorAll("#module-container input[type=button], #module-container .build-select *")].find((e) => /Forever|1\.60/.test(e.value || e.textContent || ""));
    if (b) b.click();
  }
}
const loaded = await until(() => v.casc && !v.isLoading && document.querySelector("#nav"), 240000);
return { loaded, build: v.casc && v.casc.build && v.casc.build.Product };
