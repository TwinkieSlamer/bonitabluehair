// Optional, when he wears the Guild Tabard: wow.export 0.2.21 draws it plain for this client, so this saves the
// crest's own layers as PNGs for paint-tabard.py to paint onto the exported body texture.
// The crest is read from <BBH_IO>/tabard.json: {"background": 1, "border_style": 4, "border_color": 14,
// "emblem_design": 142, "emblem_color": 14} (Blizzard's guild page: crest.background.color.id, crest.border.id,
// crest.border.color.id, crest.emblem.id, crest.emblem.color.id). Writes <BBH_IO>/tabard-<layer>-<section>.png and
// returns where each body section sits in the body texture. Run after step-import.js.
const fs = require("fs"), path = require("path");
const DIR = process.env.BBH_IO, v = core.view;
const cfg = JSON.parse(fs.readFileSync(path.join(DIR, "tabard.json"), "utf8"));
const T = require_DBGuildTabard(), db2 = require_db2(), BLPFile = require_blp();
await T.ensureInitialized();
const tier = T.getTabardTier(5976), out = { layers: [], sections: [] };
for (const comp of [3, 4]) {   // 3 upper torso, 4 lower torso
  const ids = { background: T.getBackgroundFDID(tier, comp, cfg.background), emblem: T.getEmblemFDID(comp, cfg.emblem_design, cfg.emblem_color), border: T.getBorderFDID(tier, comp, cfg.border_style, cfg.border_color) };
  for (const [layer, fdid] of Object.entries(ids)) {
    if (!fdid) continue;
    const blp = new BLPFile(await v.casc.getFile(fdid));
    const file = path.join(DIR, "tabard-" + layer + "-" + comp + ".png");
    await blp.saveToPNG(file, 15);
    out.layers.push({ layer, section: comp, fdid, size: blp.width + "x" + blp.height, file });
  }
}
for (const row of (await db2.CharComponentTextureSections.getAllRows()).values()) if (row.SectionType === 3 || row.SectionType === 4) out.sections.push(row);
out.layouts = [...(await db2.CharComponentTextureLayouts.getAllRows()).entries()].map(([id, r]) => ({ id, ...r }));
return out;
