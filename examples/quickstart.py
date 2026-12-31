"""Connect a database, add a document, build with your model and ask.

Against the local stack (docker compose up -d --wait):

    export ANCHOR_BASE_URL=http://localhost:8000
    export ANCHOR_API_KEY=...       # the workspace key, see docs/quickstart.md
    export DATABASE_URL=...         # a read-only PostgreSQL URL
    export ANTHROPIC_API_KEY=...    # or OPENAI_API_KEY
    export ANCHOR_MODEL=<model id>  # any chat model of that provider
    python examples/quickstart.py

Without a provider key the build is deterministic and the question is skipped.
"""

import os
from pathlib import Path

from anchor import Anchor

POLICY = Path(__file__).parent / "store" / "policy.pdf"


def main() -> None:
    with Anchor() as anchor:
        # 1. Choose the model. The key is stored encrypted on your server, never returned.
        provider = "anthropic" if os.environ.get("ANTHROPIC_API_KEY") else "openai"
        api_key = os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if api_key:
            model = os.environ["ANCHOR_MODEL"]
            anchor.configure_models(chat={"provider": provider, "model": model, "api_key": api_key})

        # 2. Register what to learn from: a database and the documents that explain it.
        sources = anchor.sources().items
        source = sources[0] if sources else anchor.connect(os.environ["DATABASE_URL"])
        document = anchor.upload(POLICY)
        print(f"Source {source.database}, document {document.name} ({document.pages} page)")

        # 3. Build once. Rebuild after the schema or the documents change.
        build = anchor.build(source.id).wait(timeout=1800)
        if build.status != "ready":
            raise SystemExit(f"Build {build.status}: {build.error}")
        print(f"Published {build.digest} in {build.mode} mode")

        # 4. Use the shared vocabulary.
        for metric in anchor.metrics().items:
            print(f"  {metric.name}: {metric.formula or metric.description}")
        if build.mode == "llm":
            print(anchor.ask("What is net revenue for completed orders after refunds?").answer)


if __name__ == "__main__":
    main()
