// Tests for the actual Service Studio draft builder and existing graph validator.
const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");
let granted=true;
const workflows={document_intake:"Documentos",invoice_reconciliation:"Valores",lead_triage:"Leads"};
const templates={workforce_architecture:"Arquitetura",technical_runbook:"Manual técnico"};
const ctx=vm.createContext({allowed:()=>granted,workflows,templates});
for(const name of ["workflow.js","service-studio.js"]){
  vm.runInContext(fs.readFileSync(path.join(__dirname,"../crewai_starter/portal",name),"utf8"),ctx);
}
vm.runInContext("globalThis.tested={studioDraft,studioFilter,wfErrors};",ctx);
const {studioDraft,studioFilter,wfErrors}=ctx.tested;
const doc={batch:{workflow:"document_intake",records:[{record_id:"demo",category:"technical",metadata_complete:true}]}};
const invoice={batch:{workflow:"invoice_reconciliation",records:[{record_id:"nf-1",expected_cents:100,received_cents:99}],tolerance_cents:0}};
const kinds=d=>Array.from(d.steps,s=>s.kind);
test("deterministic service uses native forward graph and reviews exceptions without an agent",()=>{
  const d=studioDraft("automation","  Conciliação  ",invoice,"","",false);
  assert.equal(d.title,"Conciliação");
  assert.deepEqual(kinds(d),["automation","branch","approval","end"]);
  assert.equal(d.steps[1].if_true,"done");assert.equal(d.steps[1].if_false,"review");
  assert.deepEqual(Array.from(wfErrors(d)),[]);
  d.steps[0].automation.batch.records[0].expected_cents=22;
  assert.equal(invoice.batch.records[0].expected_cents,100);
});
test("specialist and hybrid queue agent only for all-ready records and both require approval",()=>{
  for(const [kind,batch] of [["agent",doc],["hybrid",invoice]]){
    const d=studioDraft(kind,"Arquitetura",batch,"workforce_architecture"," Tema autorizado ",true);
    assert.deepEqual(kinds(d),["automation","branch","agent","approval","end"]);
    assert.equal(d.steps[1].if_true,"agent");assert.equal(d.steps[1].if_false,"review");
    assert.equal(d.steps[2].next,"review");assert.equal(d.steps[2].job.topic,"Tema autorizado");
    assert.deepEqual(Array.from(wfErrors(d)),[]);
  }
});
test("rejects unsupported rules, unknown templates, missing topic and unavailable model permissions",()=>{
  assert.throws(()=>studioDraft("other","x",doc,"","",true),/Tipo/);
  assert.throws(()=>studioDraft("automation"," ",doc,"","",true),/nome/);
  assert.throws(()=>studioDraft("agent","x",invoice,"workforce_architecture","x",true),/triagem documental/);
  assert.throws(()=>studioDraft("hybrid","x",doc,"arbitrary","x",true),/perfil/);
  assert.throws(()=>studioDraft("hybrid","x",doc,"workforce_architecture"," ",true),/assunto/);
  assert.throws(()=>studioDraft("hybrid","x",doc,"workforce_architecture","x",false),/perfil/);
  granted=false;
  try{assert.throws(()=>studioDraft("hybrid","x",doc,"workforce_architecture","x",true),/perfil/);}finally{granted=true;}
});
test("preserves native validation of duplicate IDs and malformed amounts",()=>{
  const bad=JSON.parse(JSON.stringify(invoice));
  bad.batch.records.push({...bad.batch.records[0]});
  assert.throws(()=>studioDraft("automation","x",bad,"","",false),/duplicado/);
  bad.batch.records.pop();bad.batch.records[0].expected_cents=-1;
  assert.throws(()=>studioDraft("automation","x",bad,"","",false),/centavos/);
});
test("search is case insensitive and empty search preserves all visible workflows",()=>{
  const list=[{title:"Conciliação"},{title:"Arquitetura"}];
  assert.deepEqual(Array.from(studioFilter(list," ARQUITETURA ")),[list[1]]);
  assert.deepEqual(Array.from(studioFilter(list," ")),list);
  assert.deepEqual(Array.from(studioFilter(list,"missing")),[]);
});
