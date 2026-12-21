const test = require("node:test");
const assert = require("node:assert/strict");
const {randomUUID} = require("node:crypto");
const {spawn} = require("node:child_process");
const {once} = require("node:events");
const {mkdtempSync, rmSync} = require("node:fs");
const {tmpdir} = require("node:os");
const path = require("node:path");
const net = require("node:net");
const mongoose = require("mongoose");

test("two signed-in devices share memory, other accounts and guests cannot inherit it", async t => {
  const temp = mkdtempSync(path.join(tmpdir(), "hirva-memory-"));
  const db = "hirva_test_" + randomUUID();
  const reservation = net.createServer().listen(0, "127.0.0.1");
  await once(reservation, "listening");
  const port = reservation.address().port;
  await new Promise(resolve => reservation.close(resolve));
  process.env.HIRVAGAAR_AI_PORT = String(port);
  process.env.HIRVAGAAR_WORKER_KEY = randomUUID();
  const worker = spawn("python3", ["-B", "-u", "server.py"], {
    env: {...process.env, HIRVAGAAR_MEMORY_DB:path.join(temp,"memory.db"), HIRVAGAAR_EMBED_MODEL:""},
    stdio: ["ignore", "pipe", "inherit"],
  });
  let server;
  t.after(async () => {
    server?.close();
    if (worker.exitCode === null) {
      worker.kill();
      await once(worker, "close");
    }
    if (mongoose.connection.name === db) await mongoose.connection.dropDatabase();
    await mongoose.disconnect();
    rmSync(temp, {recursive:true, force:true});
  });
  await once(worker.stdout,"data", {signal:AbortSignal.timeout(15000)});
  await mongoose.connect("mongodb://127.0.0.1:" + (process.env.HIRVAGAAR_TEST_PORT || 27017) + "/" + db);
  server = require("../app").listen(0,"127.0.0.1");
  await once(server,"listening");
  const origin = "http://127.0.0.1:" + server.address().port;
  const original = global.fetch;
  t.mock.method(global, "fetch", (url, opts) => {
    if (url instanceof URL) return Response.json({features:[{properties:{name:"Pune",countrycode:"IN",type:"city"},geometry:{coordinates:[73,18]}}]});
    return original(url,opts);
  });
  const post = (url,body,cookie="") => fetch(url,{method:"POST",redirect:"manual",headers:{cookie,"content-type":"application/json"},body:JSON.stringify(body)});
  async function login(email, signup) {
    const res = await post(origin+"/account/"+(signup?"signup":"login"), {name:"Tester",email,password:"test-password-123",address:"Test Street",location:"Pune"});
    assert.equal(res.status,303);
    return res.headers.get("set-cookie").split(";")[0];
  }
  async function query(cookie,question,endpoint="/api/chat") {
    const res = await post(origin+endpoint,{question,session_id:"spoofed"},cookie);
    assert.equal(res.status,200);
    const data = await res.json();
    assert.equal(data.trace,undefined);
    assert.equal(data.memory?.session_id,undefined);
    return data;
  }
  const a = await login("test@example.test",true);
  await query(a,"Tomato");
  const b = await login("test@example.test",false);
  assert.equal((await query(b,"What about its soil?")).plant_card.name,"Tomato");
  assert.equal((await query(a,"What about its sunlight?")).memory.turn,3);
  const other = await login("other@example.test",true);
  for (const cookie of [other,""]) {
    assert.equal((await query(cookie,"What about its soil?","/api/cards")).plant_card,null);
  }
  assert.equal((await post("http://127.0.0.1:"+port+"/api/chat",{question:"Tomato"})).status,403);
  await post(origin+"/account/logout",{},b);
  assert.equal((await query(b,"What about its soil?","/api/cards")).plant_card,null);
  assert.equal((await query(a,"What about its soil?")).memory.turn,4);
  const c = await login("test@example.test",false);
  const changed = await post(origin+"/account/profile",{name:"Tester",current:"test-password-123",password:"updated-password-456"},a);
  assert.equal(changed.status,303);
  assert.equal((await query(c,"What about its soil?","/api/cards")).plant_card,null);
});
