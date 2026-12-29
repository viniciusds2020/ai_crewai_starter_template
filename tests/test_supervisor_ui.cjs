const {test}=require("node:test"),assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs");
const ctx=vm.createContext({});vm.runInContext(fs.readFileSync("crewai_starter/portal/supervisor.js","utf8"),ctx);
const member=(status,attempt=1)=>({job:{status},attempt});
const actions=(state,m)=>Array.from(ctx.supervisorActions(state,m));
test("only explicit limited retry and review actions",()=>{
  assert.deepEqual(actions("open",member("failed")),["retry"]);
  assert.deepEqual(actions("open",member("failed",2)),[]);
  assert.deepEqual(actions("open",member("review")),["approve","reject"]);
  assert.deepEqual(actions("pending_review",member("failed")),[]);
});
test("consolidation requires all three jobs terminal; no publish action",()=>{
  assert.equal(ctx.supervisorCanSubmit("open",[member("approved"),member("failed"),member("cancelled")]),true);
  assert.equal(ctx.supervisorCanSubmit("open",[member("approved"),member("review"),member("cancelled")]),false);
  assert.equal(ctx.supervisorCanSubmit("acknowledged",[member("approved"),member("approved"),member("approved")]),false);
});
