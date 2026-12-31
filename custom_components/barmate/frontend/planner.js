import { panel } from "./planner-ui.js";
import { amountText } from "./steps.js";
import { plan, tickets } from "./logic.js";

export function batch(cat,items,orders) {
  const stock=items.map(x=>({...x}));
  let total=0,partial=false;
  for(const [recipe,count] of orders) {
    if(!recipe) { partial=true; continue; }
    const result=plan(cat,stock,recipe,count);
    if(recipe.tags?.includes("zero")&&(result.swaps.length||result.used.some(use=>{
      const i=stock.find(x=>x.id===use.id);
      return (i.abv??cat.kinds[i.kind].abv??0)>0;
    })))partial=true;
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

export function guestChoices(cat,items,recipes,tag,count) {
  return recipes.filter(r=>r.tags.includes(tag)).map(r=>({r,stock:plan(cat,items,r,count)}))
    .filter(x=>x.stock.ok && (tag!=="zero" || !x.stock.swaps.length))
    .sort((a,b)=>a.stock.swaps.length-b.stock.swaps.length).slice(0,3);
}

export function example(da) {
  const t=(dk,en)=>da?dk:en;
  const h={states:{},user:{id:"example"},config:{time_zone:"UTC"}};
  const lang=da?"da":"en";

  const drink={name:t("Solglimt","Sunbeam"),tags:["fresh","zero"],ing:[["juice",10]]};
  const tags={t_fresh:t("Frisk","Fresh"),t_sweet:t("Sød","Sweet"),t_sour:t("Syrlig","Sour"),t_zero:t("Alkoholfri","Alcohol-free")};
  return {sample:true,_hass:h,lng:lang,t:Object.assign((key,v)=>tags[key]||v?.n+" cl",{lang}),rn:r=>r.name,nf:n=>n.toFixed(2),
    kind:()=>t("Æblejuice","Apple juice"),s:{bar:{wishes:[]}},cat:{kinds:{juice:{u:"cl"}}},
    items:[{id:"sample",kind:"juice",left:55,size:100,price:20}],recipes:[drink]};
}

export function openPlanner(app) {
  const {t,section,node,input,select,live,advice}=panel(app._hass,app.lng==="da"?"Festplan":"Party plan",app.lng==="da", {app:"BarMate",sample:!!app.sample,start:["Tilføj flasker i baren. Vælg derefter smag og antal glas.","Add bottles in the bar, then pick a taste and number of servings."],help:["Prøv fire glas og se, om lageret rækker. En pil viser en mulig erstatning.","Try four servings and check stock. An arrow marks a possible substitute."],demo:danish=>openPlanner(example(danish))});
  const orders=tickets(app.s.bar.wishes);
  const queue=section(t("Samlet kø","Order queue"),"queue");
  for(const k of orders) node(queue,"p",k.rows.length+" × "+(app.recipe(k.recipe)?app.rn(app.recipe(k.recipe)):k.rows[0].text));
  if(!orders.length) node(queue,"p",t("Ingen bestillinger.","No orders."));
  const box=section(t("Kø + ekstra drinks","Queue + extra drinks"),"box");
  const recipes=app.recipes;
  if(!recipes.length) { node(box,"p",t("Tilføj en opskrift i baren.","Add a recipe in the bar.")); return; }
  const tags=["fresh","sweet","sour","zero"];
  const profile=section(t("Smagsprofil til gæster","Guest taste profile"),"profile");
  const taste=select(profile,t("Foretrukken smag","Preferred taste"),tags.map(x=>app.t("t_"+x)));
  const glasses=input(profile,t("Antal glas af én drink","Servings of one drink"),2,"number");
  glasses.min="1"; glasses.max="100"; glasses.step="1";
  const pref=!app.sample && app._hass.user?.id && "mate.taste."+app._hass.user.id;
  try {
    const index=tags.indexOf(pref && localStorage.getItem(pref));
    if(index>=0) taste.selectedIndex=index;
  } catch { /* optional */ }
  taste.onchange=()=>{try { if(pref) localStorage.setItem(pref,tags[taste.selectedIndex]); } catch { /* optional */ }};
  live(profile,()=>guestChoices(app.cat,app.items,recipes,tags[taste.selectedIndex],+glasses.value).map(({r,stock})=>
    [app.rn(r),...stock.swaps.map(([a,b])=>app.kind(a)+" → "+app.kind(b))].join(" · ")).join("\n")||t("Intet match på lager.","No match in stock."));
  node(profile,"p",t("Smagen huskes lokalt. Hver mulighed beregnes separat før køen. Tjek alkohol og allergener.","Taste saved locally. Each choice uses stock before the queue separately. Verify alcohol and allergens."));
  const popular=[...orders].sort((a,b)=>b.rows.length-a.rows.length)[0];
  const zero=guestChoices(app.cat,app.items,recipes,"zero",1)[0];
  advice("bar",[
    popular && ["popular",app.recipe(popular.recipe)?app.rn(app.recipe(popular.recipe)):popular.rows[0].text,t("Flest glas i køen · ","Most servings queued · ")+popular.rows.length],
    zero && ["zero",app.rn(zero.r),t("Alkoholfri opskrift med lager til ét glas. Tjek etiketter.","Alcohol-free recipe with stock for one. Verify labels.")],
  ],t("Tilføj lager eller bestillinger.","Add stock or orders."));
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

  const party=section(t("Fest efter gæster","Party by guests"),"party");
  const adults=input(party,t("Voksne","Adults"),0,"number");
  const kids=input(party,t("Under 18 eller ukendt alder","Under 18 or age unknown"),0,"number");
  const per=input(party,t("Glas pr. gæst","Glasses per guest"),1,"number");
  for(const field of [adults,kids,per]){field.step="1";field.max="100";}
  per.min="1";
  const preference=select(party,t("Voksnes valg","Adults' preference"),tags.map(x=>app.t("t_"+x)));
  preference.selectedIndex=3;
  const limit=input(party,t("Budget (kr.)","Budget (kr.)"),0,"number");
  live(party,()=>{
    const a=+adults.value*per.value,k=+kids.value*per.value;
    if(!a&&!k)return t("Vælg antal gæster.","Enter guest count.");
    const tag=tags[preference.selectedIndex];
    const safe=r=>r.tags.includes("zero")&&r.ing.every(([id])=>app.cat.kinds[id]&&!app.cat.kinds[id].abv);
    const matches=(n,key)=>n?guestChoices(app.cat,app.items,key==="zero"?recipes.filter(safe):recipes,key,n).map(x=>x.r):[null];
    const options=[];
    for(const mock of matches(k,"zero"))for(const drink of matches(a,tag)){
      const picks=[[mock,k],[drink,a]].filter(([r])=>r);
      const result=batch(app.cat,app.items,picks);
      if(!result.partial && (!+limit.value || result.total<=+limit.value))options.push({...result,picks});
    }
    const best=options.sort((x,y)=>x.total-y.total)[0];
    return best?best.picks.map(([r,n])=>n+" × "+app.rn(r)).join(" · ")+" · "+app.nf(best.total,2)+" kr.":t("Intet sikkert forslag. Tjek lager, smag, priser og budget.","No verified match. Check stock, taste, prices and budget.");
  });
  node(party,"small",t("Kun alkoholfrie forslag til børn. Tjek etiketter og allergener. Beregnet uden køen.","Alcohol-free choices for children only. Check labels and allergens. Excludes queued orders."));
}
