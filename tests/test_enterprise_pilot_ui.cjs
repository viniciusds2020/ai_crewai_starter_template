const {test}=require("node:test"),assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs");
const ctx=vm.createContext({});vm.runInContext(fs.readFileSync("crewai_starter/portal/enterprise-pilot.js","utf8"),ctx);
test("pilot attestations require actual checked controls",()=>{
  const data=ctx.pilotAttestations([["contract",null,{checked:true}],["restore",null,{checked:false}],["provider",null,{checked:"true"}]]);
  assert.equal(JSON.stringify(data),JSON.stringify({contract:true,restore:false,provider:false}));
});
