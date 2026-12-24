const test = require('node:test');
const assert = require('node:assert/strict');
const Engine = require('../mouher-dashboard/static/semantic-annotation.js');

const rect = (x0, y0, x1, y1) => [
  [x0, y0],
  [x1, y0],
  [x1, y1],
  [x0, y1],
];

test('default classes preserve MediaPipe IDs 0 through 7 and roles', () => {
  const engine = new Engine();
  assert.equal(Engine.SCHEMA_VERSION, 2);
  assert.deepEqual(
    engine.classes.map((c) => c.id),
    [0, 1, 2, 3, 4, 5, 6, 7],
  );
  assert.equal(engine.getClass(0).role, 'background');
  assert.equal(engine.getClass(4).name, 'Clothes');
  assert.equal(engine.getClass(4).role, 'subject');
  assert.equal(engine.getClass(6).name, 'Chair');
  assert.equal(engine.getClass(6).role, 'context');
  assert.equal(engine.getClass(7).name, 'Person');
  assert.equal(engine.getClass(7).role, 'subject');
  for (const cls of engine.classes) {
    assert.equal(cls.visible, true);
    assert.equal(cls.builtin, true);
  }
  assert.equal(engine.activeClassId, 3);
  assert.equal(engine.activeObjectId, null);
});

test('custom classes support create rename color role visibility and delete reassignment', () => {
  const engine = new Engine();
  const id = engine.addClass('Glasses', '#38bdf8', 'context');
  assert.equal(id, 8);
  assert.equal(engine.activeClassId, 8);
  assert.equal(engine.getClass(id).role, 'context');
  assert.equal(engine.getClass(id).visible, true);
  assert.equal(engine.getClass(id).builtin, false);

  assert.throws(() => engine.addClass('glasses', '#000000', 'context'));
  assert.throws(() => engine.addClass('Bad color', 'blue', 'context'));
  assert.throws(() => engine.addClass('Bad role', '#000000', 'background'));
  assert.throws(() => engine.addClass('', '#000000', 'subject'));

  engine.renameClass(id, 'Eyewear');
  assert.equal(engine.getClass(id).name, 'Eyewear');
  assert.throws(() => engine.renameClass(id, 'Chair'));

  engine.setClassColor(id, '#ABCDEF');
  assert.equal(engine.getClass(id).color, '#ABCDEF');
  assert.throws(() => engine.setClassColor(id, 'red'));

  engine.setClassRole(id, 'subject');
  assert.equal(engine.getClass(id).role, 'subject');
  assert.throws(() => engine.setClassRole(0, 'subject'));
  assert.throws(() => engine.setClassRole(1, 'background'));
  assert.throws(() => engine.setClassRole(id, 'other'));

  engine.setClassVisibility(id, false);
  assert.equal(engine.getClass(id).visible, false);
  assert.equal(engine.activeClassId, id, 'visibility is separate from active class');
  assert.equal(engine.classRole(id), 'subject', 'visibility is separate from role');

  engine.setActiveClass(4);
  assert.equal(engine.activeClassId, 4);

  const object = engine.addObject('Shades left', id, 'shades-left');
  assert.equal(object.id, 'shades-left');
  engine.addPolygon(rect(0.2, 0.2, 0.4, 0.4), {
    classId: id,
    objectId: object.id,
    id: 'shades-poly',
  });
  assert.throws(() => engine.deleteClass(0, 4));
  assert.throws(() => engine.deleteClass(1, 4));
  assert.throws(() => engine.deleteClass(id, id));
  assert.throws(() => engine.deleteClass(id, 999));

  engine.setActiveClass(id);
  const changed = engine.deleteClass(id, 4);
  assert.equal(changed, 1);
  assert.equal(engine.getClass(id), null);
  assert.equal(engine.getAnnotation('shades-poly').classId, 4);
  assert.equal(engine.getAnnotation('shades-poly').operation, 'include');
  assert.equal(engine.getObject('shades-left').classId, 4);
  assert.equal(engine.activeClassId, 4, 'deleted active class falls back to target');

  const second = engine.addClass('Bag', '#f97316', 'context');
  engine.addPolygon(rect(0.1, 0.1, 0.3, 0.3), {
    classId: second,
    objectId: null,
    id: 'bag-poly',
  });
  engine.deleteClass(second, 0);
  assert.equal(engine.getAnnotation('bag-poly').classId, 0);
  assert.equal(engine.getAnnotation('bag-poly').operation, 'exclude');
  assert.equal(engine.getAnnotation('bag-poly').objectId, null);
});

