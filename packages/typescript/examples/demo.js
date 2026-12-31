// Offline walkthrough: compare two exports, then stream a simulated answer.
// Nothing here contacts a server, a database or a model.
import { fileURLToPath } from "node:url";
import { Anchor, diff } from "../dist/index.js";

const example = (name) => fileURLToPath(new URL(name, import.meta.url));
const comparison = await diff(example("net.yaml"), example("regression.yaml"));
console.log(comparison);

const orders = [
  { status: "completed", amount: 100, refund: 20 },
  { status: "completed", amount: 60, refund: 0 },
  { status: "cancelled", amount: 80, refund: 0 },
];
for (const ignoreRefund of [false, true]) {
  const eur = orders
    .filter((order) => order.status === "completed")
    .reduce(
      (sum, row) => sum + row.amount - (ignoreRefund ? 0 : row.refund),
      0,
    );
  const result = {
    type: "result",
    answer: `EUR ${eur}`,
    sql: null,
    columns: [],
    rows: [],
    terms: ["order"],
    sources: [],
    metadata: {},
  };
  const client = new Anchor({
    apiKey: "synthetic",
    baseUrl: "http://localhost",
    fetch: async () =>
      new Response(`data: ${JSON.stringify(result)}\n\ndata: [DONE]\n\n`, {
        headers: { "Content-Type": "text/event-stream" },
      }),
  });
  for await (const event of client.stream("Net revenue?")) {
    if (event.type === "result")
      console.log(
        ignoreRefund ? "SIMULATED regression" : "SIMULATED agreed",
        event.answer,
      );
  }
}
