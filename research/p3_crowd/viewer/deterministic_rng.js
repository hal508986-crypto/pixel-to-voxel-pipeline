// P2.1 / P3 Cross-language Deterministic RNG & NPC Generator (PCG32 + Integer Weighted Choice)
// Bit-exact match with Python (scripts/core/deterministic_rng.py) and C++17 (runtime/include/deterministic_rng.hpp).

export const GENERATOR_VERSION = 'npc_gen_p2.1.0_pcg32';
export const DEFAULT_STREAM_ID = 0xDA3E39CB94B95BDBn;
export const SLOTS_ORDER = ['face', 'hair', 'upper', 'lower', 'feet', 'headwear', 'back'];
export const MAX_CONFLICT_ATTEMPTS = 20;

const MASK64 = 0xFFFFFFFFFFFFFFFFn;
const MASK32 = 0xFFFFFFFFn;
const PCG_MULT = 6364136223846793005n;

export class PCG32 {
  constructor(seed, streamId = DEFAULT_STREAM_ID) {
    this.state = 0n;
    this.inc = ((BigInt(streamId) << 1n) | 1n) & MASK64;
    this.nextU32();
    this.state = (this.state + (BigInt(seed) & MASK64)) & MASK64;
    this.nextU32();
  }

  nextU32() {
    const oldstate = this.state;
    this.state = (oldstate * PCG_MULT + this.inc) & MASK64;
    const xorshifted = Number((((oldstate >> 18n) ^ oldstate) >> 27n) & MASK32) >>> 0;
    const rot = Number((oldstate >> 59n) & 0x1Fn);
    return ((xorshifted >>> rot) | (xorshifted << ((-rot) & 31))) >>> 0;
  }

  nextBounded(bound) {
    const b = (bound >>> 0);
    if (b <= 1) return 0;
    const threshold = Number((0x100000000n - BigInt(b)) % BigInt(b)) >>> 0;
    while (true) {
      const r = this.nextU32();
      if (r >= threshold) return (r % b) >>> 0;
    }
  }
}

function toIntWeight(w) {
  if (Number.isInteger(w)) return Math.max(0, w);
  return Math.max(0, Math.round(Number(w) * 1000));
}

function asciiSort(a, b) {
  if (a < b) return -1;
  if (a > b) return 1;
  return 0;
}

export function weightedChoiceMap(rng, weightsMap) {
  const keys = Object.keys(weightsMap).sort(asciiSort);
  const weights = keys.map(k => toIntWeight(weightsMap[k]));
  let total = 0;
  for (const w of weights) total += w;
  if (total <= 0) return keys[0];
  const pick = rng.nextBounded(total);
  let acc = 0;
  for (let i = 0; i < keys.length; i++) {
    acc += weights[i];
    if (pick < acc) return keys[i];
  }
  return keys[keys.length - 1];
}

export function weightedChoiceList(rng, items) {
  const weights = items.map(it => toIntWeight(it.weight));
  let total = 0;
  for (const w of weights) total += w;
  if (total <= 0) return items[0];
  const pick = rng.nextBounded(total);
  let acc = 0;
  for (let i = 0; i < items.length; i++) {
    acc += weights[i];
    if (pick < acc) return items[i];
  }
  return items[items.length - 1];
}

export function buildIncompatibleMap(partsMetaListOrDict) {
  const imap = new Map();
  const addPair = (a, b) => {
    if (!imap.has(a)) imap.set(a, new Set());
    if (!imap.has(b)) imap.set(b, new Set());
    imap.get(a).add(b);
    imap.get(b).add(a);
  };
  const entries = Array.isArray(partsMetaListOrDict)
    ? partsMetaListOrDict
    : Object.values(partsMetaListOrDict || {});
  for (const m of entries) {
    const aid = m.asset_id;
    const incompat = (m.conflicts && m.conflicts.incompatible_assets) || m.incompatible_assets || [];
    for (const other of incompat) addPair(aid, other);
  }
  return imap;
}

export function hasIncompatibility(selected, incompatibleMap) {
  const chosen = Object.values(selected).filter(v => v !== null && v !== undefined);
  const chosenSet = new Set(chosen);
  for (const aid of chosen) {
    const bad = incompatibleMap.get(aid);
    if (!bad) continue;
    for (const other of bad) if (chosenSet.has(other)) return true;
  }
  return false;
}

export function generateNpcDeterministic(seed, jobId, profilesCfg, harmoniesCfg, incompatibleMap) {
  const rng = new PCG32(seed, DEFAULT_STREAM_ID);
  const chosenJob = (jobId !== null && jobId !== undefined && jobId !== '')
    ? jobId
    : weightedChoiceMap(rng, profilesCfg.population_weights);
  const profile = profilesCfg.profiles[chosenJob];

  let selectedParts = {};
  let conflictRetries = 0;
  let fallbackApplied = false;
  for (let attempt = 0; attempt < MAX_CONFLICT_ATTEMPTS; attempt++) {
    const cand = {};
    for (const slot of SLOTS_ORDER) {
      const choice = weightedChoiceMap(rng, profile.slots[slot]);
      cand[slot] = (choice === 'null') ? null : choice;
    }
    if (!hasIncompatibility(cand, incompatibleMap)) {
      selectedParts = cand;
      break;
    }
    conflictRetries++;
    if (attempt === MAX_CONFLICT_ATTEMPTS - 1) {
      fallbackApplied = true;
      cand.headwear = null;
      if (hasIncompatibility(cand, incompatibleMap)) cand.back = null;
      selectedParts = cand;
    }
  }

  const skin = weightedChoiceList(rng, harmoniesCfg.skin_tones);
  const hair = weightedChoiceList(rng, harmoniesCfg.hair_colors);
  const eye = weightedChoiceList(rng, harmoniesCfg.eye_colors);
  const harmonyId = weightedChoiceMap(rng, profile.harmonies);
  const harmony = harmoniesCfg.outfit_harmonies[harmonyId];
  const colors = {
    Skin: skin.hex,
    Hair: hair.hex,
    Eye: eye.hex,
    PrimaryCloth: harmony.PrimaryCloth,
    SecondaryCloth: harmony.SecondaryCloth,
    Accent: harmony.Accent,
    Leather: harmony.Leather,
    Metal: harmony.Metal,
  };
  return {
    npc_id: `npc_${String(seed).padStart(5, '0')}`,
    job_id: chosenJob,
    job_display_name: profile.display_name,
    seed: Number(seed),
    generator_version: GENERATOR_VERSION,
    harmony_id: harmonyId,
    conflict_retries: conflictRetries,
    fallback_applied: fallbackApplied,
    parts: selectedParts,
    colors,
  };
}