test('object instances stay independent even when sharing a class', () => {
  const engine = new Engine();
  const left = engine.addObject('Chair left', 6, 'chair-left');
  const right = engine.addObject('Chair right', 6, 'chair-right');
  assert.notEqual(left.id, right.id);
  assert.equal(engine.activeObjectId, 'chair-right');

  engine.addPolygon(rect(0.1, 0.1, 0.4, 0.4), {
    classId: 6,
    objectId: left.id,
    id: 'left-poly',
  });
  engine.addPolygon(rect(0.5, 0.1, 0.8, 0.4), {
    classId: 6,
    objectId: right.id,
    id: 'right-poly',
  });
  const first = engine.compose({ width: 10, height: 10 });
  assert.equal(first.labels[2 * 10 + 2], 6);
  assert.equal(first.labels[2 * 10 + 6], 6);
  assert.equal(first.instances[2 * 10 + 2], 1);
  assert.equal(first.instances[2 * 10 + 6], 2);
  assert.equal(first.subject[2 * 10 + 2], 0, 'context chair is not subject-only');
  assert.equal(first.binary[2 * 10 + 2], 255);

  assert.throws(() => engine.setAnnotationObject('left-poly', 'missing'));
  assert.throws(() => engine.addObject('Bad', 999));
  assert.throws(() => engine.addObject(' ', 6));

  engine.deleteObject(left.id, right.id);
  assert.equal(engine.getObject(left.id), null);
  assert.equal(engine.getAnnotation('left-poly').objectId, right.id);
  const merged = engine.compose({ width: 10, height: 10 });
  assert.equal(merged.instances[2 * 10 + 2], 1, 'remaining object becomes index 1');
  assert.equal(merged.instances[2 * 10 + 6], 1);

  engine.setAnnotationObject('left-poly', null);
  const unassigned = engine.compose({ width: 10, height: 10 });
  assert.equal(unassigned.instances[2 * 10 + 2], 255);
  assert.equal(unassigned.instances[2 * 10 + 6], 1);
});

test('annotations store normalized geometry, operation, class, object, enabled and stable ids', () => {
  const engine = new Engine();
  const object = engine.addObject('Person', 4, 'person-001');
  engine.setActiveClass(4);
  engine.setActiveObject(object.id);
  const polygon = engine.addPolygon(rect(0.1, 0.2, 0.5, 0.6), {
    id: 'polygon-1',
  });
  assert.equal(polygon.id, 'polygon-1');
  assert.deepEqual(polygon, {
    id: 'polygon-1',
    type: 'polygon',
    operation: 'include',
    classId: 4,
    objectId: 'person-001',
    points: rect(0.1, 0.2, 0.5, 0.6),
    enabled: true,
  });
  assert.equal(engine.selectedAnnotationId, 'polygon-1');

  const duplicateId = engine.addPolygon(rect(0.1, 0.2, 0.5, 0.6), {
    id: 'polygon-1',
  });
  assert.notEqual(duplicateId.id, 'polygon-1');
  assert.match(duplicateId.id, /^ann-/);

  const excluded = engine.addAnnotation('polygon', rect(0.2, 0.2, 0.3, 0.3), {
    operation: 'exclude',
    classId: 4,
    id: 'erase-shape',
  });
  assert.equal(excluded.classId, 0);
  assert.equal(excluded.operation, 'exclude');
  assert.equal(excluded.objectId, null);

  const background = engine.addAnnotation('polygon', rect(0.2, 0.2, 0.3, 0.3), {
    operation: 'include',
    classId: 0,
    id: 'background-shape',
  });
  assert.equal(background.operation, 'exclude');
  assert.equal(background.classId, 0);

  const brush = engine.addBrush([[0.2, 0.5], [0.7, 0.5]], {
    classId: 4,
    id: 'brush-1',
  });
  assert.equal(brush.size, 0.02, 'default brush diameter is normalized');
  assert.deepEqual(brush.points, [[0.2, 0.5], [0.7, 0.5]]);
  const sized = engine.addBrush([[0.5, 0.5]], {
    classId: 4,
    size: 0.05,
    enabled: false,
    id: 'brush-2',
  });
  assert.equal(sized.size, 0.05);
  assert.equal(sized.enabled, false);

  for (const [type, points] of [
    ['polygon', [[0, 0], [1, 1]]],
    ['polygon', [[0, 0], [1, 0], [1, 1], [2, 0]]],
    ['polygon', [[0, 0], [1, 0], [-0.1, 1]]],
    ['brush', []],
    ['brush', [[0, 0], [0, NaN]]],
    ['line', rect(0.1, 0.1, 0.2, 0.2)],
  ]) {
    assert.throws(() => engine.addAnnotation(type, points), Error);
  }
  assert.throws(() => engine.addAnnotation('brush', [[0.5, 0.5]], { size: 0 }));
  assert.throws(() => engine.addAnnotation('brush', [[0.5, 0.5]], { size: 0.3 }));
  assert.throws(
    () => engine.addAnnotation('polygon', rect(0.1, 0.1, 0.2, 0.2), { classId: 99 }),
  );
  assert.throws(() =>
    engine.addAnnotation('polygon', rect(0.1, 0.1, 0.2, 0.2), {
      classId: 4,
      objectId: 'missing-object',
    }),
  );
  assert.equal(engine.getAnnotation('brush-2').enabled, false);
});

