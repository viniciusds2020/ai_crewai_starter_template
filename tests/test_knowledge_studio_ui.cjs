const {test}=require("node:test"),assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs"),path=require("node:path");
const context=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../crewai_starter/portal/knowledge-studio.js"),"utf8")+"\nglobalThis.evalRequest=ksEvaluation;",context);
const f=context.evalRequest;
test("knowledge lab creates bounded native query payload with explicit evaluation labels",()=>{
 const r=f(" E104 ","technical","search",4,["local/demo.md"]);
 assert.equal(r.topic,"E104");assert.equal(r.profile,"technical");assert.equal(r.limit,4);
 assert.deepEqual(Array.from(r.expected_documents),["local/demo.md"]);
 assert.equal(f("summary","","summary",20,[]).profile,null);
});
test("rejects invalid limits, profiles, strategies and duplicate expected resources",()=>{
 assert.throws(()=>f("q","","search",6,[]),/Quantidade/);
 assert.throws(()=>f("q","bad","search",4,[]),/inválido/);
 assert.throws(()=>f("q","","unknown",4,[]),/inválido/);
 assert.throws(()=>f("q","","summary",21,[]),/Quantidade/);
 assert.throws(()=>f("q","","search",4,["a","a"]),/distintos/);
});
