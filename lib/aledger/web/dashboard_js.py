"""web.dashboard_js — vanilla JS for dashboard edit features.

Calls /api/entry* (add/edit/tag/undo), /api/recategorize
(dry-run preview, then explicit confirm), /api/categories/
rename and /api/calendar (prev/next month). No CDN, no
external URLs; cookie auth rides along same-origin. DOM is
built with textContent/createElement only — never innerHTML
with data — so journal descriptions cannot inject markup.
Server errors (incl. viewer 403) land in #edit-status.
"""
from __future__ import annotations

__all__ = ["EDIT_JS"]

EDIT_JS = r"""
var statusEl=document.getElementById("edit-status");
function orgId(){
var q=new URLSearchParams(location.search).get("organization");
if(q){return q}
var s=document.getElementById("org-switcher");
return s?s.value:""}
function showStatus(msg){statusEl.textContent=msg}
function api(method,path,body){
var opts={method:method,headers:{"Content-Type":"application/json"}};
if(body!==undefined){opts.body=JSON.stringify(body)}
return fetch(path,opts).then(function(r){
return r.json().catch(function(){return{}}).then(function(data){
if(!r.ok){throw new Error(data.error||("request failed: "+r.status))}
return data})})}
function mutate(method,path,body){
showStatus("Working...");
return api(method,path,body).then(function(){
showStatus("Saved. Reloading...");location.reload()
}).catch(function(e){showStatus(e.message)})}
document.getElementById("add-entry-form")
.addEventListener("submit",function(ev){
ev.preventDefault();
var f=ev.target,body={organization:orgId(),
description:f.description.value.trim(),
account:f.account.value.trim(),amount:f.amount.value.trim()};
if(f.date.value){body.date=f.date.value}
if(f.tag.value.trim()){body.tags=[f.tag.value.trim()]}
mutate("POST","/api/entry",body)});
document.getElementById("rename-category-form")
.addEventListener("submit",function(ev){
ev.preventDefault();
var f=ev.target;
mutate("POST","/api/categories/rename",{organization:orgId(),
old:f.old.value.trim(),new:f.new.value.trim()})});
var recatConfirm=document.getElementById("recategorize-confirm");
function recatAll(){
return document.getElementById("recategorize-all").checked}
document.getElementById("recategorize-preview")
.addEventListener("click",function(){
showStatus("Previewing...");
api("POST","/api/recategorize",{organization:orgId(),
dry_run:true,all:recatAll()}).then(function(data){
var box=document.getElementById("recategorize-result");
box.replaceChildren();
var head=document.createElement("p");
head.textContent="Dry run: "+data.changed+" of "+data.scanned+
" transaction(s) would change.";
box.appendChild(head);
var list=document.createElement("ul");
data.changes.forEach(function(c){
var li=document.createElement("li");
li.textContent=c.date+"  "+c.old_account+" -> "+c.new_account+
" ("+c.source+")";
list.appendChild(li)});
box.appendChild(list);
recatConfirm.disabled=!data.changed;
showStatus(data.changed?"Review, then confirm to apply.":
"Nothing to recategorize.")
}).catch(function(e){showStatus(e.message)})});
recatConfirm.addEventListener("click",function(){
mutate("POST","/api/recategorize",{organization:orgId(),
dry_run:false,confirm:true,all:recatAll()})});
document.querySelectorAll(".txn-actions").forEach(function(span){
span.addEventListener("click",function(ev){
var action=ev.target.getAttribute("data-action");
if(!action){return}
var index=span.getAttribute("data-index");
if(action==="undo"){
mutate("POST","/api/entry/undo",{organization:orgId()});return}
if(action==="tag"){
var tag=prompt("Tag to add (prefix - to remove):");
if(!tag){return}
var remove=tag.charAt(0)==="-";
mutate("POST","/api/entry/"+index+"/tags",{organization:orgId(),
tag:remove?tag.slice(1):tag,action:remove?"remove":"add"});return}
var desc=prompt("Description:",span.getAttribute("data-description"));
if(desc===null){return}
var acct=prompt("Account:",span.getAttribute("data-account"));
if(acct===null){return}
var amt=prompt("Amount:",span.getAttribute("data-amount"));
if(amt===null){return}
var day=prompt("Date (YYYY-MM-DD):",span.getAttribute("data-date"));
if(day===null){return}
var body={organization:orgId()};
if(desc.trim()){body.description=desc.trim()}
if(acct.trim()){body.account=acct.trim()}
if(amt.trim()){body.amount=amt.trim()}
if(day.trim()){body.date=day.trim()}
mutate("PATCH","/api/entry/"+index,body)})});
var calSection=document.getElementById("calendar");
var calMonth=calSection.getAttribute("data-month");
function shiftMonth(key,delta){
var y=parseInt(key.slice(0,4),10),m=parseInt(key.slice(5,7),10)+delta;
while(m<1){m+=12;y-=1}
while(m>12){m-=12;y+=1}
return y+"-"+(m<10?"0":"")+m}
function renderCalendar(data){
calMonth=data.month;
calSection.setAttribute("data-month",data.month);
var names=["January","February","March","April","May","June","July",
"August","September","October","November","December"];
document.getElementById("calendar-title").textContent=
names[parseInt(data.month.slice(5,7),10)-1]+" "+data.month.slice(0,4);
var body=document.getElementById("calendar-body");
body.replaceChildren();
var first=new Date(Date.UTC(parseInt(data.month.slice(0,4),10),
parseInt(data.month.slice(5,7),10)-1,1));
var lead=(first.getUTCDay()+6)%7,cells=[];
for(var i=0;i<lead;i++){cells.push(null)}
data.days.forEach(function(d){cells.push(d)});
while(cells.length%7){cells.push(null)}
for(var w=0;w<cells.length;w+=7){
var tr=document.createElement("tr");
cells.slice(w,w+7).forEach(function(d){
var td=document.createElement("td");
if(d){
var day=document.createElement("span");
day.className="day";
day.textContent=String(parseInt(d.date.slice(8,10),10));
td.appendChild(day);
Object.keys(d.totals).sort().forEach(function(k){
var t=document.createElement("span");
t.className="total";t.textContent=d.totals[k]+" "+k;
td.appendChild(t)});
if(d.count){
var c=document.createElement("span");
c.className="count";c.textContent=d.count+" txn";
td.appendChild(c);
td.style.cursor="pointer";
td.addEventListener("click",function(){
var box=document.getElementById("calendar-day");
box.replaceChildren();
var head=document.createElement("h3");
head.textContent=d.date;box.appendChild(head);
var list=document.createElement("ul");
d.transactions.forEach(function(txn){
var li=document.createElement("li");
li.textContent=txn.description;
list.appendChild(li)});
box.appendChild(list)})}}
tr.appendChild(td)});
body.appendChild(tr)}}
function loadCalendar(month){
api("GET","/api/calendar?month="+encodeURIComponent(month)+
"&organization="+encodeURIComponent(orgId()))
.then(renderCalendar)
.catch(function(e){showStatus(e.message)})}
document.getElementById("calendar-prev")
.addEventListener("click",function(){
loadCalendar(shiftMonth(calMonth,-1))});
document.getElementById("calendar-next")
.addEventListener("click",function(){
loadCalendar(shiftMonth(calMonth,1))});
loadCalendar(calMonth);
"""
