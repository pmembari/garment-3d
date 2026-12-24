import { $ } from "./configuration.mjs";
import { getBaseLabels } from "./renderer.mjs";
import { semanticEditor } from "./state.mjs";

export function crc32(bytes) {
  let table = crc32.table;
  if (!table) {
    table = crc32.table = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      table[n] = c >>> 0;
    }
  }
  let crc = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) {
    crc = table[(crc ^ bytes[i]) & 255] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

export function pngChunk(type, data) {
  const out = new Uint8Array(12 + data.length);
  const view = new DataView(out.buffer);
  view.setUint32(0, data.length, false);
  for (let i = 0; i < 4; i++) out[4 + i] = type.charCodeAt(i);
  out.set(data, 8);
  view.setUint32(8 + data.length, crc32(out.subarray(4, 8 + data.length)), false);
  return out;
}

export async function encodeGrayscalePng(labels, width, height) {
  if (labels.length !== width * height) throw Error("Invalid mask dimensions");
  if (typeof CompressionStream !== "function") {
    throw Error("This browser cannot encode lossless label masks");
  }
  const stride = width + 1;
  const raw = new Uint8Array(stride * height);
  for (let y = 0; y < height; y++) {
    raw[y * stride] = 0;
    raw.set(labels.subarray(y * width, (y + 1) * width), y * stride + 1);
  }
  const compressed = new Uint8Array(
    await new Response(
      new Blob([raw]).stream().pipeThrough(new CompressionStream("deflate")),
    ).arrayBuffer(),
  );
  const ihdr = new Uint8Array(13);
  const hv = new DataView(ihdr.buffer);
  hv.setUint32(0, width, false);
  hv.setUint32(4, height, false);
  ihdr[8] = 8;
  ihdr[9] = 0;
  ihdr[10] = 0;
  ihdr[11] = 0;
  ihdr[12] = 0;
  const signature = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]);
  return new Blob(
    [
      signature,
      pngChunk("IHDR", ihdr),
      pngChunk("IDAT", compressed),
      pngChunk("IEND", new Uint8Array()),
    ],
    { type: "image/png" },
  );
}

export async function buildFinalExport() {
  const im = $("studioPhoto");
  const width = im.naturalWidth,
    height = im.naturalHeight;
  if (!width || !height) throw Error("Photo is not loaded");
  const baseLabels = getBaseLabels(width, height);
  const composed = semanticEditor.compose({
    width,
    height,
    baseLabels,
  });
  const state = semanticEditor.export();
  const semanticPng = await encodeGrayscalePng(
    composed.labels,
    width,
    height,
  );
  const binaryPng = await encodeGrayscalePng(
    composed.binary,
    width,
    height,
  );
  const subjectPng = await encodeGrayscalePng(
    composed.subject,
    width,
    height,
  );
  const instancePng = await encodeGrayscalePng(
    composed.instances,
    width,
    height,
  );
  const basePng = await encodeGrayscalePng(baseLabels, width, height);
  return {
    state,
    composed,
    semanticPng,
    binaryPng,
    subjectPng,
    instancePng,
    basePng,
  };
}
