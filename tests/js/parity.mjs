import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const context = { console, Math, JSON, Object, Number, Array, Set, globalThis: null };
context.globalThis = context;
vm.createContext(context);
for (const file of ["dashboard/static/config.js", "dashboard/static/js/logic.js", "dashboard/static/js/world.js"]) {
  vm.runInContext(fs.readFileSync(path.join(root, file), "utf8"), context, { filename: file });
}
const { RobotLogic, RobotWorld } = context;
const golden = JSON.parse(fs.readFileSync(path.join(root, "tests/vectors/golden.json"), "utf8"));

function near(actual, expected, where) {
  if (typeof expected === "number") {
    if (typeof actual !== "number" || Math.abs(actual - expected) > 1e-6) {
      throw new Error(`${where}: ${actual} != ${expected}`);
    }
    return;
  }
  if (Array.isArray(expected)) {
    if (!Array.isArray(actual) || actual.length !== expected.length) throw new Error(`${where}: length`);
    expected.forEach((item, index) => near(actual[index], item, `${where}[${index}]`));
    return;
  }
  if (expected && typeof expected === "object") {
    for (const key of Object.keys(expected)) near(actual ? actual[key] : undefined, expected[key], `${where}.${key}`);
    return;
  }
  if (actual !== expected) throw new Error(`${where}: ${JSON.stringify(actual)} != ${JSON.stringify(expected)}`);
}

let worlds = 0;
for (const item of golden.cases) {
  if (item.fn === "decide") {
    const [command, ctx] = RobotLogic.decide(item.inputs, item.ctx);
    near(command.v, item.command.v, "decide.v");
    near(command.e, item.command.e, "decide.e");
    near(command.spin, item.command.spin, "decide.spin");
    near(command.reason, item.command.reason, "decide.reason");
    near(command.safety_flag, item.command.safety_flag, "decide.flag");
    near(command.armed, item.command.armed, "decide.armed");
    near(command.mode, item.command.mode, "decide.mode");
    near(ctx, item.ctx_out, "decide.ctx");
  } else if (item.fn === "advance") {
    const [mission, events] = RobotLogic.advance(item.mission, item.snap, item.dt_ms, item.now_ms, item.cfg);
    near(events, item.events, "advance.events");
    near(mission, item.mission_out, "advance.mission");
  } else if (item.fn === "make_mission") {
    near(RobotLogic.makeMission(item.type, item.markers, 0, null, null, "mk", item.cfg, item.loop), item.mission, "make_mission." + item.type);
  } else if (item.fn === "motion") {
    const wheels = RobotLogic.wheelSpeeds(item.v, item.e, item.spin, item.cfg);
    const pose = RobotLogic.integrateCm({ x: 10, y: 20, theta: 0.2 }, item.v, item.e, item.spin, 0.1, item.cfg);
    near(wheels, item.wheels, "wheels");
    near(pose, item.pose, "pose");
  } else if (item.fn === "score") {
    near(RobotLogic.zoneScore(item.edge, item.yolo, item.edge_w), item.score, "score");
  } else if (item.fn === "world") {
    const scenario = JSON.parse(fs.readFileSync(path.join(root, "sim/scenarios/factory.json"), "utf8"));
    scenario.robot = RobotWorld.resolveStart(scenario);
    const mission = RobotLogic.makeMission("delivery", [1], 0, null, null, "simvec");
    let state = RobotWorld.initialState(scenario, mission);
    item.steps.forEach((expected, index) => {
      state = RobotWorld.step(state, scenario);
      near(state.pose.x, expected.x, `world[${index}].x`);
      near(state.pose.y, expected.y, `world[${index}].y`);
      near(state.pose.theta, expected.theta, `world[${index}].theta`);
      near(state.last_reason, expected.reason, `world[${index}].reason`);
      near(state.mission.phase, expected.phase, `world[${index}].phase`);
    });
    worlds += 1;
  }
}
if (!worlds) throw new Error("no world case");
console.log(`parity ok (${golden.cases.length} cases)`);
