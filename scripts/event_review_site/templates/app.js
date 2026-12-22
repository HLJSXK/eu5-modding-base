"use strict";
const {meta, events, definitions, scripts, concepts, issues} = window.EU5_EVENT_REVIEW_DATA;
const $ = s => document.querySelector(s);
const byId = new Map(events.map(e => [e.id,e]));
const key = `eu5.eventReview.${meta.site_id}.v1`;
const reviews = Object.create(null);
let persistent = true, corrupt = false, dirty = false, saveTimer, markedCount;
try {
  const stored = localStorage.getItem(key);
  if(stored != null){
    try {
      const data = JSON.parse(stored);
      if(!data || Array.isArray(data) || typeof data !== "object")throw new TypeError();
      Object.assign(reviews,data);
    } catch { corrupt = true; persistent = false; }
  }
} catch { persistent = false; }
const languages = ["zh","en"].filter(l=>events.some(e=>
  [e.title,...e.desc.map(d=>d.text),e.historical_info,...e.options.map(o=>o.name),e.design_intent].some(x=>x?.[l])));
let lang = languages[0] || (meta.title.en?"en":"zh"), table = false, cat = "", selected = events[0]?.id;
let raw = false, sort = -1, direction = 1, results = [], timer;
const audits = new Set(), filters = new Map();
const {categories,facets,review_statuses:statuses} = meta;
const typeNames = {
  estate_privilege:["阶层特权","Estate privilege"],government_reform:["政府改革","Government reform"],
  cabinet_action:["内阁行动","Cabinet action"],building:["建筑","Building"],parliament_issue:["议会议题","Parliament issue"],
  modifier:["静态修正","Static modifier"],demand:["市场需求","Demand"],law:["法律","Law"],policy:["政策","Policy"],advance:["革新","Advance"]
};
const flags = {hidden:["隐藏","Hidden"],fire_only_once:["仅一次","Once"],major:["重大","Major"],
  minor:["次要","Minor"],orphan:["独立","Orphan"],historical_option:["历史选项","Historical"],fallback:["Fallback","Fallback"],exclusive:["互斥","Exclusive"]};
const t = (zh,en) => lang === "en" ? en : zh;
const esc = s => String(s ?? "").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#39;");
const unique = items => [...new Set(items.filter(Boolean))];
const plain = o => typeof o === "string" ? o : !o ? "" :
  (lang==="both" ? unique([o.zh,o.en]).join(" / ") : o[lang]) || o.zh || o.en || o.key || "";
const label = o => o?.[lang==="en"?"en":"zh"] || plain(o);
const category = e => label(categories.find(c=>c.id===e.category)) || e.category;
const position = o => o.source_file ? [o.source_file,o.line_number].filter(Boolean).join(":") : "";
const review = e => {
  const r = reviews[e.id];
  return {status:Number.isInteger(r?.status) && statuses[r.status]?r.status:0,note:typeof r?.note==="string"?r.note:""};
};
const isMarked = r => Boolean(r.status || r.note.trim());
const marked = () => events.filter(e => isMarked(review(e)));
const btn = (act,v,html,on=false,cls="") => `<button type="button" class="${cls}" data-act="${act}" data-v="${esc(v)}" aria-pressed="${on}">${html}</button>`;
const dot = v => `<i class="dot" style="--tone:${esc(v.color)}"></i>`;
function facet(e,dim,html=false){
  if(!dim)return "";
  return dim.values.filter(v=>e.facets[dim.id]?.includes(v.id))
    .map(v=>html?dot(v)+esc(label(v)):label(v)).join(" / ");
}
const badge = (text,c="") => `<span class="badge ${c}">${text}</span>`;
const code = str => `<pre>${esc(str)}</pre>`;
const fold = (label,str) => str ? `<details><summary>${esc(label)}</summary>${code(str)}</details>` : "";
function duration(d){
  if (d == null || d === "") return "";
  if(typeof d !== "object" || d.zh || d.en)return esc(plain(d) || d);
  return Object.entries(d).map(([u,v]) => esc(v) + esc(t(({years:" 年",months:" 个月",weeks:" 周",days:" 天"})[u] || " "+u," "+u))).join(" ");
}
const flagList = o => Object.keys(flags).filter(k=>o[k]).map(k=>badge(t(...flags[k]),"gold")).join("");

