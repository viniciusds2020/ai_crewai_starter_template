// Catalog filtering uses the actual portal function; no browser or network.
const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");
const context=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../crewai_starter/portal/marketplace.js"),"utf8")+"\nglobalThis.tested=marketFilter;",context);
const filter=context.tested;
const entries=[
  {slug:"juridico",title:"Triagem jurídica",summary:"Pesquisa de documentos",category:"legal"},
  {slug:"financeiro",title:"Conciliação",summary:"Valores de documentos",category:"finance"},
  {slug:"marketing",title:"Rascunhos",summary:"Conteúdo",category:"marketing"}
];
const ids=items=>Array.from(items,x=>x.slug);
test("category and textual search compose",()=>{
  assert.deepEqual(ids(filter(entries,"finance","DOCUMENTOS")),["financeiro"]);
  assert.deepEqual(ids(filter(entries,"","jurídico")),["juridico"]);
});
test("empty filters preserve server-authorized catalog; no fabricated matches",()=>{
  assert.deepEqual(ids(filter(entries,"","")),["juridico","financeiro","marketing"]);
  assert.deepEqual(ids(filter(entries,"legal","inexistente")),[]);
});
