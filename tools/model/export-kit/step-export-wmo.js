// Export one building (WMO) as glTF from the Models tab, with all its groups and doodad sets switched on.
// The file data id is read from <BBH_IO>/wmo-id.txt. Run step-open.js first. Screenshot: <BBH_IO>/wmo.png.
const v = core.view, wait = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (fn, ms = 60000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { try { if (fn()) return true; } catch (e) {} await wait(250); } return false; };
const fs = require("fs"), path = require("path");
const id = Number(fs.readFileSync(path.join(process.env.BBH_IO, "wmo-id.txt"), "utf8").trim());
const listfile = require_listfile();
const entry = listfile.getByIDOrUnknown(id);
document.getElementById("container").__vue_app__._instance.proxy.setActiveModule("tab_models");
await wait(1500);
v.userInputFilterModels = "";
v.overrideModelList = [entry];
v.selectionModels = [entry];
await wait(1500);
await until(() => !v.isBusy && (v.modelViewerWMOGroups || []).length > 0, 120000);
// The furniture (doodads) loads after the building; wait until the "Loading doodad set" notice is gone.
await until(() => !(v.toast && /doodad/i.test(v.toast.message || "")), 180000);
await wait(2000);
await wait(1500);
for (const g of v.modelViewerWMOGroups || []) g.checked = true;
for (const s of v.modelViewerWMOSets || []) s.checked = true;
v.config.exportModelFormat = (fs.existsSync(path.join(process.env.BBH_IO, "wmo-format.txt")) ? fs.readFileSync(path.join(process.env.BBH_IO, "wmo-format.txt"), "utf8").trim() : "GLTF");
await wait(800);
await __bbhShot("wmo.png");
const before = Date.now();
const btn = [...document.querySelectorAll(".ui-menu-button input[type=button], .ui-menu-button .ui-menu-button-main, .ui-menu-button button, .ui-menu-button > *")]
  .find((b) => b.offsetParent && /export/i.test((b.value || b.textContent || "").trim()));
if (!btn) return { error: "no export button", buttons: [...document.querySelectorAll(".ui-menu-button *")].filter((b) => b.offsetParent).map((b) => b.tagName + ":" + (b.value || b.textContent || "").trim().slice(0, 30)).slice(0, 20) };
btn.click();
let sawBusy = false; const t0 = Date.now();
while (Date.now() - t0 < 240000) { if (v.isBusy) sawBusy = true; else if (sawBusy) break; await wait(300); }
await wait(1500);
const dir = v.config.exportDirectory;
const found = [];
const walk = (d) => { for (const f of fs.readdirSync(d, { withFileTypes: true })) { const p = path.join(d, f.name); if (f.isDirectory()) walk(p); else if (fs.statSync(p).mtimeMs >= before && /\.(gltf|glb|bin)$/i.test(f.name)) found.push(p + " " + fs.statSync(p).size); } };
walk(dir);
return { name: entry, groups: (v.modelViewerWMOGroups || []).length, sets: (v.modelViewerWMOSets || []).map((s) => s.label), sawBusy, toast: v.toast && v.toast.message, files: found.filter((f) => !/.png /i.test(f)).slice(0, 30), pngs: found.filter((f) => /.png /i.test(f)).length, count: found.length };
