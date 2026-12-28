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
function fixture(){
  const nodes=new Map(),document={getElementById(id){if(!nodes.has(id))nodes.set(id,new Node(id));return nodes.get(id);},
    createElement(tag){return new Node(tag);},createTextNode(v){const n=new Node("#text");n.textContent=v;return n;}};
  const data={connectors:[{target:{alias:"slack",kind:"slack_webhook",slack_channel_label:"<img src=x>"},fields:["body"],result_schema:{delivered:"boolean"},effect:"external_write"}]};
  const context=vm.createContext({Node,document,window:{addEventListener(){}},data,crypto:{getRandomValues(a){a.fill(1);return a;}}});
  for(const name of ["portal.js","integration-studio.js"])vm.runInContext(fs.readFileSync(path.join(__dirname,"../crewai_starter/portal/",name),"utf8"),context);
  vm.runInContext("session={identity:{capabilities:['integration_request']},integrationStudio:true}; api=async path=>path.endsWith('catalog')?data:{mappings:[]};",context);
  return {context,view:document.getElementById("view")};
}
test("catalog shows only authorized destinations and literal labels",async()=>{
  const {context,view}=fixture();
  await vm.runInContext("integrationStudio()",context);
  assert.match(view.textContent,/Slack/);
  assert.match(view.textContent,/<img src=x>/);
  assert.doesNotMatch(view.textContent,/HubSpot|Odoo/);
  assert.equal(vm.runInContext("pageEnabled(pages.find(p=>p[0]==='integrationStudio'))",context),true);
  vm.runInContext("session.integrationStudio=false",context);
  assert.equal(vm.runInContext("pageEnabled(pages.find(p=>p[0]==='integrationStudio'))",context),false);
});
test("dry-run presents explicit request for review, not an execution action",()=>{
  const {context,view}=fixture();
  vm.runInContext("integrationDryRun({execution:'not_started',external_calls:0,payload:{body:'Test'}},{body:'Test'},{},data.connectors)",context);
  assert.match(view.textContent,/Solicitar revisão independente/);
  assert.match(view.textContent,/not_started/);
  assert.doesNotMatch(view.textContent,/Executar agora/);
});
