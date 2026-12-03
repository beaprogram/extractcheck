const $ = id => document.getElementById(id);
const labels={order_id:"Order ID",vendor:"Vendor",item:"Item",quantity:"Quantity",rate:"Unit rate",total:"Total amount"};
const invoiceLabels={...labels,item:"Line 1 item",quantity:"Line 1 quantity",rate:"Line 1 unit rate",line_total:"Line 1 amount",
  item_2:"Line 2 item",quantity_2:"Line 2 quantity",rate_2:"Line 2 unit rate",line_total_2:"Line 2 amount",
  freight:"Freight",total:"Document total"};
let record;

function message(text,error=false){$("message").textContent=text;$("message").className=error?"error":"";}
async function api(path, options){
  const result=await fetch(path,options);
  const data=await result.json();
  if(!result.ok) throw new Error(Array.isArray(data.detail)?data.detail.map(x=>x.msg??x).join(", "):data.detail??"Request failed");
  return data;
}
async function loadList(){
  const items=await api("/api/reviews");
  $("saved").replaceChildren(new Option("Select a review",""),...items.map(r=>new Option(r.id.slice(0,8)+" · "+r.state,r.id)));
  if(record)$("saved").value=record.id;
}
function source(field){
  const provenance=record.draft.fields[field];
  $("mark").hidden=!provenance;
  $("preview").src="/api/reviews/"+record.id+"/page/"+(provenance?.page??1);
  $("evidence").textContent=provenance? "Page "+provenance.page+" · "+provenance.source+" · Label score "+provenance.label_score:"Choose a field to see its source line.";
  if(provenance){
    const [x,y,x2,y2]=provenance.box;
    Object.assign($("mark").style,{left:100*x+"%",top:100*y+"%",width:100*(x2-x)+"%",height:100*(y2-y)+"%"});
  }
}
function draw(data){
  record=data;
  $("review").hidden=false;
  $("state").textContent=data.state==="pending"?"Review extracted fields":data.state==="approved"?"Approved fields":"Rejected review";
  const findings=data.draft.findings??data.draft.issues.map(message=>({message}));
  $("issues").replaceChildren(...findings.map(item=>{
    const li=document.createElement("li");
    const prefix={missing:"Missing",uncertain:"Confirm",validation:"Check"}[item.kind];
    li.textContent=prefix?prefix+" · "+item.message:item.message;
    if(item.field&&data.draft.fields[item.field]){
      const link=document.createElement("button");
      link.type="button";link.className="secondary";
      link.textContent="Show evidence";link.addEventListener("click",()=>source(item.field));li.append(" ",link);
    }
    return li;
  }));
  $("issues").hidden=!data.draft.issues.length || data.state!=="pending";
  const form=$("fields");form.replaceChildren();
  const titles=data.draft.document_type==="Shipping invoice"?invoiceLabels:labels;
  for(const field of data.draft.required_fields??Object.keys(labels)){
    const title=titles[field];
    const row=document.createElement("div");row.className="field";
    const label=document.createElement("label");label.textContent=title;
    const input=document.createElement("input");input.name=field;input.value=data.corrected?.[field]??data.draft.fields[field]?.value??"";input.readOnly=data.state!=="pending";label.append(input);
    const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent="Source";button.setAttribute("aria-label","Source for "+title);button.disabled=!data.draft.fields[field];button.addEventListener("click",()=>source(field));
    row.append(label,button);form.append(row);
  }
  $("reason").value=data.reason??"";$("reason").readOnly=data.state!=="pending";
  $("approve").disabled=$("reject").disabled=data.state!=="pending";
  $("export").hidden=data.state!=="approved";$("export").href="/api/reviews/"+data.id+"/export";
  $("audit").hidden=!data.audit.length;$("audit").querySelector("pre").textContent=JSON.stringify(data.audit,null,2);
  source();
}
async function action(fn){try{message("Working…");await fn();await loadList();message("");}catch(error){message(error.message,true);}}
$("upload").addEventListener("submit",event=>{event.preventDefault();action(async()=>draw(await api("/api/reviews",{method:"POST",headers:{"Content-Type":"application/pdf"},body:$("pdf").files[0]})));});
$("example").addEventListener("click",()=>action(async()=>draw(await api("/api/example",{method:"POST"}))));
$("saved").addEventListener("change",()=>{if($("saved").value)action(async()=>draw(await api("/api/reviews/"+$("saved").value)));});
for(const [id,decision] of [["approve","approved"],["reject","rejected"]])$(id).addEventListener("click",()=>action(async()=>{
  const entries=Object.fromEntries([...$("fields").querySelectorAll("input")].map(input=>[input.name,input.value]));
  draw(await api("/api/reviews/"+record.id+"/decision",{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({version:record.version,decision,fields:entries,reason:$("reason").value})}));
}));
loadList().catch(error=>message(error.message,true));
