import { panel } from "./planner-ui.js";
import { amountText } from "./steps.js";
import { plan, tickets } from "./logic.js";

export function batch(cat,items,orders) {
  const stock=items.map(x=>({...x}));
  let total=0,partial=false;
  for(const [recipe,count] of orders) {
    if(!recipe) { partial=true; continue; }
    const result=plan(cat,stock,recipe,count);
    if(!result.ok) partial=true;
    for(const use of result.used) {
      const item=stock.find(x=>x.id===use.id);
      item.left-=use.amt;
      if(!(item.price>0 && item.size>0)) partial=true;
      else total+=item.price*use.amt/item.size;
    }
  }
  return {total,partial};
}

export function openPlanner(app) {
  const {t,section,node,input,select,live}=panel(app._hass,app.lng==="da"?"Festplan":"Party plan",app.lng==="da");
  const orders=tickets(app.s.bar.wishes);
  const queue=section(t("Samlet kø","Order queue"));
  for(const k of orders) node(queue,"p",k.rows.length+" × "+(app.recipe(k.recipe)?app.rn(app.recipe(k.recipe)):k.rows[0].text));
  if(!orders.length) node(queue,"p",t("Ingen bestillinger.","No orders."));
  const box=section(t("Kø + ekstra drinks","Queue + extra drinks"));
  const recipes=app.recipes;
  if(!recipes.length) return;
  const choice=select(box,t("Drink","Drink"),recipes.map(app.rn));
  const servings=input(box,t("Ekstra glas","Extra servings"),1,"number");
  servings.step="1";
  servings.max="1000";
  const budget=input(box,t("Budget (kr.)","Budget (kr.)"),0,"number");
  node(box,"p",t("Skøn ud fra brugte mængder og lagerpriser. Kontrollér alkohol på etiketten.","Estimated from quantities used and inventory prices. Check labels for alcohol."));
  live(box,()=>{
    const r=recipes[choice.selectedIndex], n=+servings.value;
    const all=orders.map(k=>[app.recipe(k.recipe),k.rows.length]);
    if(n) all.push([r,n]);
    const {total,partial}=batch(app.cat,app.items,all);
    const score=x=>x.tags.filter(g=>r.tags.includes(g)).length;
    const alt=recipes.filter(x=>x!==r && x.tags.includes("zero")).sort((a,b)=>score(b)-score(a))[0];
    const lines=n ? r.ing.map(ing=>{
      const name=ing[0]==="water" ? app.t("hot_water") : app.kind(ing[0]);
      return name+" · "+amountText(app.t,app.cat,ing,n);
    }) : [];
    return [r.tags.map(g=>app.t("t_"+g)).join(" · "),alt && t("Alkoholfrit bud · ","Alcohol-free option · ")+app.rn(alt),...lines,
      t("Hele festen · ","Whole party · ")+app.nf(total,2)+" kr.",
      partial?t("Ufuldstændig pris · mangler varer eller priser","Partial cost · missing stock or prices"): +budget.value ? t("Tilbage · ","Remaining · ")+app.nf(budget.value-total,2)+" kr.":""].filter(Boolean).join("\n");
  });
}
