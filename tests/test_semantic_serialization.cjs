const test = require('node:test');
const assert = require('node:assert/strict');
const Engine = require('../mouher-dashboard/static/semantic-annotation.js');

const rect = (x0, y0, x1, y1) => [
  [x0, y0],
  [x1, y0],
  [x1, y1],
  [x0, y1],
];
test('export and import round-trip version 2 state without sharing references', () => {
  const engine = new Engine();
  engine.addClass('Glasses', '#38bdf8', 'context');
  engine.setClassVisibility(8, false);
  engine.addObject('Glasses 1', 8, 'glasses-1');
  engine.addPolygon(rect(0.2, 0.2, 0.4, 0.4), {
    classId: 8,
    objectId: 'glasses-1',
    enabled: false,
    id: 'glasses-poly',
  });
  engine.addBrush([[0.5, 0.5], [0.7, 0.6]], {
    classId: 4,
    size: 0.04,
    id: 'clothes-brush',
  });
  engine.setActiveClass(8);
  engine.setActiveObject('glasses-1');

  const exported = engine.export();
  assert.equal(exported.version, 2);
  assert.equal(exported.coordinateSystem, 'normalized');
  assert.equal(exported.activeClassId, 8);
  assert.equal(exported.activeObjectId, 'glasses-1');
  assert.deepEqual(engine.toJSON(), exported);

  const restored = new Engine();
  restored.importState(JSON.stringify(exported));
  assert.deepEqual(restored.export(), exported);
  restored.importState(exported);
  exported.annotations[0].points[0][0] = 0.99;
  exported.classes[1].name = 'Changed';
  assert.equal(engine.getAnnotation('glasses-poly').points[0][0], 0.2);
  assert.equal(engine.getClass(1).name, 'Hair');
  assert.equal(restored.getClass(8).name, 'Glasses');
  assert.equal(restored.getClass(8).visible, false);
  assert.equal(restored.getAnnotation('glasses-poly').enabled, false);
  assert.equal(restored.getAnnotation('glasses-poly').objectId, 'glasses-1');
  assert.equal(restored.getAnnotation('clothes-brush').size, 0.04);

  assert.throws(() => restored.importState({ version: 3 }));
  assert.throws(() => restored.importState({ version: 0 }));
  assert.throws(() => restored.importState('{bad json'));
  const malformed = new Engine();
  malformed.importState({ version: 2, annotations: 'bad' });
  assert.equal(malformed.annotations.length, 0);
  assert.equal(malformed.classes.length, 8);
});

test('version 1 and polygon-list imports map into the unified ordered model', () => {
  const engine = new Engine();
  engine.importState({
    version: 1,
    polygons: [
      {
        id: 'legacy-1',
        type: 'polygon',
        operation: 'include',
        classId: 4,
        points: rect(0.1, 0.1, 0.5, 0.5),
        enabled: false,
      },
      {
        id: 'bad',
        type: 'polygon',
        operation: 'include',
        classId: 4,
        points: [[0, 0]],
      },
      {
        id: 'unknown-class',
        type: 'polygon',
        operation: 'include',
        classId: 99,
        points: rect(0.1, 0.1, 0.5, 0.5),
      },
    ],
  });
  assert.equal(engine.classes.length, 8);
  assert.equal(engine.annotations.length, 1);
  assert.equal(engine.annotations[0].id, 'legacy-1');
  assert.equal(engine.annotations[0].enabled, false);
  assert.equal(engine.annotations[0].objectId, null);
  assert.equal(engine.selectedAnnotationId, null);
  assert.equal(engine.canUndo(), false);

  const arrayEngine = new Engine();
  arrayEngine.importState([
    {
      id: 'array-1',
      classId: 4,
      operation: 'include',
      points: rect(0.2, 0.2, 0.4, 0.4),
    },
  ]);
  assert.equal(arrayEngine.annotations.length, 1);
  assert.equal(arrayEngine.annotations[0].type, 'polygon');
  assert.equal(arrayEngine.annotations[0].id, 'array-1');
});

