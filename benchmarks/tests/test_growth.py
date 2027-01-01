"""More companies change neither what a look-up finds nor how long it is."""

from anchor_bench.embedding import LocalEmbedder
from anchor_bench.growth import grow, index_of, measure
from anchor_bench.organizations import GROUP, group_documents, load_all
from anchor_bench.rebuild import stored
from anchor_bench.tools import passages


def test_a_group_of_sixteen_companies_answers_like_one_of_eight():
    ontology, embedder = stored(GROUP), LocalEmbedder()
    base = passages(ontology, group_documents())
    found = []
    for copies in (0, 1):
        grown, pages = grow(ontology, base, copies)
        names = [domain.name for domain in grown.domains]
        assert len(set(names)) == 8 * (copies + 1)
        found.append(measure(index_of(grown, pages, embedder), load_all("third"), embedder))
    alone, grown = found
    assert grown.entries > 1.9 * alone.entries
    assert abs(grown.found - alone.found) <= 2
    assert abs(grown.characters - alone.characters) < 0.02 * alone.characters
