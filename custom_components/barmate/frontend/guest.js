// Gæstens side: se, hvad der kan laves, og bestil. Ingen adgang til resten af Home Assistant.
import { drink, esc } from "./art.js";
import { season, garland, falling, SEASON_CSS } from "./season.js";
const $ = (id) => document.getElementById(id), URL_ = `${location.pathname.replace(/\/$/, "")}/menu`, KEY = "barmate-guest";
const T = {
  da: { hello: "Hvad har du lyst til?", hello2: "{x} blander. Hvad har du lyst til?", shut: "Baren er lukket lige nu. Siden åbner af sig selv, når der er skål.", gone: "Den her kode virker ikke længere. Bed om en ny i baren.", lost: "Ingen forbindelse. Prøver igen…", none: "Hylden er tom lige nu.", you: "Dit navn", all: "Alle", strong: "Med alkohol", zero: "Uden alkohol", own: "Eller skriv, hvad du har lyst til", own_ex: "Fx noget friskt og ikke for sødt", go: "Bestil {x}", go0: "Vælg en drink", wish: "dit ønske", wait: "{x} er på vej", ok: "{x} er klar. Hent den i baren!", who: "Skriv dit navn først.", busy: "Der er travlt i baren. Prøv igen om et øjeblik.", recipe: "Den kan ikke laves mere. Vælg en anden.", closed: "Baren er lige blevet lukket.", limit: "Du har fået dem, der er til dig i aften. Drinks uden alkohol er stadig fri.", max: "Højst {x} med alkohol til hver i aften.", other: "Det gik ikke. Prøv igen." },
  en: { hello: "What do you feel like?", hello2: "{x} is mixing. What do you feel like?", shut: "The bar is closed right now. This page opens by itself when it's time.", gone: "This code no longer works. Ask for a new one at the bar.", lost: "No connection. Retrying…", none: "The shelf is empty right now.", you: "Your name", all: "All", strong: "With alcohol", zero: "Alcohol-free", own: "Or write what you feel like", own_ex: "E.g. something fresh and not too sweet", go: "Order {x}", go0: "Choose a drink", wish: "your wish", wait: "{x} is on its way", ok: "{x} is ready. Pick it up at the bar!", who: "Enter your name first.", busy: "It's busy at the bar. Try again in a moment.", recipe: "That one can't be made any more. Choose another.", closed: "The bar has just closed.", limit: "You've had yours for tonight. Alcohol-free drinks are still open.", max: "At most {x} with alcohol each tonight.", other: "That didn't work. Try again." },
};
let menu = null, pick = "", tab = "all", text = "", error = "", busy = false, drawn = "", me = { who: "", orders: [] };
try { const old = JSON.parse(localStorage.getItem(KEY)); if (old && typeof old.who === "string" && Array.isArray(old.orders)) me = old; } catch { /* privat vindue: siden virker stadig */ }
const keep = () => { try { localStorage.setItem(KEY, JSON.stringify(me)); } catch { /* fuldt eller lukket lager */ } };
// Er baren sat til et sprog, gælder det. Ellers gæstens eget.
const lang = () => { const own = menu?.language; return own === "da" || own === "en" ? own : /^(da|nb|nn|no|sv)/i.test(navigator.language || "") ? "da" : "en"; };
const t = (k, x = "") => T[lang()][k].replace("{x}", () => x), title = (r) => (lang() === "da" ? r.name : r.en || r.name);
const things = (r) => Object.values(r.has).map((n) => n[lang() === "da" ? 0 : 1]).join(", ");
document.head.append(Object.assign(document.createElement("style"), { textContent: SEASON_CSS }));
let dressed = "";
function dress() { const { key } = season(new Date(), [], menu.season || "off", menu.special); if (key === dressed) return; dressed = key; $("decor").innerHTML = falling(key, 9); $("garland").style.backgroundImage = garland(key) || "none"; }
const wait = (key) => { drawn = ""; $("main").innerHTML = `<p class="wait">${t(key)}</p>`; $("foot").hidden = true; };
function draw() {
  dress();
  document.documentElement.lang = lang(); document.title = menu.name; $("name").textContent = menu.name; $("name").hidden = false;
  $("hello").textContent = !menu.open ? "" : menu.keeper ? t("hello2", menu.keeper) : t("hello");
  // Klar vises i 20 minutter. En bestilling, baren har slettet, forsvinder bare.
  me.orders = me.orders.filter((o) => { if (menu.done.includes(o.id)) o.done ||= Date.now(); return menu.waiting.includes(o.id) || (o.done && Date.now() - o.done < 12e5); }); keep();
  const mine = me.orders.map((o) => `<p class="${o.done ? "ok" : ""}">${esc(t(o.done ? "ok" : "wait", o.name))}</p>`).join("");
  if (!menu.open) { wait("shut"); if (mine) $("main").insertAdjacentHTML("afterbegin", `<div class="mine" role="status">${mine}</div>`); return; }
  if (!menu.drinks.some((r) => r.id === pick)) pick = "";
  const list = menu.drinks.filter((r) => tab === "all" || r.strong === (tab === "strong")).sort((a, b) => title(a).localeCompare(title(b), lang())), active = document.activeElement?.id, at = document.activeElement?.selectionStart;
  const html = `<div class="mine" role="status">${mine}</div><label>${t("you")}<input id="who" maxlength="30" autocomplete="given-name" value="${esc(me.who)}"></label>${menu.max ? `<small class="max">${t("max", menu.max)}</small>` : ""}
    <div class="chips">${["all", "strong", "zero"].map((k) => `<button type="button" data-tab="${k}" aria-pressed="${tab === k}">${t(k)}</button>`).join("")}</div>
    <div class="list">${list.map((r) => `<button type="button" data-id="${esc(r.id)}" aria-pressed="${pick === r.id}">${drink(r)}<span><strong>${esc(title(r))}</strong><small>${esc(things(r))}</small></span></button>`).join("") || `<p>${t("none")}</p>`}</div>
    <label class="own">${t("own")}<input id="text" maxlength="140" autocomplete="off" placeholder="${t("own_ex")}" value="${esc(text)}"></label>`;
  if (html !== drawn) { drawn = html; $("main").innerHTML = html; const e = active && $(active); if (e && e.tagName === "INPUT") { e.focus({ preventScroll: true }); try { e.setSelectionRange(at, at); } catch { /* ikke tekst */ } } }
  foot();
}
function foot() {
  const r = menu.drinks.find((x) => x.id === pick), ready = r || text.trim(); $("foot").hidden = false; $("go").disabled = busy || !ready;
  $("go").textContent = ready ? t("go", r ? title(r) : t("wish")) : t("go0");
  let e = document.querySelector(".err"); if (error && !e) { e = document.createElement("p"); e.className = "err"; e.setAttribute("role", "alert"); $("go").before(e); } if (e) { e.textContent = error; e.hidden = !error; }
}
let asked = 0;
async function load() {
  const mine = ++asked;
  try {
    const res = await fetch(URL_, { cache: "no-store" }); if (mine !== asked) return; // et nyere svar er på vej
    if (res.status === 404) { menu = null; $("name").hidden = true; $("hello").textContent = ""; return wait("gone"); }
    if (!res.ok) throw new Error(); const next = await res.json(); if (mine !== asked) return; menu = next; draw();
  } catch { if (mine === asked && !menu) wait("lost"); }
}
async function order() {
  if (busy) return; const r = menu.drinks.find((x) => x.id === pick); me.who = me.who.trim();
  if (!me.who) { error = t("who"); foot(); $("who").focus(); return; }
  busy = true; error = ""; foot();
  try {
    const res = await fetch(URL_, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(r ? { who: me.who, recipe: r.id } : { who: me.who, text: text.trim() }) }), data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.message);
    me.orders = [...me.orders, { id: data.id, name: r ? title(r) : text.trim().replace(/^./u, (x) => x.toUpperCase()) }].slice(-5); menu.waiting.push(data.id); pick = text = ""; keep(); scrollTo({ top: 0, behavior: "smooth" });
  } catch (e) { error = t(["who", "busy", "recipe", "closed", "limit"].includes(e.message) ? e.message : "other"); }
  busy = false; if (menu) draw(); load(); // linket kan være skiftet imens
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b || !menu) return;
  if (b.id === "go") return order();
  error = ""; if (b.dataset.tab) tab = b.dataset.tab; if (b.dataset.id) { pick = pick === b.dataset.id ? "" : b.dataset.id; if (pick) text = ""; } draw();
});
document.addEventListener("input", (e) => { if (e.target.id === "who") { me.who = e.target.value; keep(); } if (e.target.id === "text") { text = e.target.value; if (text && pick) { pick = ""; document.querySelector('.list [aria-pressed="true"]')?.setAttribute("aria-pressed", "false"); } } error = ""; if (menu) foot(); });
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
load(); setInterval(() => { if (!document.hidden) load(); }, 10000);