test('mobile MediaPipe labels map to preserved semantic classes and resampling stays nearest', () => {
  const labels = new Uint8Array(16);
  labels[0] = 1;
  labels[1 * 4 + 1] = 1;
  labels[2 * 4 + 2] = 1;
  labels[1 * 4 + 2] = 255;
  const selfie = Engine.mapMobileLabels(
    { labels, width: 4, height: 4, model: 'selfie' },
    [1],
    [0.25, 0.25, 0.5, 0.5],
  );
  assert.equal(selfie.labels[0], 0, 'outside subject box excluded');
  assert.equal(selfie.labels[1 * 4 + 1], 7, 'selfie person maps to class 7');
  assert.equal(selfie.labels[2 * 4 + 2], 7);
  assert.equal(selfie.labels[1 * 4 + 2], 0, 'outside-ROI sentinel ignored');

  const humanLabels = new Uint8Array(16);
  humanLabels[1 * 4 + 1] = 1;
  humanLabels[1 * 4 + 2] = 2;
  humanLabels[2 * 4 + 2] = 5;
  humanLabels[2 * 4 + 1] = 255;
  humanLabels[0] = 0;
  const human = Engine.mapMobileLabels(
    { labels: humanLabels, width: 4, height: 4, model: 'human' },
    [1, 2, 5],
    [0, 0, 1, 1],
  );
  assert.equal(human.labels[1 * 4 + 1], 1);
  assert.equal(human.labels[1 * 4 + 2], 2);
  assert.equal(human.labels[2 * 4 + 2], 5);
  assert.equal(human.labels[2 * 4 + 1], 0);
  assert.equal(human.labels[0], 0);
  const filtered = Engine.mapMobileLabels(
    { labels: humanLabels, width: 4, height: 4, model: 'human' },
    [2],
    [0, 0, 1, 1],
  );
  assert.equal(filtered.labels[1 * 4 + 1], 0);
  assert.equal(filtered.labels[1 * 4 + 2], 2);
  assert.throws(() => Engine.mapMobileLabels({ width: 4, height: 4 }, [1]));
  assert.throws(() =>
    Engine.mapMobileLabels({ labels: new Uint8Array(4), width: 4, height: 4 }, [1]),
  );

  const small = Uint8Array.from([1, 2, 0, 4]);
  const up = Engine.resampleLabels(small, 2, 2, 4, 4);
  assert.deepEqual(Array.from(up), [
    1, 1, 2, 2,
    1, 1, 2, 2,
    0, 0, 4, 4,
    0, 0, 4, 4,
  ]);
  const same = Engine.resampleLabels(small, 2, 2, 2, 2);
  assert.deepEqual(Array.from(same), [1, 2, 0, 4]);
  assert.notEqual(same, small);
  same[0] = 9;
  assert.equal(small[0], 1);
  const down = Engine.resampleLabels(up, 4, 4, 2, 2);
  assert.deepEqual(Array.from(down), [1, 2, 0, 4]);
});

