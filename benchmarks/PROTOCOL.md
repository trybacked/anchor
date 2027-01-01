# Protocol

Written on 2026-12-31, before any agent answered a question of the test set. Nothing below
was changed afterwards. Deviations, if any, are listed in the results.

## Question

Does an agent that looks things up in Anchor through MCP answer business questions better
than the same agent with (a) nothing but the database schema, (b) a memory, (c) a complete,
well-structured context in its prompt?

## What is compared

Four arms. Same model, same questions in the same order, same read-only SQL tool, same
instructions for answering. Only the source of knowledge about the organization changes.

| arm | the agent gets |
|---|---|
| none | the database schema |
| memory | the schema, plus search and list tools over the real open-source Mem0 2.2.1, which has read every internal document |
| context | the schema and every internal document, complete, in the prompt |
| anchor | the MCP tools of Anchor. No schema and no documents in the prompt |

Anchor's own `ask_question` tool is left out: it would answer with a model on the server,
and the comparison is about knowledge, not about a second model.

## Organizations

Eight, in eight sectors. None was written by someone who knows how Anchor works or how it did:

- four from Defog's public benchmark (finance, automotive retail, healthcare, payments):
  their questions, their data, their definitions, their reference SQL. 60 questions. Four
  others were left out for defects of the reference, listed in each `organization.json`;
- four written for this test by independent authors who were told nothing about Anchor
  (logistics, hospitality, software, manufacturing, the last one in Italian). 64 questions
  in seven categories, with older and newer versions of the same rules, internal jargon,
  irrelevant pages, and terms that nobody defined.

Anchor was corrected only with a ninth organization, the "pilot", which is not counted.
Its code was frozen at commit 2382a4722f11 of a local branch before the test.

## Agents

Two models of different size, Claude Sonnet and Claude Haiku. One session for each
combination of organization, arm and model: 8 x 4 x 2 = 64 sessions, 992 answers.

## Building the ontology and the memory

The model behind both is played by Claude Sonnet agents that see only the requests the two
programs send, never the questions. Both use the same embedding model.

## Scoring

No model judges the answers. A query is right when its result equals the reference result
(column names and order are free, extra columns are allowed, a rate may be a fraction or a
percentage, tolerance one part in a thousand). A text is right when it states an accepted
answer. "Not defined" is right only when the organization defines the term nowhere.

- **accuracy**: right answers over all questions;
- **wrong with confidence**: an answer was given and it is wrong. An abstention is not
  right, but it does not mislead anyone.

## Hypotheses, fixed in advance

1. Anchor is more accurate than nothing. Expected: yes, by a wide margin.
2. Anchor is more accurate than memory.
3. Anchor is more accurate than full context. Expected on organizations this small: no
   difference. A complete context cannot know less than an ontology made from it.
4. On questions that need no knowledge of the organization, all arms are equal.
5. In one group that holds all eight companies, the cost of the full context grows with the
   organization, while the cost of Anchor does not.

Tests: exact McNemar on paired answers for each comparison, with Holm's correction over the
three comparisons of hypotheses 1 to 3; 95% intervals from a bootstrap that resamples whole
sessions (organization and model), because answers of one session are not independent.
A difference within plus or minus 5 points whose interval stays inside plus or minus 10 is
called "about equal". Everything else that is reported is exploratory and says so.

---

# Second round

Written on 2026-12-31 after the first round was scored and before any agent answered a
question of the second. The first round is reported as it came out: it did not show an
advantage for Anchor, and it showed two weaknesses.

## What changed in between

Anchor was changed because of what the first round showed: the code is commit bd1cc09ea331 of
the local branch. Parts of an organization keep their own vocabulary, rules that always apply
always come along, a small ontology is handed over whole in one call (`get_overview`), and
the MCP server has three tools instead of eight. The questions of the first round were used
to develop these changes, so results on them prove nothing about the new version. That is
why there is a second round with new questions.

## New questions

64, 16 for each of the four companies with rich documents (logistics, hospitality, software,
manufacturing in Italian). Written by other independent agents who saw only the company's
documents and database: not Anchor, not the first questions. Four more agents, with every
document of a company in front of them, answered all 64 on their own before the test: they
agreed with the references on 59. In four of the other cases the numbers were equal and only
the label differed (plant code or plant name), in one a longer sentence contained the right
name. Fourteen references were widened to accept any label where the question leaves it open,
and two lists of rejected texts lost one entry each. After that, 64 of 64.

