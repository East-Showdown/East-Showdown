"use strict";
const {map,frames,tags}=JSON.parse(document.querySelector("#data").textContent);
const el=id=>document.getElementById(id);
const svg=el("map"), ns="http://www.w3.org/2000/svg";
const palette=["#ffb879","#79d1ee","#c8df75","#e9a7dc","#a39cff"];
const color=tag=>palette[tags.indexOf(tag)%palette.length];
function shape(tag,attrs,parent=svg){
  const n=document.createElementNS(ns,tag);
  for(const [k,v] of Object.entries(attrs)) n.setAttribute(k,v);
  parent.append(n);return n;
}
shape("image",{width:map.w,height:map.h,href:"data:image/png;base64,"+map.image});
for(const id of [5220,2604,10681,18153,18719,2217,4291,6609,11555,11649,18325,2946]){
  const p=map.loc[id],name=map.names[id];
  if(!p||!name)continue;
  shape("text",{x:p[0]+8,y:p[1]-8,fill:"#fff6db",stroke:"#34403b","stroke-width":4,
    "paint-order":"stroke","font-size":28,"pointer-events":"none"}).textContent=name;
}
const overlay=shape("g",{}), markers=shape("g",{});
let camera=[0,0,map.w,map.h], selected="", timer, drag;
const showCamera=()=>svg.setAttribute("viewBox",camera.join(" "));
showCamera();
function coords(e){
  return new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse());
}
svg.onwheel=e=>{
  e.preventDefault();
  const p=coords(e), ratio=Math.max(.035,Math.min(1.5,camera[2]/map.w*(e.deltaY>0?1.22:.82)))*map.w/camera[2];
  camera=[p.x+(camera[0]-p.x)*ratio,p.y+(camera[1]-p.y)*ratio,camera[2]*ratio,camera[3]*ratio];showCamera();
};
svg.onpointerdown=e=>{if(e.target.tagName!=="circle"){drag=coords(e);svg.setPointerCapture(e.pointerId);}};
svg.onpointermove=e=>{if(drag){const p=coords(e);camera[0]+=drag.x-p.x;camera[1]+=drag.y-p.y;showCamera();}};
svg.onpointerup=svg.onpointercancel=()=>drag=null;
el("fit").onclick=()=>{camera=[0,0,map.w,map.h];showCamera();};
el("country").add(new Option("Все",""));
for(const t of tags) el("country").add(new Option(t,t));
el("tick").max=frames.length-1;
const status=u=>u.retreat==="yes"?"Отход":u.battles?.length?"Бой":u.strategic_redeployment==="yes"?"Стратегическая переброска":u.path.length?"Есть маршрут":"Без маршрута";
function matches(u){
  const f=el("filter").value;
  return (!el("country").value||el("country").value===u.tag) &&
    (f==="all"||f==="path"&&u.path.length||f==="battle"&&u.battles?.length||f==="retreat"&&u.retreat==="yes"||f==="rail"&&u.strategic_redeployment==="yes");
}
function item(parent,tag,text){const n=document.createElement(tag);n.textContent=text;parent.append(n);return n;}
function facts(parent,entries){
  const list=item(parent,"dl","");
  for(const [label,value] of entries){if(value!=null){item(list,"dt",label);item(list,"dd",String(value));}}
}
function route(provinces,attrs){
  const points=provinces.map(k=>map.loc[k]?.slice(0,2).join(",")).filter(Boolean);
  if(points.length>1)shape("polyline",{points:points.join(" "),fill:"none","stroke-linejoin":"round","pointer-events":"none",...attrs},overlay);
}
function orders(u){return u.orders.map(o=>[o.front?.[0]??"?",o.section??"?",o.order??"?"].join("/")).join(", ");}
function render(){
  const i=Number(el("tick").value), frame=frames[i], units=Object.entries(frame.units).filter(([,u])=>matches(u));
  el("date").textContent=frame.date;el("count").textContent=(i+1)+" / "+frames.length;
  const legend=el("legend");
  legend.replaceChildren();
  for(const t of tags){
    const label=item(legend,"span","● "+t+" "+Object.values(frame.units).filter(u=>u.tag===t).length+"　");
    label.style.color=color(t);
  }
  item(legend,"span","В выборке "+units.length);
  el("source").textContent=(frame.version||"")+" · SHA-256 "+frame.sha256;
  const picker=el("unit");picker.replaceChildren(new Option("Выберите дивизию",""));
  for(const [key,u] of units)picker.add(new Option(key+(u.name?" · "+u.name:""),key));
  if(!units.some(([k])=>k===selected))selected="";
  picker.value=selected; overlay.replaceChildren();markers.replaceChildren();
  const bins=new Map();
  for(const [key,u] of units){
    if(!map.loc[u.pos])continue;
    if(!bins.has(u.pos))bins.set(u.pos,[]);
    bins.get(u.pos).push(key);
  }
  if(el("fronts").checked)for(const [key,ids] of Object.entries(frame.fronts)){
    const tag=key.split(" ")[0];if(el("country").value&&el("country").value!==tag)continue;
    for(const pid of ids){const p=map.loc[pid];if(p)shape("circle",{cx:p[0],cy:p[1],r:6,fill:"none",stroke:color(tag),"stroke-width":2},overlay);}
  }
  for(const [pos,keys] of bins){
    const [x,y]=map.loc[pos], chosen=keys.includes(selected);
    const tag=frame.units[keys[0]].tag;
    const n=shape("circle",{cx:x,cy:y,r:Math.min(13,4+Math.sqrt(keys.length)*2),fill:color(tag),stroke:chosen?"white":"#15262d","stroke-width":chosen?4:1.4},markers);
    shape("title",{},n).textContent="Провинция "+pos+" · "+keys.length+" див.";
    n.onclick=()=>{selected=keys[(keys.indexOf(selected)+1)%keys.length];render();};
  }
  const card=el("card");card.replaceChildren();const u=frame.units[selected];
  if(!u){item(card,"p","Выберите дивизию на карте или в списке. Повторный щелчок перебирает дивизии провинции.");
    for(const tag of tags){const seen=units.filter(([,v])=>v.tag===tag);if(seen.length){
      item(card,"h2",tag);facts(card,[["Дивизий",seen.length],["С маршрутом",seen.filter(([,v])=>v.path.length).length],["В бою",seen.filter(([,v])=>v.battles?.length).length],["С окопанностью > 0",seen.filter(([,v])=>Number(v.dig_in)>0).length]]);
    }}return;}
  route([u.pos,...u.path],{stroke:"#ffe292","stroke-width":3,"stroke-dasharray":"7 5"});
  let segment=[];
  for(const f of frames.slice(0,i+1)){const past=f.units[selected];if(past)segment.push(past.pos);else{route(segment,{stroke:"white","stroke-width":2});segment=[];}}
  route(segment,{stroke:"white","stroke-width":2});
  item(card,"p",[u.name||selected,map.names[u.pos]].filter(Boolean).join(" · "));
  facts(card,[["Состояние",status(u)],["Провинция",u.pos],["Местность",map.loc[u.pos]?.[2]],["Организация",u.organisation],["Прочность",u.strength],["Окопанность",u.dig_in??"нет поля"],["Снабжение (поле сейва)",u.army_current_supply_ratio],["Фронт / участок / приказ",orders(u)||"нет записи"]]);
  for(const battle of u.battles||[])facts(card,[["Сторона боя",battle.side==="attacker"?"Атака":"Оборона"],["Провинция боя",battle.province],["Потери стороны",battle.losses]]);
  const detail=item(card,"details","");item(detail,"summary","Поля сейва и приказы");
  const raw=item(detail,"pre",JSON.stringify({division:u,country:frame.countries[u.tag],province:frame.environment?.[u.pos]},null,2));raw.style.whiteSpace="pre-wrap";raw.style.overflowWrap="anywhere";
  const journal=item(card,"details","");journal.open=true;item(journal,"summary","Журнал дивизии");const list=item(journal,"ul","");
  let last="";
  for(const f of frames.slice(0,i+1)){const v=f.units[selected];const entry=v?[v.pos,status(v),orders(v),"цель "+(v.path.at(-1)??"—")].join(" · "):"Нет записи";
    if(entry!==last)item(list,"li",f.date+" · "+entry);last=entry;}
}
el("unit").onchange=e=>{selected=e.target.value;render();};
for(const id of ["country","filter","fronts","tick"])el(id).oninput=render;
function stop(){clearInterval(timer);timer=null;el("play").textContent="▶ Проиграть";}
el("play").onclick=()=>{if(timer){stop();return;}if(+el("tick").value===frames.length-1)el("tick").value=0;
  render();el("play").textContent="Пауза";timer=setInterval(()=>{if(+el("tick").value>=frames.length-1){stop();return;}el("tick").value=+el("tick").value+1;render();},1000);};
render();