test('ordered composition layers base then annotations with latest enabled operation winning', () => {
  const engine = new Engine();
  const person = engine.addObject('Person', 4, 'person-001');
  const chair = engine.addObject('Chair', 6, 'chair-001');
  engine.addPolygon(rect(0.2, 0.2, 0.6, 0.6), {
    classId: 4,
    objectId: person.id,
    id: 'person-poly',
  });
  engine.addPolygon(rect(0.4, 0.4, 0.8, 0.8), {
    classId: 6,
    objectId: chair.id,
    id: 'chair-poly',
  });
  engine.addPolygon(rect(0.4, 0.4, 0.5, 0.5), {
    classId: 4,
    objectId: person.id,
    id: 'top-poly',
  });
  const base = new Uint8Array(100);
  base[0] = 4;
  const original = new Uint8Array(base);

  const composed = engine.compose({ width: 10, height: 10, baseLabels: base });
  assert.deepEqual(base, original, 'base mask is never mutated');
  const at = (mask, x, y) => mask[y * 10 + x];
  assert.equal(at(composed.labels, 0, 0), 4, 'base segmentation is layer zero');
  assert.equal(at(composed.instances, 0, 0), 255, 'base foreground starts unassigned');
  assert.equal(at(composed.labels, 3, 3), 4);
  assert.equal(at(composed.instances, 3, 3), 1);
  assert.equal(at(composed.subject, 3, 3), 255);
  assert.equal(at(composed.binary, 3, 3), 255);
  assert.equal(at(composed.labels, 6, 6), 6);
  assert.equal(at(composed.instances, 6, 6), 2);
  assert.equal(at(composed.subject, 6, 6), 0, 'context class excluded from subject mask');
  assert.equal(at(composed.binary, 6, 6), 255);
  assert.equal(at(composed.labels, 4, 4), 4, 'latest include wins in overlap');

  engine.setEnabled('top-poly', false);
  const disabled = engine.compose({ width: 10, height: 10, baseLabels: base });
  assert.equal(at(disabled.labels, 4, 4), 6, 'disabled annotation is skipped');
  assert.equal(at(disabled.instances, 4, 4), 2);
  engine.setEnabled('top-poly', true);
  assert.equal(
    at(engine.compose({ width: 10, height: 10, baseLabels: base }).labels, 4, 4),
    4,
  );

  engine.deleteAnnotation('chair-poly');
  const afterDelete = engine.compose({ width: 10, height: 10, baseLabels: base });
  assert.equal(at(afterDelete.labels, 4, 4), 4);
  assert.equal(at(afterDelete.labels, 5, 5), 4, 'lower polygon shows through');
  assert.equal(at(afterDelete.labels, 6, 6), 0, 'deleted area returns to base/background');
  assert.equal(at(afterDelete.instances, 6, 6), 0);
  engine.deleteAnnotation('top-poly');
  engine.deleteAnnotation('person-poly');
  const baseOnly = engine.compose({ width: 10, height: 10, baseLabels: base });
  assert.deepEqual(baseOnly.labels, base);
  assert.equal(baseOnly.labels[1], 0);
});

