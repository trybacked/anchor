// Connect a database, add a document, build with your model and ask.
//
//   ANCHOR_API_KEY=...  ANCHOR_BASE_URL=http://localhost:8000
//   DATABASE_URL=postgresql://reader:...@host/db   (read-only role)
//   ANTHROPIC_API_KEY=... or OPENAI_API_KEY=...    (optional)
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();

// 1. Choose the model that writes the ontology. The key is stored encrypted
//    on your Anchor server and never returned.
const apiKey = process.env.ANTHROPIC_API_KEY ?? process.env.OPENAI_API_KEY;
if (apiKey) {
  const provider = process.env.ANTHROPIC_API_KEY ? "anthropic" : "openai";
  const model = process.env.ANCHOR_MODEL;
  if (!model)
    throw new Error("Set ANCHOR_MODEL to a model id of your provider.");
  await anchor.configureModels({ chat: { provider, model, apiKey } });
}

// 2. Register what to learn from.
let [source] = (await anchor.sources()).items;
if (!source) {
  const url = process.env.DATABASE_URL;
  if (!url) throw new Error("Set DATABASE_URL to register a source.");
  source = await anchor.connect({ url });
}
const policy = process.argv[2];
if (policy) await anchor.upload(policy);

// 3. Build. Without a model the engine falls back to deterministic rules.
const build = await anchor.build({ sourceId: source.id }).wait();
if (build.status !== "ready") throw new Error(`Build ${build.status}`);
console.log(`Published ${build.digest} (${build.mode})`);

// 4. Use the vocabulary.
const { items } = await anchor.terms({ limit: 5 });
console.log("Terms:", items.map((term) => term.name).join(", "));
if (build.mode === "llm") {
  const { answer } = await anchor.ask("What is our net revenue?");
  console.log(answer);
}
