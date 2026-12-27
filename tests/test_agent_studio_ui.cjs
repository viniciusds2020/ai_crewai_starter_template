const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm"),fs=require("node:fs"),path=require("node:path");
const ctx=vm.createContext({templates:{workforce_architecture:"Architecture"},workflows:{document_intake:"Documents"},allowed:()=>true});
for(const file of ["workflow.js","service-studio.js","agent-studio.js"])
 vm.runInContext(fs.readFileSync(path.join(__dirname,"../crewai_starter/portal",file),"utf8"),ctx);
vm.runInContext("globalThis.tested={agentSpec,studioDraft};",ctx);
const {agentSpec,studioDraft}=ctx.tested;
const spec={title:" Agent ",template:"workforce_architecture",role:"Architect",goal:"Architecture",instructions:"List risks",expected_output:"Report"};
test("agent fields are literal, bounded, trimmed, and use native template",()=>{
 assert.equal(agentSpec(spec).title,"Agent");
 assert.throws(()=>agentSpec({...spec,instructions:"{topic}"}),/literal/);
 assert.throws(()=>agentSpec({...spec,role:""}),/literal/);
 assert.throws(()=>agentSpec({...spec,goal:"x".repeat(501)}),/literal/);
 assert.throws(()=>agentSpec({...spec,template:"untrusted"}),/nativo/);
});
test("service pins exact custom agent reference only on its agent step",()=>{
 const automation={batch:{workflow:"document_intake",records:[{record_id:"r",category:"technical",metadata_complete:true}]}};
 const ref={agent_id:"a".repeat(32),version:3};
 const draft=studioDraft("agent","Architecture",automation,"workforce_architecture","Topic",true,ref);
 const node=draft.steps.find(s=>s.kind==="agent");
 assert.deepEqual(JSON.parse(JSON.stringify(node.job.agent)),ref);
 const plain=studioDraft("automation","Automation",automation,"","",true,ref);
 assert.equal(plain.steps.some(s=>s.job),false);
});
