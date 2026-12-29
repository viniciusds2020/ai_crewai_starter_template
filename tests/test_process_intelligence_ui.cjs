const {test}=require("node:test"),assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs");
const ctx=vm.createContext({money:(x,c)=>c+" "+x});vm.runInContext(fs.readFileSync("crewai_starter/portal/process-intelligence.js","utf8"),ctx);
test("missing rates and latencies are not falsely zero",()=>{assert.equal(ctx.intelligenceRate(null),"Sem dados");assert.equal(ctx.intelligenceTime(null),"Sem dados");assert.equal(ctx.intelligenceRate(10000),"100%");});
test("partial known cost is labelled, not presented as total",()=>{assert.equal(ctx.intelligenceCost({known_jobs:0}),"Sem custo conhecido");assert.equal(ctx.intelligenceCost({known_jobs:1,known_estimated_micro_usd:125000,complete:false}),"USD 0.125 (parcial)");});
