"""The ontology files shipped with the TypeScript SDK are real engine documents."""

from pathlib import Path

import pytest

import anchor_engine
from anchor_engine.ontology import check, to_yaml

EXAMPLES = Path(__file__).resolve().parents[2] / "packages" / "typescript" / "examples"


@pytest.mark.parametrize("name", ["net.yaml", "regression.yaml"])
def test_examples_are_canonical_engine_documents(name):
    text = (EXAMPLES / name).read_bytes()
    ontology = anchor_engine.from_yaml(text)
    check(ontology)
    # Byte-identical to what the engine writes, so the diff tool is tested on real output.
    assert to_yaml(ontology) == text
    assert ontology.metric("net_revenue").verified
