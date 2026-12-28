import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import * as L from "../custom_components/barmate/frontend/logic.js";
import { translator } from "../custom_components/barmate/frontend/text.js";
import { steps, amountText } from "../custom_components/barmate/frontend/steps.js";
import * as A from "../custom_components/barmate/frontend/art.js";

const cat = JSON.parse(fs.readFileSync(new URL("../custom_components/barmate/frontend/catalog.json", import.meta.url)));
const cases = JSON.parse(fs.readFileSync(new URL("./cases.json", import.meta.url)));
const by = (id) => cat.recipes.find((r) => r.id === id);
const full = Object.entries(cat.kinds).map(([kind, k]) => ({ id: kind, name: k.en, kind, size: k.size, left: k.size * 3 }));

test("kataloget hænger sammen", () => {
  assert.equal(new Set(cat.recipes.map((r) => r.id)).size, cat.recipes.length);
  for (const k of Object.values(cat.kinds)) { assert.ok(k.da && k.en && k.syn.length); for (const a of [...(k.alt || []), ...(k.from ? [k.from[0]] : [])]) assert.ok(cat.kinds[a]); }
  for (const r of cat.recipes) for (const [kind, n] of r.ing) { assert.ok(kind === "water" || cat.kinds[kind], `${r.id}: ${kind}`); assert.ok(n > 0); }
  for (const r of cat.recipes) { const zero = !r.ing.some(([k]) => cat.kinds[k]?.abv); assert.equal(r.tags.includes("zero"), zero, r.id); }
});
test("samme gæt som i Python", () => { for (const [name, kind] of cases.guess) assert.equal(L.guess(cat, name), kind, name); });
test("samme regnestykke som i Python", () => {
  for (const c of cases.plan) { const p = L.plan(cat, c.items, by(c.recipe), c.servings); assert.deepEqual({ ok: p.ok, missing: p.missing, used: p.used }, { ok: c.ok, missing: c.missing, used: c.used }, `${c.recipe} x${c.servings}`); }
});
test("samme madforslag som i Python", () => {
  for (const c of cases.plan) { const f = L.pairFood(cat, c.items, cat.recipes, c.dish); assert.deepEqual(f && [f.bottle && f.bottle.id, f.drinks.map((r) => r.id)], c.food, c.dish); }
  assert.ok(cases.plan.filter((c) => c.food).length > 40);
});
test("en linje bliver til en flaske", () => {
  assert.deepEqual(L.parseLine(cat, "3 x Aperol 70 cl 129 kr"), { name: "Aperol", kind: "aperol", size: 70, left: 210, price: 129 });
  assert.deepEqual(L.parseLine(cat, "- absolut 40% 1 l, 25% tilbage"), { name: "Absolut", kind: "vodka", size: 100, left: 25, abv: 40 });
  assert.equal(L.parseLine(cat, "2 stk lime").left, 2); assert.equal(L.parseLine(cat, "2 x Bols Blue 70 cl, ½ tilbage").left, 105);
  assert.equal(L.parseLine(cat, "7 Up 1.5 l").kind, "lemonade"); assert.equal(L.parseLine(cat, "  "), null); assert.equal(L.parseLine(cat, "12"), null);
});
test("alt på hylden: alle drinks kan laves", () => { for (const r of cat.recipes) assert.ok(L.plan(cat, full, r).ok, r.id); });
test("bartenderen kender alle opskrifter, når de er lavet rigtigt", () => {
  for (const r of cat.recipes) {
    const mix = r.ing.filter((i) => i[0] !== "water" && !["gar", "opt"].includes(i[2])).map((i) => (["sugar", "honey"].includes(i[0]) ? ["sugar_syrup", i[1] * 0.6] : [i[0], i[1]]));
    const x = L.taste(cat, cat.recipes, mix, { shake: r.how === "shake" ? 6 : 0, stir: r.how === "stir" });
    assert.equal(x.match, r.id); assert.equal(x.stars, 5, r.id);
  }
});
test("bartenderens reaktioner", () => {
  const mood = (mix, how) => L.taste(cat, cat.recipes, mix, how).say;
  assert.equal(mood([]), "empty"); assert.equal(mood([["gin", 5], ["tonic", 15]], { shake: 4, fizz: true }), "fizz"); assert.equal(mood([["cream", 4], ["lemon_juice", 4], ["vodka", 2]]), "curdled");
  assert.equal(mood([["gin", 10]]), "fire"); assert.equal(mood([["lime_juice", 6], ["vodka", 4]]), "sour"); assert.equal(mood([["sugar_syrup", 5], ["vodka", 5]]), "sweet"); assert.equal(mood([["whatever", 5]]), "empty");
});
test("ønsker på dansk og engelsk", () => {
  const top = (w) => L.suggest(cat, full, cat.recipes, [w]).map((x) => x.r);
  for (const w of ["uden alkohol", "alcohol-free please", "noget alkoholfrit med ananas"]) for (const r of top(w)) assert.ok(r.tags.includes("zero"), w);
  for (const r of top("noget friskt med gin, ikke for sødt")) { assert.ok(r.ing.some((i) => i[0] === "gin")); assert.ok(!r.tags.includes("sweet")); }
  for (const r of top("noget varmt uden kaffe")) { assert.ok(r.tags.includes("hot")); assert.ok(!r.ing.some((i) => i[0] === "coffee")); }
  assert.equal(top("Mojito")[0].id, "mojito"); assert.ok(L.suggest(cat, full, cat.recipes, ["uden alkohol"])[0].s > 0);
  assert.ok(L.suggest(cat, [], cat.recipes, ["gin"]).length === 0);
});
test("trin på begge sprog for alle drinks", () => {
  for (const lang of ["da", "en"]) { const t = translator(lang); for (const r of cat.recipes) for (const n of [1, 3]) {
    const list = steps(t, cat, r, L.plan(cat, full, r, n).lines, () => "", n); assert.ok(list.length >= 3, r.id); assert.ok(list.at(-1).last);
    for (const s of list) assert.doesNotMatch(s.text + s.note, /undefined|NaN|\{|\b[a-z]_[a-z]/, `${r.id}: ${s.text}`);
    for (const ing of r.ing) assert.doesNotMatch(amountText(t, cat, ing, n), /undefined|NaN|\{|u_/);
  } }
});
test("alt kan tegnes", () => {
  for (const k of Object.values(cat.kinds)) for (const left of [0, 1, k.size]) assert.doesNotMatch(A.thing(k, { size: k.size, left }), /undefined|NaN/);
  for (const r of cat.recipes) assert.doesNotMatch(A.drink(r), /undefined|NaN/);
  for (const m of ["idle", "love", "sick", "fire", "splash", "dizzy", "sour", "sweet", "bored", "puzzled", "shake"]) assert.doesNotMatch(A.keeper(m), /undefined|NaN/);
  for (const n of [1, 2, 7, 10]) assert.doesNotMatch(A.wheel(cat.recipes.slice(0, n), (r) => r.name), /undefined|NaN/);
});
test("skærmens tekst findes på begge sprog", () => {
  const src = ["barmate.js", "steps.js"].map((f) => fs.readFileSync(new URL(`../custom_components/barmate/frontend/${f}`, import.meta.url), "utf8")).join(""), t = translator("da");
  for (const [, key] of src.matchAll(/\bt\("([a-z0-9_]+)"/g)) assert.ok(t.has(key), key);
});
test("køb næste gang", () => { const less = full.filter((i) => i.kind !== "amaretto"); const buy = L.buyNext(cat, less, cat.recipes); assert.equal(buy[0].kind, "amaretto"); assert.ok(buy[0].ids.length >= 3); });
