// Exercise the actual V5 portal views with an inert DOM and synthetic responses.
const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");

class Node {
  constructor(tag="",value=""){this.tag=tag;this.value=value;this.children=[];this.dataset={};this.listeners={};}
  append(...children){this.children.push(...children);}
  replaceChildren(...children){this.children=children;}
  addEventListener(type,fn){this.listeners[type]=fn;}
  setAttribute(){}
  get textContent(){return this._text||this.children.map(c=>c instanceof Node?c.textContent:String(c)).join(" ");}
  set textContent(value){this._text=value;this.children=[];}
}
function fixture(data,caps=["saas_usage"]){
  const nodes=new Map();
  const document={getElementById(id){if(!nodes.has(id))nodes.set(id,new Node(id));return nodes.get(id);},
    createElement(tag){return new Node(tag);},createTextNode(value){const n=new Node("#text");n.textContent=value;return n;}};
  const context=vm.createContext({Node,document,window:{addEventListener(){}},fetch:async()=>({ok:false}),data,caps});
  vm.runInContext(fs.readFileSync(path.join(__dirname,"../crewai_starter/portal/portal.js"),"utf8")+
    "\nsession={identity:{capabilities:caps},commandCenter:true}; api=async()=>data; globalThis.tested=views;globalThis.enabled=pageEnabled;globalThis.pagesList=pages;",context);
  return {context,view:document.getElementById("view"),tested:context.tested};
}

test("command dashboard safely renders unavailable sources and does not expose privileged links",async()=>{
  const data={plan_code:"starter",stage:"pilot",as_of_utc:"2026-12-22T12:00:00+00:00",commercial:{status:"no_cycle"},
    work:{status:"unavailable"},triggers:{status:"available"},slo:{status:"unavailable"},
    pilot:{checklist_complete:false,attestations:{contract_reviewed:false},missing_features:["billing"]},
    recommendations:[{code:"review_agent_outputs",priority:"medium",count:2},{code:"verify_state",priority:"high",count:null}]};
  const {view,tested}=fixture(data);
  await tested.command();
  assert.match(view.textContent,/Não informado/);
  assert.match(view.textContent,/Verificar fonte de dados/);
  assert.match(view.textContent,/Revisar entregas de agentes/);
  assert.doesNotMatch(view.textContent,/Abrir/);
  assert.doesNotMatch(view.textContent,/NaN/);
});
test("catalog renders only server-returned capabilities and feature-gated pages",async()=>{
  const data={capabilities:[{code:"agents",configured:true,portal_page:"jobs"}],specialists:[]};
  const {view,tested,context}=fixture(data,["generate"]);
  await tested.capabilities();
  assert.match(view.textContent,/Agentes CrewAI/);
  assert.doesNotMatch(view.textContent,/Cobrança/);
  assert.match(view.textContent,/Abrir/);
  const command=context.pagesList.find(p=>p[0]==="command");
  assert.equal(context.enabled(command),false);
  vm.runInContext("session.commandCenter=false",context);
  assert.equal(context.enabled(context.pagesList.find(p=>p[0]==="capabilities")),false);
});