test('view transforms map pointer, fit/zoom and anchored scroll correctly', () => {
  const rectValue = { left: 100, top: 50, width: 200, height: 100 };
  assert.deepEqual(
    Engine.normalizedFromRect(150, 100, rectValue),
    [0.25, 0.5],
  );
  assert.deepEqual(
    Engine.normalizedFromRect(0, 999, rectValue),
    [0, 1],
    'pointer outside the surface clamps to the image',
  );
  assert.deepEqual(
    Engine.normalizedFromRect(10, 10, { left: 0, top: 0, width: 0, height: 0 }),
    [0, 0],
  );

  const fit = Engine.fitSurface(400, 200, 1920, 1080, 1);
  assert.ok(Math.abs(fit.width - (200 * 16) / 9) < 1e-9);
  assert.equal(fit.height, 200);
  assert.equal(fit.zoomed, false);
  const zoomed = Engine.fitSurface(400, 200, 1920, 1080, 2);
  assert.ok(Math.abs(zoomed.width - fit.width * 2) < 1e-9);
  assert.ok(Math.abs(zoomed.height - 400) < 1e-9);
  assert.equal(zoomed.zoomed, true);
  assert.equal(Engine.fitSurface(0, 200, 1920, 1080, 1), null);
  assert.equal(Engine.fitSurface(400, 200, 1920, 1080, 0), null);

  const surface = { left: 50, top: 30, width: 400, height: 200 };
  assert.deepEqual(
    Engine.anchoredScroll(100, 20, surface, 0.5, 0.5, 250, 130),
    { scrollLeft: 100, scrollTop: 20 },
  );
  assert.deepEqual(
    Engine.anchoredScroll(100, 20, surface, 0.5, 0.5, 200, 100),
    { scrollLeft: 150, scrollTop: 50 },
  );
  assert.deepEqual(
    Engine.anchoredScroll(10, 10, { left: 0, top: 0, width: 0, height: 0 }, 0.5, 0.5, 5, 5),
    { scrollLeft: 10, scrollTop: 10 },
  );
});

test('stale QA snapshots are rejected on generation or revision changes', () => {
  const current = { generation: 4, revision: 2 };
  assert.equal(Engine.isStaleQa({ generation: 4, revision: 2 }, current), false);
  assert.equal(Engine.isStaleQa({ generation: 3, revision: 2 }, current), true);
  assert.equal(Engine.isStaleQa({ generation: 4, revision: 1 }, current), true);
  assert.equal(Engine.isStaleQa(null, current), true);
  assert.equal(Engine.isStaleQa({ generation: 4, revision: 2 }, null), true);
  assert.equal(Engine.isStaleQa({ generation: 4.5, revision: 2 }, current), true);
});

test('compose rejects invalid dimensions and separates semantic binary subject and instance masks', () => {
  const engine = new Engine();
  assert.deepEqual(
    Array.from(engine.compose({ width: 4, height: 4 }).labels),
    [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  );
  assert.throws(() => engine.compose({ width: 0, height: 4 }));
  assert.throws(() => engine.compose({ width: 4, height: 4.5 }));
  assert.throws(() => engine.compose({ width: 4, height: 4, baseLabels: new Uint8Array(5) }));
  assert.throws(() => engine.compose({ width: 5000, height: 5000 }));

  const base = new Uint8Array(16);
  base[0] = 4;
  base[1 * 4 + 1] = 6;
  base[2 * 4 + 2] = 0;
  const before = new Uint8Array(base);
  const composed = engine.compose({ width: 4, height: 4, baseLabels: base });
  assert.deepEqual(base, before);
  assert.equal(composed.labels[0], 4);
  assert.equal(composed.binary[0], 255);
  assert.equal(composed.subject[0], 255);
  assert.equal(composed.instances[0], 255);
  assert.equal(composed.labels[5], 6);
  assert.equal(composed.binary[5], 255, 'context remains in binary foreground');
  assert.equal(composed.subject[5], 0, 'context excluded from subject-only mask');
  assert.equal(composed.instances[5], 255);
  assert.equal(composed.labels[10], 0);
  assert.equal(composed.binary[10], 0);
  assert.equal(composed.subject[10], 0);
  assert.equal(composed.instances[10], 0);

  engine.setClassVisibility(4, false);
  const hidden = engine.compose({ width: 4, height: 4, baseLabels: base });
  assert.equal(hidden.subject[0], 255, 'class visibility only affects display');
  engine.setClassRole(4, 'context');
  const context = engine.compose({ width: 4, height: 4, baseLabels: base });
  assert.equal(context.subject[0], 0);
  assert.equal(context.binary[0], 255);
});
