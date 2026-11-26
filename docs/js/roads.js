// OpenStreetMap roads and railways (tools/export_roads.py): data checks, level choice and the edge fade. No THREE here,
// so node tests can import it; road-layer.js draws the lines.
export const ROAD_LAYERS = ['rail', 'secondary', 'primary', 'trunk', 'motorway'];   // drawing order: motorways on top
export const ROAD_FILES = {coarse: 'roads-coarse.json', medium: 'roads-medium.json', fine: 'roads-fine.json'};

export function validateRoads(data) {
  if (data?.schema_version !== 1 || !data.layers) throw new Error('Unsupported road data');
  let points = 0;
  for (const key of ROAD_LAYERS) {
    const lines = data.layers[key];
    if (!Array.isArray(lines)) throw new Error(`Missing ${key} roads`);
    for (const line of lines) {
      if (!Array.isArray(line) || line.length < 2) throw new Error('Invalid road line');
      points += line.length;
      for (const p of line) {
        if (!Array.isArray(p) || p.length !== 2 || !p.every(Number.isFinite) || Math.abs(p[0]) > 180 || Math.abs(p[1]) > 90) throw new Error('Invalid road coordinate');
      }
    }
  }
  for (const key of ['extent', 'primary_extent', 'secondary_extent']) {
    const box = data.source?.[key];
    if (box !== undefined && box !== null && !(Array.isArray(box) && box.length === 4 && box.every(Number.isFinite) && box[0] < box[1] && box[2] < box[3])) throw new Error(`Invalid road ${key}`);
  }
  if (points > 250000) throw new Error('Road dataset exceeds the rendering budget');
  return data;
}

// The exporter's simplification (0.02, 0.004 and 0.001 degrees) stays within about a pixel up to these world widths
// in pixels: fine roads only below about 1300 km altitude, where the view is a few hundred km across.
export const ROAD_LEVELS = [['coarse', 0], ['medium', 24000], ['fine', 96000]];
export function roadLevel(required, previous = 'coarse') {
  const rank = Object.fromEntries(ROAD_LEVELS.map(([k], i) => [k, i]));
  if (!Number.isFinite(required) || !(previous in rank)) return 'coarse';
  let target = 'coarse';
  for (const [k, min] of ROAD_LEVELS) if (required > min) target = k;
  // 12% hysteresis at each boundary, as for the borders and the imagery
  if (rank[target] > rank[previous] && required <= ROAD_LEVELS[rank[previous] + 1][1] * 1.12) return previous;
  if (rank[target] < rank[previous] && required >= ROAD_LEVELS[rank[previous]][1] * .88) return previous;
  return target;
}

// Each class fades out over the last degrees of the box it was exported for (source.extent, primary_extent,
// secondary_extent), so the data's edges do not show as straight cuts across the map.
export const ROAD_FADE = {motorway: ['extent', 2], trunk: ['extent', 2], rail: ['extent', 2], primary: ['primary_extent', 1.5], secondary: ['secondary_extent', 1]};
export const ROAD_CHUNK_DEG = {coarse: 15, medium: 8, fine: 4};   // finer levels in smaller cells, so roads out of view are not drawn
const DEG = 180 / Math.PI;
export function fadeAt(x, y, z, box, width) {
  const lon = Math.atan2(-z, x) * DEG, lat = Math.asin(Math.max(-1, Math.min(1, y / Math.hypot(x, y, z)))) * DEG;
  const t = Math.max(0, Math.min(1, Math.min(lon - box[0], box[1] - lon, lat - box[2], box[3] - lat) / width));
  return t * t * (3 - 2 * t);
}
// Splits segments (6 floats each, scene frame) into lon-lat cells, with each end point's fade as an RGB triple.
export function roadChunks(positions, box, width, cellDeg) {
  const cells = new Map();
  for (let i = 0; i < positions.length; i += 6) {
    const x = positions[i], y = positions[i + 1], z = positions[i + 2];
    const key = `${Math.floor((Math.atan2(-z, x) * DEG + 180) / cellDeg)}/${Math.floor((Math.asin(y / Math.hypot(x, y, z)) * DEG + 90) / cellDeg)}`;
    let cell = cells.get(key);
    if (!cell) cells.set(key, cell = {p: [], c: []});
    for (let j = 0; j < 6; j++) cell.p.push(positions[i + j]);
    const a = box ? fadeAt(x, y, z, box, width) : 1, b = box ? fadeAt(positions[i + 3], positions[i + 4], positions[i + 5], box, width) : 1;
    cell.c.push(a, a, a, b, b, b);
  }
  return [...cells.values()].map(({p, c}) => ({positions: new Float32Array(p), colors: new Float32Array(c)}));
}
