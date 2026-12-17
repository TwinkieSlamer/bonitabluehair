// List game files whose path matches the pattern in <BBH_IO>/find.txt (a regular expression, case-insensitive).
const fs = require("fs"), path = require("path");
const re = new RegExp(fs.readFileSync(path.join(process.env.BBH_IO, "find.txt"), "utf8").trim(), "i");
const listfile = require_listfile();
const names = [...new Set([".wmo", ".m2", ".blp"].flatMap((x) => listfile.getFilenamesByExtension(x) || []))];
return names.map((n) => typeof n === "string" ? n : (n && n.fileName) || String(n)).filter((n) => re.test(n)).slice(0, 120);