test('deleting manual operations reconstructs from base and remaining layers, undo restores order', () => {
  const engine = new Engine();
  engine.addPolygon(rect(0.2, 0.2, 0.6, 0.6), { classId: 4, id: 'first' });
  engine.addPolygon(rect(0.4, 0.4, 0.8, 0.8), { classId: 6, id: 'second' });
  const base = new Uint8Array(100);
  for (let x = 0; x < 4; x++) base[x] = 7;
  const before = engine.compose({ width: 10, height: 10, baseLabels: base });

  engine.deleteAnnotation('second');
  const deleted = engine.compose({ width: 10, height: 10, baseLabels: base });
  assert.equal(deleted.labels[6 * 10 + 6], 0);
  assert.equal(deleted.labels[4 * 10 + 4], 4);
  assert.deepEqual(
    Array.from({ length: 4 }, (_, x) => deleted.labels[x]),
    [7, 7, 7, 7],
    'base pixels remain intact under edits elsewhere',
  );
  assert.equal(before.labels[6 * 10 + 6], 6);

  assert.equal(engine.undo(), true);
  const undone = engine.compose({ width: 10, height: 10, baseLabels: base });
  assert.equal(undone.labels[6 * 10 + 6], 6, 'undo restores deleted top layer');
  assert.equal(engine.redo(), true);
  assert.equal(
    engine.compose({ width: 10, height: 10, baseLabels: base }).labels[6 * 10 + 6],
    0,
  );
  engine.deleteAnnotation('first');
  assert.equal(engine.annotations.length, 0);
  assert.equal(engine.undo(), true);
  assert.equal(engine.annotations.length, 1);
  assert.equal(engine.getAnnotation('first').id, 'first');
  engine.clearHistory();
  assert.equal(engine.canUndo(), false);
  assert.equal(engine.canRedo(), false);
});

test('polygon vertex edits, topmost hit testing and selection work after undo/redo', () => {
  const engine = new Engine();
  const poly = engine.addPolygon(rect(0.2, 0.2, 0.6, 0.6), {
    classId: 4,
    id: 'poly',
  });
  const top = engine.addPolygon(rect(0.4, 0.4, 0.8, 0.8), {
    classId: 6,
    id: 'top',
  });

  engine.moveVertex(poly.id, 0, [0.1, 0.1]);
  assert.deepEqual(poly.points[0], [0.1, 0.1]);
  assert.throws(() => engine.moveVertex(poly.id, 9, [0.1, 0.1]));
  assert.throws(() => engine.moveVertex(poly.id, 0, [1.5, 0.1]));
  assert.equal(top.points[0][0], 0.4);

  engine.insertVertex(poly.id, 1, [0.4, 0.1]);
  assert.equal(poly.points.length, 5);
  assert.deepEqual(poly.points[1], [0.4, 0.1]);
  assert.throws(() => engine.insertVertex(poly.id, -1, [0.2, 0.2]));
  assert.throws(() => engine.insertVertex(poly.id, 99, [0.2, 0.2]));

  engine.deleteVertex(poly.id, 1);
  assert.equal(poly.points.length, 4);
  assert.throws(() => engine.deleteVertex(poly.id, 99));
  while (poly.points.length > 3) engine.deleteVertex(poly.id, 0);
  assert.equal(poly.points.length, 3);
  engine.deleteVertex(poly.id, 0);
  assert.equal(engine.getAnnotation(poly.id), null, 'triangle loses last vertex -> removed');
  assert.equal(engine.undo(), true);
  assert.equal(engine.getAnnotation(poly.id).points.length, 3);

  const fresh = new Engine();
  fresh.addPolygon(rect(0.2, 0.2, 0.6, 0.6), { classId: 4, id: 'lower' });
  fresh.addPolygon(rect(0.4, 0.4, 0.8, 0.8), { classId: 6, id: 'upper' });
  assert.equal(fresh.hitTest([0.45, 0.45], 100, 100, 8, true), 'upper');
  assert.equal(fresh.hitTest([0.45, 0.45], 100, 100, 8, false), 'upper');
  fresh.setEnabled('upper', false);
  assert.equal(fresh.hitTest([0.45, 0.45], 100, 100, 8, true), 'upper');
  assert.equal(fresh.hitTest([0.45, 0.45], 100, 100, 8, false), 'lower');
  assert.equal(fresh.hitTest([0.25, 0.25], 100, 100, 8, false), 'lower');
  assert.equal(fresh.hitTest([0.05, 0.05], 100, 100, 8, false), null);
  assert.equal(fresh.hitTest([0.6, 0.2], 100, 100, 10, false), 'lower');
  fresh.select('lower');
  assert.equal(fresh.selectedAnnotationId, 'lower');
  assert.equal(fresh.select('missing'), null);
  assert.equal(fresh.selectedAnnotationId, null);
});

