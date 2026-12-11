const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

export function advanceTimeline(time, delta, speed, end) {
  const next = time + Math.max(0, delta) * Math.max(0, speed);
  return { time: Math.min(next, end), ended: next >= end };
}

export function weatherAtTimeline(time, weather) {
  if (!weather) return {};
  let state = { ...(weather.initial || {}) };
  for (const transition of weather.transitions || []) {
    const start = Number(transition.time) || 0;
    const duration = Math.max(0, Number(transition.duration) || 0);
    if (time < start) break;
    const target = transition.target || {};
    if (duration === 0 || time >= start + duration) {
      state = { ...state, ...target };
      continue;
    }
    const t = clamp((time - start) / duration, 0, 1);
    for (const [key, value] of Object.entries(target)) {
      const before = Number(state[key] ?? 0);
      state[key] = typeof value === "number" ? before + (value - before) * t : value;
    }
    break;
  }
  return state;
}

export function rippleStrengthAt(time, weather, enabled = true) {
  return enabled ? clamp(Number(weatherAtTimeline(time, weather).rain) || 0, 0, 1) : 0;
}

// C++ WeatherTimeline::SnowAccumulationAt の時刻依存応答を移植。
export function snowAccumulationAt(time, weather, accumulationSeconds = 12, meltSeconds = 45) {
  if (!Number.isFinite(time) || time <= 0 || !Number.isFinite(accumulationSeconds) ||
      !Number.isFinite(meltSeconds) || accumulationSeconds <= 0 || meltSeconds <= 0) return 0;
  const edges = [0, time];
  for (const transition of weather?.transitions || []) {
    const start = Number(transition.time) || 0;
    const end = start + Math.max(0, Number(transition.duration) || 0);
    if (start > 0 && start < time) edges.push(start);
    if (end > 0 && end < time) edges.push(end);
  }
  edges.sort((a, b) => a - b);
  let accumulation = 0;
  for (let index = 0; index < edges.length - 1; index += 1) {
    const start = edges[index];
    const end = edges[index + 1];
    const duration = end - start;
    if (duration <= 0) continue;
    const snow0 = clamp(Number(weatherAtTimeline(start, weather).snow) || 0, 0, 1);
    const leftLimit = end - Math.max(Number.EPSILON * Math.abs(end), 1e-10);
    const snow1 = clamp(Number(weatherAtTimeline(leftLimit, weather).snow) || 0, 0, 1);
    const exposure = 0.5 * (snow0 + snow1) * duration;
    if (exposure > 0) accumulation = 1 - (1 - accumulation) * Math.exp(-exposure / accumulationSeconds);
    else accumulation *= Math.exp(-duration / meltSeconds);
  }
  return clamp(accumulation, 0, 1);
}

function isSheltered(x, z, shelters) {
  return shelters.some((shelter) => {
    const [minX, , minZ] = shelter.min || [];
    const [maxX, , maxZ] = shelter.max || [];
    return Number.isFinite(minX) && Number.isFinite(minZ) && Number.isFinite(maxX) && Number.isFinite(maxZ) &&
      x >= minX && x <= maxX && z >= minZ && z <= maxZ;
  });
}

export function waterRippleSites(waters, shelters = [], spacing = 0.65) {
  if (!Number.isFinite(spacing) || spacing <= 0) return [];
  const sites = [];
  for (const water of waters || []) {
    const minX = Number(water.min_x), maxX = Number(water.max_x);
    const minZ = Number(water.min_z), maxZ = Number(water.max_z);
    const y = Number(water.y) || 0;
    if (![minX, maxX, minZ, maxZ].every(Number.isFinite) || minX >= maxX || minZ >= maxZ) continue;
    for (let x = minX + spacing / 2; x < maxX; x += spacing) {
      for (let z = minZ + spacing / 2; z < maxZ; z += spacing) {
        if (!isSheltered(x, z, shelters)) sites.push({ x, y, z });
      }
    }
  }
  return sites;
}

export function groundSnowSites(grounds, spacing = 0.45) {
  if (!Number.isFinite(spacing) || spacing <= 0) return [];
  const sites = [];
  for (const ground of grounds || []) {
    const minX = Number(ground.min_x), maxX = Number(ground.max_x);
    const minZ = Number(ground.min_z), maxZ = Number(ground.max_z);
    if (![minX, maxX, minZ, maxZ].every(Number.isFinite) || minX >= maxX || minZ >= maxZ) continue;
    for (let x = minX + spacing / 2; x < maxX; x += spacing) {
      for (let z = minZ + spacing / 2; z < maxZ; z += spacing) sites.push({ x, z });
    }
  }
  return sites;
}
