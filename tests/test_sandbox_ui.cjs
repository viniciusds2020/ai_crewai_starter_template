const {test}=require("node:test"),assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs");
const ctx=vm.createContext({});vm.runInContext(fs.readFileSync("crewai_starter/portal/sandbox.js","utf8"),ctx);
const steps=[{id:"a",kind:"automation"},{id:"b",kind:"approval"},{id:"end",kind:"end"}];
const values={name:"test",path:"a,b,end",status:"completed",fixtures:{a:"ready"},approvals:{b:"approve"},agents:{},counts:{a:["1","0","0"]}};
test("scenario editor sends explicit independent expectations",()=>{const data=JSON.parse(JSON.stringify(ctx.sandboxScenario(steps,values)));assert.deepEqual(data.expected_path,["a","b","end"]);assert.deepEqual(data.expected_results.a,{ready:1,review:0,blocked:0});assert.equal(data.approvals.b,"approve");});
test("reject missing expectations and invalid paths",()=>{assert.throws(()=>ctx.sandboxScenario(steps,{...values,path:"a,unknown"}));assert.throws(()=>ctx.sandboxScenario(steps,{...values,counts:{a:["","0","0"]}}));});
