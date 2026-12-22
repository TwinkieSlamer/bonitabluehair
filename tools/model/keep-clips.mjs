#!/usr/bin/env node
// Keep the idle clip and the emotes the 3D stage's buttons play, and drop the other ~390 clips of a WoW export.
//
//   node keep-clips.mjs raw.glb clips.glb
//
// Clips are picked by their animation number and variation in WoW ("EmoteDance (ID 69 variation 1)"), not by their
// place in the file, and renamed to what index.html asks for (EMOTES there). The dance is three clips, played in turn.
import { NodeIO } from '@gltf-transform/core';
import { ALL_EXTENSIONS } from '@gltf-transform/extensions';
import { prune, resample } from '@gltf-transform/functions';
import { MeshoptDecoder, MeshoptEncoder } from 'meshoptimizer';

const WANTED = { Idle: [0, 0], Dance1: [69, 0], Dance2: [69, 1], Dance3: [69, 2], Cheer: [68, 0], Flex: [82, 0], Wave: [67, 0], Laugh: [70, 0], Roar: [74, 0] };
const [, , input, output] = process.argv;
if (!input || !output) { console.error('Usage: node keep-clips.mjs <input.glb> <output.glb>'); process.exit(1); }

await MeshoptDecoder.ready; await MeshoptEncoder.ready;
const io = new NodeIO().registerExtensions(ALL_EXTENSIONS)
  .registerDependencies({ 'meshopt.decoder': MeshoptDecoder, 'meshopt.encoder': MeshoptEncoder });
const doc = await io.read(input);
const anims = doc.getRoot().listAnimations(), keep = new Map();
for (const [name, [id, variation]] of Object.entries(WANTED)) {
  const clip = anims.find((a) => a.getName().endsWith(`(ID ${id} variation ${variation})`));
  if (!clip) { console.error(`No clip with ID ${id} variation ${variation} (${name}).`); process.exit(1); }
  keep.set(clip, name);
}
for (const a of anims) if (keep.has(a)) a.setName(keep.get(a)); else a.dispose();
// Drop keyframes that change nothing you could see (0.001 is about a tenth of a degree, or a millimetre).
await doc.transform(resample({ tolerance: 0.001 }), prune());
await io.write(output, doc);
console.log(`Kept ${[...keep.values()].join(', ')}; dropped ${anims.length - keep.size} other clips.`);
