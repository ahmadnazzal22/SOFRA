/**
 * Deterministic conversation NLU tests.
 *
 * The conversation module is TypeScript with no bundler at test time, so this
 * file transpiles the two pure modules and runs them under node:test. It needs
 * no server, database, model or new dependency (typescript is already here).
 *
 *   node --test scripts/test-conversation-intent.mjs
 */
import assert from "node:assert/strict";
import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import test, { after } from "node:test";
import ts from "typescript";

const root = new URL("..", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
const outDir = join(root, "scripts", ".intent-test");

async function build() {
  await rm(outDir, { recursive: true, force: true });
  await mkdir(outDir, { recursive: true });
  for (const name of ["arabic-query", "conversation-intent"]) {
    const source = await readFile(join(root, "app", "lib", `${name}.ts`), "utf8");
    const js = ts.transpileModule(source, {
      compilerOptions: {
        target: ts.ScriptTarget.ES2022,
        module: ts.ModuleKind.ES2022,
      },
    }).outputText;
    await writeFile(join(outDir, `${name}.mjs`), js.replaceAll('"./arabic-query"', '"./arabic-query.mjs"'));
  }
  const intent = await import(pathToFileURL(join(outDir, "conversation-intent.mjs")).href);
  const arabic = await import(pathToFileURL(join(outDir, "arabic-query.mjs")).href);
  return { intent, arabic };
}

const { intent, arabic } = await build();
after(async () => {
  await rm(outDir, { recursive: true, force: true });
});

test("normalization removes tatweel, diacritics and word-final ta marbuta", () => {
  assert.equal(arabic.normalizeArabic("بـــدي شاورمَة"), "بدي شاورمه");
  assert.equal(arabic.normalizeArabic("أحمد"), arabic.normalizeArabic("احمد"));
});

test("common Jordanian fillers do not become catalog keywords", () => {
  const cases = [
    ["بدي شاورما دجاج", "شاورما دجاج"],
    ["بدي اطلب شاورما من عندكم", "شاورما"],
    ["جيبلي منسف", "منسف"],
    ["بدي آكل اشي زاكي", ""],
    ["معي ٥ ليرات بدي وجبة", ""],
  ];
  for (const [message, expected] of cases) {
    assert.equal(arabic.parseRequest(message).query, expected, message);
  }
});

test("Arabic greeting is read as a greeting, not a catalog search", () => {
  for (const message of ["مرحبا", "هلا", "هلا والله", "كيفك", "صباح الخير", "السلام عليكم"]) {
    assert.equal(intent.interpretMessage(message).action, "greet", message);
  }
});

test("thanks is read as thanks", () => {
  for (const message of ["شكرا", "مشكور", "يعطيك العافية", "thanks"]) {
    assert.equal(intent.interpretMessage(message).action, "thanks", message);
  }
});

test("an order with no item asks what to order", () => {
  for (const message of ["بدي اطلب", "أطلب", "بدي اوردر"]) {
    assert.equal(intent.interpretMessage(message).action, "order", message);
  }
});

test("a vague food request offers options instead of guessing a dish", () => {
  for (const message of ["بدي آكل اشي", "جوعان بدي شي", "شو عندكم"]) {
    assert.equal(intent.interpretMessage(message).action, "browse", message);
  }
});

test("change of mind keeps only the latest choice", () => {
  const parsed = arabic.parseRequest("بدي بيتزا لا خليني برجر");
  assert.equal(parsed.query, "برجر");
  assert.equal(intent.interpretMessage("بدي بيتزا لا خليني برجر").action, "search");
});

test("money in Jordanian words becomes a budget, a bare count does not", () => {
  assert.equal(arabic.parseRequest("معي 5 ليرات بدي برجر").maxPrice, 5);
  assert.equal(arabic.parseRequest("بدي ٢ شاورما").maxPrice, null);
  assert.equal(arabic.parseRequest("بدي برجر تحت 3").maxPrice, 3);
});

test("composite and follow-up messages keep the right action", () => {
  assert.equal(intent.interpretMessage("وين طلبي؟").action, "track");
  assert.equal(intent.interpretMessage("تأخر طلبي كتير").action, "complain");
  assert.equal(intent.interpretMessage("احسبلي المجموع").action, "checkout");
  assert.equal(intent.interpretMessage("سلتي").action, "cart");
  assert.equal(intent.interpretMessage("اعرض منيو برجر ميكرز").action, "menu");
});

test("English and mixed input keep working", () => {
  assert.equal(intent.interpretMessage("hello").action, "greet");
  assert.equal(intent.interpretMessage("where is my order?").action, "track");
  const parsed = arabic.parseRequest("I want a burger under 5");
  assert.equal(parsed.maxPrice, 5);
  assert.equal(parsed.query, "burger");
});

test("an unknown word is searched against real data, never answered from memory", () => {
  // A dish name the parser does not know still goes to the catalog. The reply
  // can then say "no match" only because a real search returned nothing.
  assert.equal(intent.interpretMessage("xyzzypq").action, "search");
});