test('brush paint, continuous append, erase, select and delete compose deterministically', () => {
  const engine = new Engine();
  const brush = engine.addBrush([[0.2, 0.5], [0.8, 0.5]], {
    classId: 4,
    objectId: null,
    size: 0.1,
    id: 'stroke',
  });
  const width = 10;
  const height = 10;
  const paint = engine.compose({ width, height });
  assert.equal(paint.labels[5 * width + 2], 4);
  assert.equal(paint.labels[5 * width + 5], 4);
  assert.equal(paint.labels[2 * width + 5], 0);
  assert.equal(engine.hitTest([0.5, 0.5], 10, 10, 0, false), 'stroke');
  assert.equal(engine.hitTest([0.5, 0.2], 10, 10, 0, false), null);

  engine.updatePoints(brush.id, [...brush.points, [0.8, 0.8]]);
  assert.equal(brush.points.length, 3);
  assert.equal(engine.compose({ width, height }).labels[6 * width + 6], 0);
  assert.throws(() => engine.updatePoints('missing', [[0, 0]]));
  assert.throws(() => engine.updatePoints(brush.id, [[2, 0]]));

  const extended = engine.addBrush([[0.5, 0.5], [0.9, 0.9]], {
    classId: 4,
    size: 0.2,
    id: 'extended',
  });
  engine.updatePoints(extended.id, [[0.5, 0.5], [0.9, 0.9], [0.9, 0.5]]);
  assert.equal(engine.compose({ width, height }).labels[6 * width + 6], 4);

  engine.addBrush([[0.5, 0.5]], {
    classId: 0,
    operation: 'exclude',
    size: 0.2,
    id: 'erase',
  });
  const erased = engine.compose({ width, height });
  assert.equal(erased.labels[5 * width + 5], 0, 'eraser removes latest paint');
  assert.equal(erased.labels[5 * width + 2], 4);
  assert.equal(engine.hitTest([0.5, 0.5], 10, 10, 0, false), 'erase');

  engine.deleteAnnotation('erase');
  assert.equal(engine.compose({ width, height }).labels[5 * width + 5], 4);
  assert.equal(engine.deleteAnnotation('stroke'), true);
  assert.equal(engine.deleteAnnotation('missing'), false);
  engine.deleteAnnotation('extended');
  assert.equal(engine.annotations.length, 0);
  assert.equal(
    engine.compose({ width, height }).labels.reduce((a, b) => a + b, 0),
    0,
  );
});

test('metadata edits share undo/redo with annotations and new edits clear redo', () => {
  const engine = new Engine();
  const classId = engine.addClass('Bag', '#f97316', 'context');
  const object = engine.addObject('Bag 1', classId, 'bag-1');
  engine.addPolygon(rect(0.2, 0.2, 0.4, 0.4), {
    classId,
    objectId: object.id,
    id: 'bag-poly',
  });
  assert.equal(engine.undo(), true);
  assert.equal(engine.annotations.length, 0);
  assert.equal(engine.redo(), true);
  assert.equal(engine.getAnnotation('bag-poly').classId, classId);

  engine.deleteObject(object.id, null);
  assert.equal(engine.getAnnotation('bag-poly').objectId, null);
  assert.equal(engine.undo(), true);
  assert.equal(engine.getObject(object.id).name, 'Bag 1');
  assert.equal(engine.getAnnotation('bag-poly').objectId, 'bag-1');

  engine.deleteClass(classId, 0);
  assert.equal(engine.getClass(classId), null);
  assert.equal(engine.getAnnotation('bag-poly').classId, 0);
  assert.equal(engine.undo(), true);
  assert.equal(engine.getClass(classId).name, 'Bag');
  assert.equal(engine.getAnnotation('bag-poly').classId, classId);
  assert.equal(engine.getAnnotation('bag-poly').objectId, 'bag-1');

  engine.setClassRole(classId, 'subject');
  assert.equal(engine.getClass(classId).role, 'subject');
  engine.undo();
  assert.equal(engine.getClass(classId).role, 'context');

  engine.setEnabled('bag-poly', false);
  engine.undo();
  assert.equal(engine.getAnnotation('bag-poly').enabled, true);
  assert.equal(engine.canRedo(), true);

  engine.addPolygon(rect(0.5, 0.5, 0.7, 0.7), { classId: 4, id: 'other' });
  assert.equal(engine.canRedo(), false, 'a new edit clears the redo stack');
  engine.undo();
  assert.equal(engine.getAnnotation('other'), null);
  assert.equal(engine.canRedo(), true);
});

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
