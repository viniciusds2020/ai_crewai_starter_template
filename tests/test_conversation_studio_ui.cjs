// Render the actual portal view in an inert DOM. No network, no model.
const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");
class Node {
  constructor(tag=""){this.tag=tag;this.value="";this.children=[];this.dataset={};this.listeners={};}
  append(...children){this.children.push(...children);}
  replaceChildren(...children){this.children=children;}
  addEventListener(type,fn){this.listeners[type]=fn;}
  setAttribute(){}
  get textContent(){return this._text||this.children.map(c=>c instanceof Node?c.textContent:String(c)).join(" ");}
  set textContent(v){this._text=v;this.children=[];}
}
function fixture(data){
  const nodes=new Map();
  const document={getElementById(id){if(!nodes.has(id))nodes.set(id,new Node(id));return nodes.get(id);},
    createElement(tag){return new Node(tag);},createTextNode(value){const n=new Node("#text");n.textContent=value;return n;}};
  const context=vm.createContext({Node,document,window:{addEventListener(){}},crypto:{getRandomValues(a){a.fill(1);return a;}},data});
  for(const name of ["portal.js","workflow-designer.js","conversation-studio.js"])
    vm.runInContext(fs.readFileSync(path.join(__dirname,"../crewai_starter/portal/",name),"utf8"),context);
  vm.runInContext("session={identity:{capabilities:['automation']},conversationStudio:true}; api=async()=>data;",context);
  return {context,view:document.getElementById("view")};
}
function draft(status="draft"){
  return {conversation_id:"a".repeat(32),revision:3,status,can_plan:false,planning_job:null,
    state:{description:"<img src=x onerror=alert(1)>",intent:{title:"Triagem",rule:"document_intake",agent_template:null,objective:null,notes:[],blockers:[]},confirmed:status==="ready"?["inputs","outputs","exceptions","constraints"]:[]},
    questions:status==="ready"?[]:[{checkpoint:"inputs",text:"Confirme os registros."}],
    history:[{action:"create",revision:1,message:"<img src=x onerror=alert(1)>",title:"Triagem",blockers:[]}],diff:[]};
}
test("conversation renders literal text, checkpoint and no model button without permission",async()=>{
  const {context,view}=fixture(draft());
  await vm.runInContext("conversationDetail(data)",context);
  assert.match(view.textContent,/Confirme os registros/);
  assert.match(view.textContent,/Confirmar requisito/);
  assert.match(view.textContent,/<img src=x onerror=alert\(1\)>/);
  assert.doesNotMatch(view.textContent,/Configurar dados e abrir editor|Planejar esta revisão/);
});
test("only ready revisions expose compilation and the page is feature-gated",async()=>{
  const {context,view}=fixture(draft("ready"));
  await vm.runInContext("conversationDetail(data)",context);
  assert.match(view.textContent,/Configurar dados e abrir editor/);
  assert.equal(vm.runInContext("pageEnabled(pages.find(p=>p[0]==='conversation'))",context),true);
  vm.runInContext("session.conversationStudio=false",context);
  assert.equal(vm.runInContext("pageEnabled(pages.find(p=>p[0]==='conversation'))",context),false);
});
