import test from "node:test";
import assert from "node:assert/strict";
import { advanceTimeline, groundSnowSites, rippleStrengthAt, snowAccumulationAt, waterRippleSites } from "./weather-effects.mjs";

const snowWeather = {
  initial: { snow: 0 },
  transitions: [
    { time: 2, duration: 1, target: { snow: 1 } },
    { time: 3, duration: 0, target: { snow: 1 } },
    { time: 26, duration: 1, target: { snow: 0 } },
  ],
};

test("積雪は時刻から再計算され、止雪後も残ってから融ける", () => {
  const atSnowStart = snowAccumulationAt(2, snowWeather);
  const accumulated = snowAccumulationAt(26, snowWeather);
  const afterStop = snowAccumulationAt(36, snowWeather);
  const melting = snowAccumulationAt(72, snowWeather);

  assert.equal(atSnowStart, 0);
  assert.ok(accumulated > 0.8 && accumulated < 0.9);
  assert.ok(afterStop > 0.5 && afterStop < accumulated);
  assert.ok(melting > 0 && melting < afterStop);
  assert.equal(snowAccumulationAt(36, snowWeather), afterStop, "seek再現性");
});

test("波紋の配置は水面範囲に限り、屋根の投影範囲を除外する", () => {
  const waters = [{ min_x: -2.5, max_x: 2.5, min_z: -2.5, max_z: 2.5, y: -1 / 6 }];
  const openSites = waterRippleSites(waters, []);
  const shelteredSites = waterRippleSites(waters, [{ min: [-4, 0, -4], max: [4, 3, 4] }]);

  assert.ok(openSites.length > 0);
  assert.ok(openSites.every(({ x, z, y }) => x >= -2.5 && x <= 2.5 && z >= -2.5 && z <= 2.5 && y === -1 / 6));
  assert.equal(shelteredSites.length, 0);
});

test("再生はシーク範囲の終端で停止し、表示時刻が範囲を越えない", () => {
  assert.deepEqual(advanceTimeline(9.9, 0.2, 1, 10), { time: 10, ended: true });
  assert.deepEqual(advanceTimeline(5, 0.2, 1, 10), { time: 5.2, ended: false });
});

test("積雪サンプルはsidecarの地表範囲に限定される", () => {
  const sites = groundSnowSites([{ min_x: 0, max_x: 2, min_z: 1, max_z: 3, y: 0 }], 0.5);
  assert.ok(sites.length > 0);
  assert.ok(sites.every(({ x, z }) => x >= 0 && x <= 2 && z >= 1 && z <= 3));
});

test("水面波紋の強さは時刻ごとの雨量に追従し、個別OFFで消える", () => {
  const weather = {
    initial: { rain: 0.8 },
    transitions: [{ time: 4, duration: 2, target: { rain: 0 } }],
  };
  assert.equal(rippleStrengthAt(0, weather), 0.8);
  assert.equal(rippleStrengthAt(5, weather), 0.4);
  assert.equal(rippleStrengthAt(7, weather), 0);
  assert.equal(rippleStrengthAt(0, weather, false), 0);
});