function markup(text="", language=lang) {
  let out = "", depth = 0, pos = 0;
  const tokens = /\\n|\n|#(?:bold|[YGREPTL])(?=\s)|#!|\[[^\]\n]+\]/g;
  for (const m of text.matchAll(tokens)) {
    out += esc(text.slice(pos,m.index));
    const s = m[0];
    if (s === "#!") { if (depth) { out += "</span>"; depth--; } }
    else if (s.startsWith("#")) { out += '<span class="tag-'+s.slice(1)+'">'; depth++; }
    else if (s.startsWith("[")) {
      const concept = concepts[s.slice(1,-1).split("|")[0]];
      out += '<span class="token" title="'+esc(s)+'">'+esc(concept?.[language] || plain(concept) || s)+'</span>';
    }
    else out += "<br>";
    pos = m.index + s.length;
  }
  return out + esc(text.slice(pos)) + "</span>".repeat(depth);
}
function loc(o, literal=false) {
  if (!o) return "";
  if (typeof o==="string") return markup(o);
  literal = literal && !!o.key;
  const langs = lang==="both" ? ["zh","en"] : [lang,lang==="en"?"zh":"en"];
  const lines = new Map();
  for(const l of langs){
    const value = literal ? o["raw_"+l] : o[l];
    if(!value)continue;
    const body = literal ? esc(o.key+'  "' + value + '"') : markup(value,l);
    if(!lines.has(body))lines.set(body,`<span lang="${l==="zh"?"zh-CN":"en"}" title="${esc(o.key)}" class="translation${literal?" literal":""}">${body}</span>`);
    if(lang!=="both")break;
  }
  return [...lines.values()].join("") || esc(o.key);
}
function notes(){
  return plain(meta.design_notes) ? `<details class="notes"><summary>${t("设计概述","Design notes")}</summary>${loc(meta.design_notes)}</details>` : "";
}
function intent(o,title){
  return plain(o) ? `<div class="intent"><h4>${title}</h4>${loc(o)}</div>` : "";
}
function allEffects(e) { return [...e.immediate_effects,...e.after_effects,...e.options.flatMap(o=>o.effects)]; }
const tests = [
  ["含历史选项","Historical choice",e=>e.options.some(o=>o.historical_option)],
  ["含选项条件","Gated choice",e=>e.options.some(o=>o.trigger)],
  ["含解锁内容","Unlocks",e=>allEffects(e).some(f=>f.refs.some(r=>/^(unlock_|grant_|add_policy|add_law)/.test(r.action) || (!r.action && definitions[r.key] && !["modifier","demand"].includes(definitions[r.key].kind))))],
  ["单选项","Single choice",e=>e.options.length===1],
  ["隐藏事件","Hidden",e=>e.hidden]
];
const NEEDS_WORK_AUDIT = tests.length;
tests.push(["已标待优化","Needs work",e=>review(e).status>=2]);
if(events.some(e=>e.design_intent)) tests.push(["有设计说明","Design intent",e=>!!e.design_intent]);
if(issues.length) tests.push(["存在解析告警","Warnings",e=>e.issues.length>0]);
const index = new Map(events.map(e => {
  const parts = [e];
  for (const f of allEffects(e)) {
    parts.push(...f.refs.map(r=>definitions[r.key]), ...f.scripts.map(k=>scripts[k]));
    for (const r of f.refs) {
      for (const link of definitions[r.key]?.linked || []) {
        for (const nested of link.effects) {
          parts.push(...nested.refs.map(x=>definitions[x.key]), ...nested.scripts.map(k=>scripts[k]));
        }
      }
    }
  }
  return [e.id, JSON.stringify(parts).toLowerCase().replaceAll("\\n"," ").replace(/\s+/g," ")];
}));
const paths = {
  download:"M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  detail:"M3 4h18v16H3zM9 4v16M5.5 8h1M5.5 12h1m6-4h5m-5 4h5m-5 4h3",
  table:"M3 4h18v16H3zM3 9h18M3 14h18M9 9v11m6-11v11",
  filter:"M3 6h18M6 12h12m-9 6h6",
  edit:"m4 16 12-12 4 4L8 20H4zM14 6l4 4",
  scroll:"M6 4h12a3 3 0 0 1 3 3v2h-4M6 4a3 3 0 0 0-3 3v2h4M7 7v11m10-11v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-2h10v2a2 2 0 0 0 2 2M10 9h4m-4 3h4"
};
const icon = name => `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;

function controls() {
  document.documentElement.lang = t("zh-CN","en");
  document.title = $("h1").textContent = label(meta.title);
  $("#subtitle").textContent = plain(meta.subtitle);
  const counts = [[events.length,t("事件","events")],[events.reduce((a,e)=>a+e.options.length,0),t("选项","options")]];
  if(categories.length>1 && categories.length<=6){
    counts.push(...categories.map(c=>[events.filter(e=>e.category===c.id).length,label(c)]));
  }
  $("#counts").innerHTML = counts.map(([n,s])=>`<span><b>${n}</b> ${esc(s)}</span>`).join("");
  $("#controls").innerHTML = '<div class="seg">'+[["zh","中文"],["en","EN"],["both","双语"]].map(([l,s])=>btn("lang",l,s,l===lang)).join("")+
    '</div><div class="seg">'+btn("view","detail",icon("detail")+t("精审视图","Detail"),!table)+btn("view","table",icon("table")+t("总览对比表","Compare"),table)+'</div>'+
    btn("export","", icon("download")+t("导出审阅清单 (Markdown)","Export Markdown")+' <span id="marked"></span>',false,"export");
  $(".export").title = t("导出审阅清单 (Markdown)","Export all marked events as Markdown");
  markedCount = marked().length;
  $("#marked").textContent = markedCount;
  $("#query").placeholder = t("搜索 ID、标题、选项、修正、脚本…","Search ID, text, modifiers, script…");
  $("#query").setAttribute("aria-label",$("#query").placeholder);
  $("#cats").hidden = categories.length<=1;
  $("#cats").innerHTML = '<small>'+t("分类","Category")+'</small>'+btn("cats","",t("全部","All"),!cat)+
    categories.map(c=>btn("cats",c.id,esc(label(c)),cat===c.id)).join("");
  $("#facets").hidden = !facets.length;
  $("#facets").innerHTML = facets.map((dim,i)=>{
    const value=filters.get(dim.id);
    return '<div class="group"><small>'+esc(label(dim.label))+'</small>'+
      btn("facet",JSON.stringify([i,""]),t("全部","All"),!value)+
      dim.values.map(v=>btn("facet",JSON.stringify([i,v.id]),dot(v)+esc(label(v)),value===v.id)).join("")+'</div>';
  }).join("");
  $("#audits").innerHTML = '<small>'+icon("filter")+t("审阅筛选","Audit")+'</small>'+
    tests.map(([zh,en],i)=>btn("audit",i,t(zh,en),audits.has(i))).join("")+
    btn("reset","",t("重置筛选","Reset"),false,"reset")+'<span id="match"></span>';
}
function directory() {
  $("#listhead").innerHTML = `<strong>${t("事件目录","Catalogue")} <b>${results.length}</b></strong><small>↑ ↓ &nbsp;${t("切换事件","Navigate")}</small>`;
  $("#list").innerHTML = results.map(e=>{
    const r = review(e);
    return btn("choose",e.id,`<span class="row"><code>${esc(e.id)}</code><i title="${esc(label(statuses[r.status]))}" class="status s${r.status}"></i></span>
      <span class="itemtitle">${loc(e.title) || esc(e.id)}</span>
      <span class="row mini">${facet(e,facets[0],true)} <span>${esc(category(e))}</span>
      <span class="note-mark">${r.note.trim()?"✎":""}</span><small>${e.options.length} ${t("选项","options")}</small></span>`,selected===e.id,"entry");
  }).join("");
  reveal();
}
function reveal(){
  const item = $('#list [aria-pressed=true]');
  if (item) {
    const list = $("#list"), y = item.offsetTop - list.scrollTop;
    if (y<0) list.scrollTop+=y;
    else if (y+item.offsetHeight>list.clientHeight) list.scrollTop+=y+item.offsetHeight-list.clientHeight;
  }
}
const sourceLabels = {
  dhe:["动态历史事件","Dynamic historical event"],event:["事件链","Event chain"],
  situations:["局势","Situation"],on_action:["脉冲与钩子","On action"],
  generic_actions:["通用行动","Generic action"],international_organizations:["国际组织","International organization"],
  decisions:["决议","Decision"],parliament_issues:["议会议题","Parliament issue"],
  missions:["任务","Mission"],disasters:["灾难","Disaster"],scripted_effects:["脚本效果","Scripted effect"],
  expedition_types:["远征","Expedition"],mission_task_defs:["任务目标","Mission task"],
  building_types:["建筑","Building"],character_interactions:["角色互动","Character interaction"],
  country_interactions:["国家互动","Country interaction"],diplomatic_actions:["外交行动","Diplomatic action"],
  scripted_guis:["脚本界面","Scripted GUI"],laws:["法律","Law"],estate_privileges:["阶层特权","Estate privilege"],
  government_reforms:["政府改革","Government reform"],cabinet_actions:["内阁行动","Cabinet action"],
  advances:["革新","Advance"],religious_aspects:["宗教特性","Religious aspect"],holy_sites:["圣地","Holy site"],
  subject_types:["附属国类型","Subject type"],estates:["阶层","Estate"],pop_types:["人口类型","Pop type"],
  unit_abilities:["单位能力","Unit ability"],diseases:["疾病","Disease"],formable_countries:["可成立国家","Formable country"],
  heir_selections:["继承人选择","Heir selection"],international_organization_special_statuses:["国际组织特殊地位","Organization status"],
  movements:["运动","Movement"],parliament_agendas:["议会议程","Parliament agenda"],
  peace_treaties:["和平条约","Peace treaty"],rebel_demands:["叛军诉求","Rebel demand"],
  regencies:["摄政","Regency"],resolutions:["决议案","Resolution"],scripted_relations:["脚本关系","Scripted relation"],
  truncated:["已折叠来源","Omitted paths"]
};
function sourceName(s) {
  const kind=Object.hasOwn(sourceLabels, s.kind)?t(...sourceLabels[s.kind]):s.kind;
  const first=s.kind==="dhe" && s.chain?.[0]==="dynamic_historical_event"?"":s.chain?.[0];
  const name=unique([plain(s.label) || kind,plain(s.summary),first]).join(" · ") || t("触发来源","Dispatch source");
  return name+(s.cycle?t(" · ↻ 循环"," · ↻ Cycle"):"");
}
function source(s){
  const summary = sourceName(s) + (s.weight!=null?" · "+t("权重 ","weight ")+[s.weight,s.total_weight].filter(v=>v!=null).join("/"):"");
  const body=[position(s),s.chain.join(" → "),...s.conditions.map(plain),...s.guards,s.dispatch].filter(Boolean).join("\n");
  const delay=s.delay != null && duration(s.delay);
  const title=esc(summary)+(delay?" · "+t("延迟 ","delay ")+delay:"");
  return body?`<details><summary>${title}</summary>${code(body)}</details>`:`<div>${title}</div>`;
}
function windowLabel(e) {
  const d=e.dynamic_historical_event;
  return d ? [d.tags.join(" / "),[d.from,d.to].filter(Boolean).join(" – "),
    d.monthly_chance!=null && d.monthly_chance!=="" ? t("月概率 ","Monthly chance ")+String(d.monthly_chance).replace(/%?$/,"%"):""].filter(Boolean).join("  ·  ") : "";
}
function refCard(r, compact=false, seen=new Set()) {
  const d=definitions[r.key];
  if (!Object.hasOwn(definitions,r.key)) return badge(esc(r.key),"warn");
  if (seen.has(r.key)) return badge(esc(plain(d.name)));
  const action = r.action.startsWith("remove_")?t("移除","Remove"):r.action.startsWith("add_")?t("添加","Add"):
    r.action.startsWith("grant_")?t("授予","Grant"):r.action.startsWith("revoke_")?t("撤销","Revoke"):
    r.action.startsWith("lock_")?t("锁定","Lock"):r.action.startsWith("unlock_")?t("解锁","Unlock"):"";
  const heading = esc([action,t(...(typeNames[d.kind] || [d.kind,d.kind]))].filter(Boolean).join(" · "));
  if(compact) return heading+" "+esc(plain(d.name));
  const stats=d.stats.map(v=>typeof v==="object"?plain(v)||JSON.stringify(v):v).join("\n");
  return `<div class="definition">
    <div class="row">${badge(heading,"gold")} ${duration(r.duration)} ${r.guards.length?badge(t("有条件","Conditional")):""}</div>
    <strong>${loc(d.name,raw)}</strong>${loc(d.desc)}
    ${stats?code(stats):""}
    ${Object.keys(d.constants).length?'<div class="constants">'+Object.entries(d.constants).map(([k,v])=>esc(k)+" = "+esc(v)).join("<br>")+'</div>':""}
    ${d.linked.map(l=>'<h4>'+esc(t(...({on_debate_passed:["议案通过后","On passage"],on_debate_failed:["议案未通过","On failure"]}[l.phase]||[l.phase,l.phase])))+'</h4>'+effects(l.effects,new Set([...seen,r.key]))).join("")}
    ${fold(t("定义","Definition")+" · "+r.key,[!d.sources && position(d),...r.guards,d.raw].filter(Boolean).join("\n"))}</div>`;
}
function effects(items,seen=new Set()) {
  return items.map(f=>{
    const context=f.context.map(c=>loc(c)).join(" → ");
    let summary = loc(f.summary);
    if (f.refs.length && !f.scripts.length && f.value!==undefined && f.refs[0].action!=="construct_building") summary="";
    const details = f.scripts.map(k=>scripts[k].sources?scripts[k].raw:position(scripts[k])+"\n"+scripts[k].raw).join("\n\n");
    const mutations = f.scripts.flatMap(k=>scripts[k].variables.map(v=>v.raw));
    return `<div class="effect">${context?'<div class="muted">'+context+'</div>':""}
      ${summary?'<div class="result">'+summary+(duration(f.duration)?" · "+duration(f.duration):"")+'</div>':""}
      ${plain(f.detail)?'<p class="tip">'+loc(f.detail)+'</p>':""}
      ${f.follow_up.map(id=>byId.has(id)?btn("jump",id,"→ "+esc(id)+" "+esc(plain(byId.get(id).title))):esc(id)).join("")}
      ${f.refs.map(r=>refCard(r,false,seen)).join("")}
      ${fold(t("脚本变量变更","Script variable changes")+" · "+mutations.length,mutations.join("\n"))}
      ${fold(t("脚本效果","Scripted effects")+" · "+f.scripts.length,details)}
      ${f.value===undefined?fold(t("效果脚本","Effect script"),f.raw):""}
    </div>`;
  }).join("");
}
function factor(f){
  if(typeof f==="object" && f?.operations)return esc([].concat(f.operations).join(", ")) + (f.condition?code(plain(f.condition)):"");
  return plain(f)?loc(f):esc(JSON.stringify(f));
}
function option(o,i){
  const a=o.ai;
  return `<section class="choice">
    <div class="row"><b class="letter">${String.fromCharCode(65+i)}</b>${flagList(o)}${o.trigger?badge(t("条件限定","Gated"),"warn"):""}
      <span class="ai" title="${esc(a?.kind)}">${a?"AI · "+esc(a.base)+(a.factors.length?" *":""):t("AI 未指定","AI unspecified")}</span></div>
    <h3>${loc(o.name,raw)}</h3>
    ${o.trigger?'<h4>'+t("选项条件","Choice conditions")+'</h4>'+(typeof o.trigger==="string"?code(o.trigger):loc(o.trigger)):""}
    ${o.custom_tooltips.map(x=>'<p class="tip">'+loc(x,raw)+'</p>').join("")}
    ${effects(o.effects)}
    ${a?'<div class="weight"><code>'+esc(a.kind)+'</code> · '+t("基础权重 ","Base weight ")+esc(a.base)+a.factors.map(f=>'<div>'+factor(f)+'</div>').join("")+loc(a.note)+'</div>':""}
    ${intent(o.design_note,t("设计备注","Design note"))}
    ${fold(t("选项脚本","Option script"),o.raw)}
  </section>`;
}
function reader(){
  const e=byId.get(selected), article=$("article");
  article.scrollTop=0;
  $("footer").hidden=!e;
  if (!e) { article.innerHTML=empty(); return; }
  const conditions = e.conditions.length ? e.conditions : e.firing_sources[0]?.conditions || [];
  const hasKeys = [e.title,e.historical_info,...e.desc.map(d=>d.text),...e.options.flatMap(o=>[o.name,...o.custom_tooltips])].some(x=>x?.key);
  const info = [position(e).split("/").pop(),e.type,e.outcome].filter(Boolean).join(" · ");
  const hasEffects = e.immediate_effects.length || e.after_effects.length || e.immediate || e.after;
  article.innerHTML=`
    <div class="hero">
      <div class="row"><code>${esc(e.id)}</code>${badge(esc(category(e)),"gold")}
      ${facets.map(d=>facet(e,d,true)).filter(Boolean).map(v=>badge(v)).join("")}${flagList(e)}</div>
      <h2>${loc(e.title,raw)||esc(e.id)}</h2>
      ${info?`<div class="file" title="${esc(position(e))}">${esc(info)}</div>`:""}
      <div class="sources">${e.firing_sources.map(source).join("")}</div>
      ${windowLabel(e)?'<div class="window">'+esc(windowLabel(e))+'</div>':""}
      ${e.issues.length?'<div class="warn">'+e.issues.map(esc).join("<br>")+'</div>':""}
    </div>
    ${notes()}
    ${intent(e.design_intent,t("设计意图","Design intent"))}
    ${e.desc.length || e.historical_info || hasKeys ? `<div class="story">
      <div class="row"><h4>${icon("scroll")}${t("事件描述","Description")}</h4>
        ${hasKeys?btn("raw","",raw?t("格式化文本","Formatted"):t("本地化原文","Raw localization"),raw,"minor"):""}</div>
      ${e.desc.map(d=>fold(t("描述条件","Description trigger"),plain(d.condition))+'<p>'+loc(d.text,raw)+'</p>').join("")}
      ${e.historical_info?'<div class="history"><b>'+t("史实背景","Historical context")+'</b>'+loc(e.historical_info,raw)+'</div>':""}
    </div>`:""}
    <section class="logic">${conditions.length || e.trigger || e.weight_multiplier ? `<div>
      <h4>${e.conditions.length || e.trigger?t("触发条件","Conditions"):t("来源条件","Dispatch conditions")}</h4>
      ${conditions.length?'<ul>'+conditions.map(c=>'<li>'+loc(c)+'</li>').join("")+'</ul>':""}
      ${fold("trigger",e.trigger)}${fold("weight_multiplier",e.weight_multiplier)}</div>`:""}${hasEffects?`<div>
        ${e.immediate_effects.length || e.immediate?'<h4>'+t("即时效果","Immediate effects")+'</h4>'+effects(e.immediate_effects)+fold("immediate",e.immediate):""}
        ${e.after_effects.length || e.after?'<h4>'+t("后续效果","After")+'</h4>'+effects(e.after_effects)+fold("after",e.after):""}
      </div>`:""}</section>
    <h3 class="sectiontitle">${t("事件选项","Options")} <b>${e.options.length}</b></h3>
    <div class="choices">${e.options.map(option).join("")}</div>
    ${fold([t("完整事件脚本","Full event script"),position(e)].filter(Boolean).join(" · "), e.raw)}
  `;
  reviewBar(e);
}
function reviewBar(e){
  const r=review(e);
  $("footer").innerHTML=`<div class="row"><strong>${icon("edit")}${t("审阅","Review")}</strong>
    ${statuses.map((s,i)=>btn("status",i,esc(label(s)),i===r.status,"s"+i)).join("")}
    <small id="saved" class="${persistent?"":"warn-persist"}" role="status">${saveMessage()}</small></div>
    <textarea rows="1" aria-label="${t("审阅备注","Review notes")}" placeholder="${t("记录数值、文案或触发逻辑问题…","Add a review note…")}">${esc(r.note)}</textarea>`;
}
function saveMessage(){
  if(corrupt)return t("本机记录损坏，未覆盖，请导出","Corrupt storage preserved · export reviews");
  if(!persistent)return t("仅本次会话，请导出","Session only · export");
  return dirty?t("正在保存…","Saving…"):t("已保存至本机","Saved locally");
}
function flush(){
  if(!dirty)return;
  clearTimeout(saveTimer);
  if(persistent){
    try { localStorage.setItem(key,JSON.stringify(reviews)); }
    catch { persistent=false; }
  }
  dirty=false;
  const saved=$("#saved");
  if(saved){
    saved.className=persistent?"":"warn-persist";
    saved.textContent=saveMessage();
  }
}
function save(changes){
  const e=byId.get(selected), before=review(e);
  reviews[selected]={...before,...changes};
  const current=review(e);
  markedCount+=Number(isMarked(current))-Number(isMarked(before));
  $("#marked").textContent=markedCount;
  dirty=true;
  if(!("status" in changes)){
    const indicator=$('#list [aria-pressed=true] .note-mark');
    if(indicator)indicator.textContent=current.note.trim()?"✎":"";
    $("#saved").textContent=saveMessage();
    clearTimeout(saveTimer);
    saveTimer=setTimeout(flush,300);
    return;
  }
  flush();
  if (audits.has(NEEDS_WORK_AUDIT) && current.status<2) render();
  else {
    directory();
    document.querySelectorAll("footer button").forEach(b=>b.setAttribute("aria-pressed",Number(b.dataset.v)===current.status));
  }
}
document.addEventListener("blur",ev=>{if(ev.target.matches("textarea"))flush();},true);
window.addEventListener?.("pagehide",flush);
function empty(){
  return '<div class="empty">'+t("没有符合条件的事件","No matching events")+btn("reset","",t("重置筛选","Reset filters"))+'</div>';
}
function brief(o){
  return o.effects.map(f=>{
    const ref=f.refs.map(r=>refCard(r,true)).join(" · ");
    const guard = f.context.map(c=>esc(plain(c))).join(" → ");
    return (guard?guard+" · ":"")+(ref || markup(plain(f.summary)))+(duration(f.duration)?" · "+duration(f.duration):"");
  }).join(" / ");
}
function columns(e){
  const summary=windowLabel(e) || [e.firing_sources.map(sourceName).join(", "),
    ...(e.conditions.length?e.conditions.slice(-3):e.firing_sources[0]?.conditions?.slice(0,2)||[]).map(plain)].filter(Boolean).join(" · ");
  return [e.id,category(e),...(facets.length?[facet(e,facets[0])]:[]),plain(e.title)||e.id,summary,
    e.options.length,e.options.map(o=>plain(o.name)).join(" "),label(statuses[review(e).status])];
}
function overview(){
  const headers=[["ID","ID"],["分类","Category"],["标题","Title"],["触发摘要 / DHE 窗口","Trigger / DHE window"],["选项数","Count"],["选项一览","Choices and effects"],["审阅状态","Review"]];
  if(facets.length)headers.splice(2,0,[label(facets[0].label),label(facets[0].label)]);
  const rows=results.map(e=>[e,columns(e)]);
  if(sort>=0) rows.sort((a,b)=>direction*String(a[1][sort]).localeCompare(String(b[1][sort]),t("zh-CN","en"),{numeric:true}));
  $("#overview").innerHTML=notes()+(rows.length?`<table><thead><tr>${headers.map((h,i)=>'<th>'+btn("sort",i,esc(t(...h))+(sort===i?(direction===1?" ↑":" ↓"):" ↕"),sort===i)+'</th>').join("")}</tr></thead>
  <tbody>${rows.map(([e,c])=>`<tr data-act="jump" data-v="${esc(e.id)}">
    <td>${btn("jump",e.id,esc(c[0]))}</td><td>${esc(c[1])}</td>${facets.length?'<td class="facet">'+facet(e,facets[0],true)+'</td>':""}
    <td class="title"><strong>${loc(e.title)||esc(e.id)}</strong></td><td class="trigger">${esc(c.at(-4))}</td><td>${e.options.length}</td>
    <td class="options">${e.options.map((o,i)=>'<div class="compare"><b>'+String.fromCharCode(i+65)+' · '+loc(o.name)+'</b><div>'+brief(o)+'</div></div>').join("")}</td>
    <td class="s${review(e).status}"><i class="status"></i>${esc(c.at(-1))}</td></tr>`).join("")}</tbody></table>`:empty());
}
function render(){
  const q=$("#query").value.toLowerCase().trim().replace(/\s+/g," ");
  results=events.filter(e=>(!cat||e.category===cat)&&[...filters].every(([id,v])=>e.facets[id]?.includes(v))&&
    (!q||index.get(e.id).includes(q)||review(e).note.toLowerCase().includes(q))&&[...audits].every(i=>tests[i][2](e)));
  if(!results.some(e=>e.id===selected)) selected=results[0]?.id;
  controls();
  $("#match").textContent=t("匹配 ","Matched ")+results.length+" / "+events.length;
  $("#catalog").hidden=$("#reader").hidden=table;
  $("#overview").hidden=!table;
  if(table) overview();
  else {directory();reader();}
}
function reset(){
  filters.clear();
  cat=$("#query").value="";
  audits.clear();
}
function choose(id){
  selected=id;
  directory();reader();
  if (matchMedia("(max-width:760px)").matches) $("#reader").scrollIntoView();
}
const singleLine = value => String(value).replace(/[\r\n\u2028\u2029]+/g," ");
function inlineCode(value){
  const text=singleLine(value);
  let length=1;
  for(const run of text.matchAll(/`+/g))length=Math.max(length,run[0].length+1);
  const fence="`".repeat(length), pad=text.startsWith("`")||text.endsWith("`")?" ":"";
  return fence+pad+text+pad+fence;
}
function report(){
  flush();
  const reviewed=marked();
  const lines=["# "+singleLine(plain(meta.title))+" · "+t("审阅清单","Review"),"",
    t("已标记 ","Marked ")+reviewed.length+" / "+events.length,""];
  for(const e of reviewed){
    const r=review(e);
    const tags=facets.filter(d=>facet(e,d)).map(d=>label(d.label)+" · "+facet(e,d));
    lines.push("## "+singleLine(plain(e.title)||e.id)+" · "+inlineCode(e.id),"",
      "- **"+singleLine(label(statuses[r.status]))+"** · "+singleLine(category(e)),...tags.map(v=>"- "+singleLine(v)));
    if(position(e))lines.push("- "+inlineCode(position(e)));
    if(r.note.trim())lines.push("",...r.note.trim().split(/\r\n?|\n/).map(line=>"> "+line));
    lines.push("");
  }
  return lines.join("\n");
}
function download(){
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob(["\uFEFF",report()],{type:"text/markdown;charset=utf-8"}));
  a.download=meta.site_id+"-review-"+new Date().toISOString().slice(0,10)+".md";
  document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(a.href),2000);
  $("#message").textContent=t("已导出 ","Exported ")+marked().length+t(" 条审阅记录"," reviews");
  $("#message").hidden=false;
  clearTimeout(timer);timer=setTimeout(()=>$("#message").hidden=true,2400);
}
document.addEventListener("click",ev=>{
  const b=ev.target.closest("[data-act]");
  if(!b)return;
  const {act,v}=b.dataset, i=Number(v);
  switch(act){
    case "lang":lang=v;break;
    case "view":table=v==="table";break;
    case "cats":cat=v;break;
    case "facet":{
      const [index,value]=JSON.parse(v), id=facets[index].id;
      if(value)filters.set(id,value);else filters.delete(id);
      break;
    }
    case "audit":if(audits.has(i))audits.delete(i);else audits.add(i);break;
    case "reset":reset();break;
    case "choose":return choose(v);
    case "status":return save({status:i});
    case "export":return download();
    case "raw":raw=!raw;return reader();
    case "sort":direction=sort===i?-direction:1;sort=i;return overview();
    case "jump":
      if(!results.some(e=>e.id===v))reset();
      table=false;selected=v;break;
  }
  render();
});
document.addEventListener("input",ev=>{
  if(ev.target.id==="query")render();
  if(ev.target.matches("textarea"))save({note:ev.target.value});
});
document.addEventListener("keydown",ev=>{
  if(table || ev.altKey || ev.ctrlKey || ev.metaKey || ev.target.matches("input,textarea,select") || !["ArrowUp","ArrowDown"].includes(ev.key))return;
  ev.preventDefault();
  const next=results[results.findIndex(e=>e.id===selected)+(ev.key==="ArrowUp"?-1:1)];
  if(next)choose(next.id);
});
render();
