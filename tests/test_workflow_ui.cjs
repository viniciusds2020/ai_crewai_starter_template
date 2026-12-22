// Browser-independent tests of the real editor graph logic (no network or npm dependencies).
const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../crewai_starter/portal/workflow.js"),"utf8");
let id=0,granted=true;
class Element{
  constructor(tag){this.tag=tag;this.attrs={};this.children=[];this.listeners={};this.textContent="";}
  setAttribute(k,v){this.attrs[k]=v;}
  append(...children){this.children.push(...children);}
  addEventListener(k,fn){this.listeners[k]=fn;}
}
const context=vm.createContext({
  uuid:()=>String(++id).padStart(32,"0").slice(-12)+String(id).padStart(20,"0"),
  allowed:()=>granted, workflows:{document_intake:"Triagem de documentos",invoice_reconciliation:"Conciliação",lead_triage:"Leads"},
  templates:{knowledge_briefing:"Briefing"},document:{createElementNS:(_,tag)=>new Element(tag)}
});
vm.runInContext(source+"\nglobalThis.tested={wfTemplate,wfErrors,wfGraph,wfTargets};",context);
const {wfTemplate,wfErrors,wfGraph}=context.tested;
const asArray=x=>Array.from(x);
test("both starter templates satisfy forward graph and reachable branches",()=>{
  assert.deepEqual(asArray(wfErrors(wfTemplate(false))),[]);
  assert.deepEqual(asArray(wfErrors(wfTemplate(true))),[]);
});
test("invalid backward connectors and unreachable nodes are rejected",()=>{
  const d=wfTemplate(true);
  d.steps[1].if_false=d.steps[0].id;
  const errors=asArray(wfErrors(d)).join(" ");
  assert.match(errors,/posterior/);
  assert.match(errors,/não alcançável/);
});
test("branch can only read automation guaranteed on all inbound paths",()=>{
  const d=wfTemplate(true);
  const a=d.steps[0],b=d.steps[1],h=d.steps[2],end=d.steps[3];
  const c={...a,id:"other",next:h.id};
  d.steps.splice(2,0,c);
  b.if_true=c.id;b.if_false=h.id;
  d.steps[d.steps.indexOf(h)]={kind:"branch",id:h.id,source:c.id,predicate:"all_ready",if_true:end.id,if_false:end.id};
  assert.match(asArray(wfErrors(d)).join(" "),/todos os caminhos/);
});
test("model permissions, topic and duplicate record detection",()=>{
  const d=wfTemplate(false);
  const a=d.steps[0],h=d.steps[1];
  a.automation.batch.records.push({...a.automation.batch.records[0]});
  d.steps.splice(1,0,{kind:"agent",id:"agent",job:{template:"knowledge_briefing",topic:""},next:h.id});
  a.next="agent";granted=false;
  const errors=asArray(wfErrors(d)).join(" ");
  granted=true;
  assert.match(errors,/perfil/);assert.match(errors,/assunto/);assert.match(errors,/duplicado/);
});
test("diagram renders two branch routes and selectable node controls",()=>{
  const d=wfTemplate(true);
  let selected;
  const graph=wfGraph(d.steps,d.steps[0].id,id=>selected=id);
  assert.equal(graph.tag,"svg");
  const nodes=graph.children.filter(n=>n.tag==="g");
  assert.equal(nodes.length,4);
  assert.equal(nodes[0].attrs["aria-pressed"],"true");
  assert.equal(graph.children.filter(n=>n.tag==="path").length,4);
  assert.deepEqual(graph.children.filter(n=>n.tag==="text").map(n=>n.textContent),["Sim","Não"]);
  nodes[1].listeners.click();
  assert.equal(selected,d.steps[1].id);
});