## Two sizes

- **small**: each company alone, with its 7 or 8 documents. Arms: full context and Anchor.
- **large**: one group with all eight companies in one database (74 tables) and 338
  documents. 304 of them are everyday papers of the four companies (minutes, procedures,
  memos), written for this test by independent agents so that the official documents are a
  tenth of the whole, as on a real shared drive. About 700,000 characters.

Arms in the large organization, all on the same database and questions:

| arm | the agent gets |
|---|---|
| curated context | the schema and only the 34 official documents, complete, in the prompt: somebody who knows the company picked them out of 338 |
| memory | the schema, and Mem0 with 2,259 facts from all documents, each filed under its company; search and list can be limited to one company |
| files | the schema, and all 338 documents as files to list, search (like grep) and read |
| anchor | the MCP tools of Anchor. No schema and no documents in the prompt |

All 338 documents in the prompt do not fit in the 200,000 token window of the two models.
For the everyday papers, memory and Anchor were given the same notes, written by the authors
of the papers, so that neither depends on how well a model read them.

## Hypotheses

1. Small: Anchor is about as accurate as full context, and an agent reads about as much.
2. Large: Anchor is at least as accurate as memory, and an agent reads less.
3. Large: Anchor is about as accurate as a context curated by hand, and as files.
4. What an agent reads from Anchor for one question does not depend on the size of the
   organization.

Two models, 16 questions in a session: 16 sessions small and 32 large, 768 answers. Scoring,
tests and the meaning of "about" are those of the first round, with Holm's correction over
the three comparisons in the large organization. Reading is counted in characters: the
prompt plus everything the knowledge tools returned.

---

# Third round

Written on 2026-12-31 after the second round was scored and before any agent answered a
question of the third. In the second round nearly every arm answered nearly everything, so
it could not tell them apart: with 128 pairs, a difference below 5 points cannot be seen.
This round asks harder questions, and tests the version of Anchor that is delivered.

## What changed in between

Only Anchor's code: commit 110b13031fda of the local branch. The second round had shown one kind
of miss (a rule that nobody had linked to the measure it changes). A look-up now follows a
definition to the measures, rules and coded tables behind it, ranks by what is asked and not
by the name of the company, and no longer joins tables of different companies. The ontology
was built again from the same documents with the same replies; only 14 of 455 requests were
new, and Claude Sonnet agents answered them without seeing any question. The large memory,
the documents, the database and the other arms are those of the second round. Whatever this
round shows, engine and MCP server are not changed after it.

## New questions

64, 16 for each of the same four companies, by four new agents who saw only one company's
documents, database and ten of its everyday papers, and nothing about the arms:

- **combined** (32, answered with a query): the right answer needs at least two statements
  written in different places. Who knows only one of them gets a visibly different result;
  a check with such a query is part of every reference;
- **everyday** (32, answered with a short text): the answer is a fact from an everyday paper.
  The papers were drawn at random, eight for each company. The fact is always among the notes
  that memory and Anchor were both given, so this measures finding it, not having it.

Four other agents, with all 83 or 84 documents of a company in front of them, answered the
questions on their own: 64 of 64 agreed with the references. For that, one rule of the
grader for texts was made fairer before any answer was graded: when an answer also mentions
a rejected text, the first of the two counts. No score of the earlier rounds moved.

## Arms and sessions

The large organization of the second round, with the same four arms: curated context (the 34
official documents), memory, files, Anchor. Two models, four sessions of 16 questions for
each arm and model, half combined and half everyday, four for each company: 32 sessions, 512
answers.

## Hypotheses

1. Anchor is more accurate than memory over all questions.
2. Anchor is about as accurate as files over all questions, and an agent reads less.
3. On combined questions, Anchor is about as accurate as the curated context.
4. A curated context cannot answer everyday questions. That is so by construction, and it is
   shown only to say what "well structured context" leaves out when somebody has to choose.

Holm's correction is over comparisons 1 to 3. Secondary: the same comparisons over the large
organization of the second and third round together, where the version of Anchor differs.
