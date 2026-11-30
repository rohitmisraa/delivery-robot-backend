import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const context = { console, Math, JSON, Object, Number, Array, Set, globalThis: null };
context.globalThis = context;
vm.createContext(context);
for (const file of [
  "dashboard/static/config.js",
  "dashboard/static/js/logic.js",
  "dashboard/static/js/world.js",
  "dashboard/static/js/sim_viewmodel.js",
]) {
  vm.runInContext(fs.readFileSync(path.join(root, file), "utf8"), context, { filename: file });
}
const { RobotLogic, RobotWorld, RobotSimView: View } = context;
const cfg = context.SHARED_CONFIG;
const factory = JSON.parse(fs.readFileSync(path.join(root, "sim/scenarios/factory.json"), "utf8"));
const restaurant = JSON.parse(fs.readFileSync(path.join(root, "sim/scenarios/restaurant.json"), "utf8"));

let count = 0;
function test(name, fn) {
  fn();
  count += 1;
  console.log("ok  " + name);
}

function mission(type, markers) {
  return RobotLogic.makeMission(type, markers, 0, 1000, 0, "t");
}

test("delivery tray: loaded, unloading at the table, empty on the way home", () => {
  const m = mission("delivery", [4]);
  assert.equal(View.trayState(m).state, "loaded");
  m.index = 1;
  m.phase = "dwelling";
  m.dwell_left_ms = 500;
  const unloading = View.trayState(m);
  assert.equal(unloading.state, "unloading");
  assert.equal(unloading.level, 0.5);
  m.index = 2;
  m.phase = "returning";
  assert.equal(View.trayState(m).state, "empty");
});

test("transport tray: empty, loading, loaded, unloading, empty", () => {
  const m = mission("transport", [1, 2]);
  assert.equal(View.trayState(m).state, "empty");
  m.index = 1;
  m.phase = "awaiting_confirm";
  assert.equal(View.trayState(m).state, "loading");
  m.index = 2;
  m.phase = "moving";
  assert.equal(View.trayState(m).state, "loaded");
  m.index = 3;
  m.phase = "dwelling";
  m.dwell_left_ms = 1000;
  assert.equal(View.trayState(m).state, "unloading");
  m.index = 4;
  m.phase = "returning";
  assert.equal(View.trayState(m).state, "empty");
});

test("finished or missing mission has an empty tray; halted keeps the cargo", () => {
  assert.equal(View.trayState(null).state, "empty");
  const m = mission("delivery", [4]);
  m.phase = "done";
  assert.equal(View.trayState(m).state, "empty");
  m.phase = "halted";
  m.index = 0;
  assert.equal(View.trayState(m).state, "loaded");
});

test("goto and patrol never show cargo", () => {
  const m = mission("patrol", [1, 2]);
  assert.equal(View.trayState(m).cargo, false);
});

test("status line names the target and prefers E-STOP", () => {
  const m = mission("delivery", [4]);
  assert.equal(View.statusLine(m, restaurant).label, "Driving to Table 1");
  assert.equal(View.statusLine(m, restaurant, { estop: true }).tone, "danger");
  assert.equal(View.statusLine(null, restaurant).label, "Idle");
  m.phase = "searching";
  assert.equal(View.statusLine(m, restaurant).label, "Searching for Table 1");
});

test("zone colour runs from green to red", () => {
  const clear = View.zoneColor(0);
  const blocked = View.zoneColor(1);
  assert.ok(clear.g > clear.r);
  assert.ok(blocked.r > blocked.g);
  assert.ok(View.zoneColor(1).a > View.zoneColor(0).a);
});

test("cone sectors: left slice has the larger world angle and match sensed zones", () => {
  const pose = { x: 100, y: 300, theta: 0 };
  const sectors = View.coneSectors(pose, { zones: { L: 0.2, C: 0.5, R: 0.9 } }, cfg);
  assert.equal(sectors.map((s) => s.name).join(""), "LCR");
  assert.ok(sectors[0].a0 > sectors[1].a0 && sectors[1].a0 > sectors[2].a0);
  const fov = (cfg.FOV_DEG * Math.PI) / 180;
  assert.ok(Math.abs(sectors[0].a1 - fov / 2) < 1e-9);
  assert.ok(Math.abs(sectors[2].a0 + fov / 2) < 1e-9);
  assert.equal(sectors[2].score, 0.9);
});

test("a table on the left lights the L zone, not R", () => {
  const scene = { ...restaurant, actors: [], obstacles: [{ name: "block", kind: "table", x: 190, y: 330, w: 40, h: 40 }], walls: [] };
  const sensed = RobotWorld.sense({ x: 100, y: 300, theta: 0 }, scene, 0, cfg);
  assert.ok(sensed.scene.zones.L > sensed.scene.zones.R, JSON.stringify(sensed.scene.zones));
});

test("pose interpolation wraps the short way round", () => {
  const mid = View.lerpPose({ x: 0, y: 0, theta: 3.0 }, { x: 10, y: 20, theta: -3.0 }, 0.5);
  assert.equal(mid.x, 5);
  assert.equal(mid.y, 10);
  assert.ok(Math.abs(Math.abs(mid.theta) - Math.PI) < 0.2, String(mid.theta));
});

test("destinations and presets come from the scenario", () => {
  const list = View.destinations(restaurant, 0);
  assert.equal(list.length, 3);
  assert.equal(list.find((item) => item.id === 0).home, true);
  assert.equal(View.presetFor(restaurant).type, "delivery");
  assert.equal(View.presetFor(factory).markers.join(","), "1,2");
});

test("outcome verdicts follow the S1 and S2 rules", () => {
  const trips = [{ phase: "done" }, { phase: "done" }, { phase: "done" }];
  const pass = View.outcome({ trips, planned: 3, collisions: 0, table_hits: 0, estops: 0 }, factory);
  assert.equal(pass.verdict, "pass");
  const fail = View.outcome({ trips, planned: 3, collisions: 0, table_hits: 1, estops: 0 }, restaurant);
  assert.equal(fail.verdict, "fail");
  const running = View.outcome({ trips: trips.slice(0, 1), planned: 3, collisions: 0, table_hits: 0, estops: 0 }, factory);
  assert.equal(running.verdict, "running");
});

test("scenario files carry zones and decor and keep physics fields", () => {
  for (const scenario of [factory, restaurant]) {
    assert.ok(scenario.zones.length >= 2);
    assert.ok(scenario.decor.length >= 10);
    assert.ok(scenario.robot && scenario.markers.length >= 3 && scenario.actors.length === 2);
  }
});

console.log("viewmodel ok (" + count + " tests)");
