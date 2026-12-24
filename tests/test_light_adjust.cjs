const test = require('node:test');
const assert = require('node:assert/strict');
const Light = require('../mouher-dashboard/static/light-adjust.js');

const solid = (r, g, b, alpha = 255) => new Uint8ClampedArray([r, g, b, alpha]);

test('normalize returns bounded deterministic recipes and safe defaults', () => {
  assert.deepEqual(Light.defaults(), {
    exposure: 0,
    contrast: 0,
    shadows: 0,
    highlights: 0,
  });
  assert.deepEqual(Light.normalize(null), Light.defaults());
  assert.deepEqual(Light.normalize('bad'), Light.defaults());
  assert.deepEqual(
    Light.normalize({
      exposure: 250,
      contrast: -250,
      shadows: 12.6,
      highlights: NaN,
      unknown: 99,
    }),
    { exposure: 100, contrast: -100, shadows: 13, highlights: 0 },
  );
  assert.equal(Light.isIdentity(Light.defaults()), true);
  assert.equal(Light.isIdentity({ exposure: 0, contrast: 0, shadows: 0, highlights: 0 }), true);
  assert.equal(Light.isIdentity({ exposure: 0, contrast: 1, shadows: 0, highlights: 0 }), false);
});

test('identity application is a no-op and apply never mutates its input', () => {
  const original = solid(90, 120, 160, 200);
  const inPlace = solid(90, 120, 160, 200);
  const same = Light.applyInPlace(inPlace, Light.defaults());
  assert.equal(same, inPlace);
  assert.deepEqual(Array.from(inPlace), Array.from(original));

  const adjusted = Light.apply(original, { exposure: 40 });
  assert.notEqual(adjusted, original);
  assert.deepEqual(Array.from(original), Array.from(solid(90, 120, 160, 200)));
  assert.notDeepEqual(Array.from(adjusted), Array.from(original));
  assert.equal(adjusted.length, original.length);
  assert.equal(adjusted[3], 200, 'alpha is preserved');
});

test('exposure raises or lowers color channels with clamped output', () => {
  const base = solid(100, 120, 140, 255);
  const brighter = Light.apply(base, { exposure: 100 });
  const darker = Light.apply(base, { exposure: -100 });
  for (let channel = 0; channel < 3; channel++) {
    assert.ok(brighter[channel] > base[channel]);
    assert.ok(darker[channel] < base[channel]);
  }
  assert.equal(brighter[3], 255);
  const white = Light.apply(solid(255, 255, 255), { exposure: 100 });
  assert.deepEqual(Array.from(white), [255, 255, 255, 255]);
  const black = Light.apply(solid(0, 0, 0), { exposure: 100 });
  assert.deepEqual(Array.from(black), [0, 0, 0, 255]);
});

test('contrast expands or compresses tones around mid-gray', () => {
  const dark = solid(60, 60, 60);
  const bright = solid(180, 180, 180);
  const high = Light.apply(dark, { contrast: 100 });
  const highBright = Light.apply(bright, { contrast: 100 });
  assert.ok(high[0] < dark[0]);
  assert.ok(highBright[0] > bright[0]);
  const low = Light.apply(dark, { contrast: -100 });
  const lowBright = Light.apply(bright, { contrast: -100 });
  assert.ok(low[0] > dark[0]);
  assert.ok(lowBright[0] < bright[0]);
});

test('shadows lift or deepen dark tones without shifting bright tones', () => {
  const dark = solid(32, 32, 32);
  const bright = solid(200, 200, 200);
  const liftedDark = Light.apply(dark, { shadows: 100 });
  const liftedBright = Light.apply(bright, { shadows: 100 });
  assert.ok(liftedDark[0] > dark[0] + 20);
  assert.equal(liftedBright[0], bright[0]);
  const crushedDark = Light.apply(dark, { shadows: -100 });
  const crushedBright = Light.apply(bright, { shadows: -100 });
  assert.ok(crushedDark[0] < dark[0]);
  assert.equal(crushedBright[0], bright[0]);
});

test('highlights recover or lift bright tones without shifting dark tones', () => {
  const dark = solid(30, 30, 30);
  const bright = solid(240, 240, 240);
  const recovered = Light.apply(bright, { highlights: -100 });
  const recoveredDark = Light.apply(dark, { highlights: -100 });
  assert.ok(recovered[0] < bright[0] - 20);
  assert.equal(recoveredDark[0], dark[0]);
  const boosted = Light.apply(solid(200, 200, 200), { highlights: 100 });
  assert.ok(boosted[0] > 200);
  const boostedDark = Light.apply(dark, { highlights: 100 });
  assert.equal(boostedDark[0], dark[0]);
});

test('autoAdjust corrects dark and bright captures and keeps balanced captures unchanged', () => {
  const dark = Light.apply(solid(40, 40, 40), {});
  const flatDark = new Uint8ClampedArray(400 * 4);
  for (let i = 0; i < 400; i++) flatDark.set([40, 40, 40, 255], i * 4);
  const darkPlan = Light.autoAdjust(flatDark);
  assert.ok(darkPlan.exposure > 0);
  assert.ok(darkPlan.shadows > 0);
  assert.equal(darkPlan.highlights, 0);
  const lifted = Light.apply(flatDark, darkPlan);
  assert.ok(lifted[0] > flatDark[0]);
  assert.ok(lifted[0] <= 255);

  const flatBright = new Uint8ClampedArray(400 * 4);
  for (let i = 0; i < 400; i++) flatBright.set([230, 230, 230, 255], i * 4);
  const brightPlan = Light.autoAdjust(flatBright);
  assert.ok(brightPlan.exposure < 0);
  assert.ok(brightPlan.highlights < 0);
  const lowered = Light.apply(flatBright, brightPlan);
  assert.ok(lowered[0] < flatBright[0]);

  const gradient = new Uint8ClampedArray(100 * 4);
  for (let i = 0; i < 100; i++) {
    const value = Math.round(30 + (190 * i) / 99);
    gradient.set([value, value, value, 255], i * 4);
  }
  assert.equal(Light.isIdentity(Light.autoAdjust(gradient)), true);
  assert.equal(Light.isIdentity(Light.autoAdjust(new Uint8ClampedArray(0))), true);
  assert.equal(dark.length, 4, 'helper fixture shape is untouched');
});

test('buildLut and describe are deterministic and readable', () => {
  const lut = Light.buildLut({ exposure: 25, contrast: 10, shadows: 20, highlights: -15 });
  assert.equal(lut.length, 256);
  for (let i = 1; i < lut.length; i++) {
    assert.ok(lut[i] >= lut[i - 1], 'monotonic tone curve');
  }
  assert.equal(Light.describe(Light.defaults()), 'Original capture (no light edits)');
  assert.equal(
    Light.describe({ exposure: 12, contrast: -5, shadows: 20, highlights: -15 }),
    'Exposure +12, Contrast -5, Shadows +20, Highlights -15',
  );
  assert.equal(Light.describe({ exposure: 0, contrast: 0, shadows: -7, highlights: 0 }), 'Shadows -7');
});
