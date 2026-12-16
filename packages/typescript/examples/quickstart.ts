import Anchor from "@trybacked/anchor";

const anchor = new Anchor();
const { items } = await anchor.sources();
let source = items[0];

if (!source) {
  const url = process.env.DATABASE_URL;
  if (!url) throw new Error("Set DATABASE_URL to register the demo source.");
  source = await anchor.connect({ url });
}

console.log(`Connected: ${source.database}`);
const { ready } = await anchor.readiness();
if (ready) {
  const page = await anchor.terms({ limit: 5 });
  console.log("Published terms:", page.items.map((term) => term.name));
} else {
  console.log("No ontology published yet. Configure models before building.");
}
