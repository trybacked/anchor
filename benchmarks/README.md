# When does an ontology help an agent?

Anchor promises agents a shared understanding of a business. This is the test of that promise:
the same agents, the same questions and the same database, with one thing that changes: where the
agent finds out how the organization works.

2,656 answers, eight companies in eight sectors, three rounds, each with its rules
[written down before it started](PROTOCOL.md). Every question was put to two Claude models, a small
one (Haiku) and a large one (Sonnet), so the counts below are answers. A query is graded by running
it and comparing the result, a short text by comparing it with the accepted ones, never by asking a
model. All of it is in this directory and can be graded again in a few seconds, without a key.

## The short answer

**Knowing the business decides almost everything. How that knowledge is served decides little
about accuracy, and a lot about what it takes to keep it going.**

- Without knowledge 104/248 answers were right. With any form of it, 236/248 or more.
- **Anchor is not more accurate than a well-structured context. It equals it**: 190/192 against
  188/192 on what the official documents of a large organization say.
- Against a memory (Mem0) in the large organization, Anchor did better with the small model
  (122/128 against 112/128) and the same with the large one (126/128 and 127/128).
- An agent that can search all the files itself is as good as Anchor, or slightly better: 253/256
  against 248/256.
- The first version tested, 0.3, was **worse** than its opponents in a group of companies: 117/128
  against 123/128. That is why the current one exists.

## When it is worth it

| | |
| --- | --- |
| **Several agents, models or teams must give the same answer** | The small and the large model agreed on 97% of the questions with Anchor and on 88% with the memory. With the documents in the prompt or the files it was 98%, but every agent must have them all. |
| **Hundreds of documents, and nobody to pick the right ones** | All 338 documents of the test are 701,000 characters, about 240,000 tokens, and do not fit in a 200,000-token window. With the 34 official ones in the prompt, 0/64 answers about the others were right. |
| **Several companies or departments that use the same words** | Definitions are kept apart, and a question about one part is answered from that part. |
| **Few questions in each conversation** | For one question an agent reads about 21,000 characters with Anchor, 146,000 with a curated context. |
| **An organization that grows** | From 8 to 200 companies a look-up stays at 5,800 characters and finds the same things. |
| **Somebody will ask where a number comes from** | Definitions, SQL and rules come with the document they were taken from. |

## When it is not

| | |
| --- | --- |
| **One small company with a few pages of documentation** | Put the documents in the prompt. Both got 128/128, and both read about 30,000 characters. |
| **Agents that can open and search every file** | They are as accurate or slightly better, with the small model too, and there is nothing to build. For one question they read more: 49,000 characters against 21,000. |
| **Long conversations with many questions** | From about 15 questions on, a curated context that fits is read once and costs less. |
| **Questions the schema already answers** | "How many orders in March?" was right 82/92 times with no knowledge at all. |
| **Documents that are missing or wrong** | An ontology knows what they say, and nothing else. |

## What was compared

| Arm | What the agent gets |
| --- | --- |
| Schema only | The commented database schema. |
| Documents in the prompt | The schema and every document, complete. In the large organization: the 34 official documents, picked by somebody who knows the company. |
| Memory | The schema, and the real open-source Mem0 2.2.1 with the facts of all documents, hybrid search, filed by company. |
| Files | The schema, and tools to list, search (like `grep`) and read every document. Large organization only. |
| Anchor | The tools of [`anchor-mcp`](../docs/mcp.md). No schema and no documents in the prompt. |

Four companies come from Defog's public benchmark (finance, car retail, dermatology, payments).
Four were written for this test by agents who knew nothing about Anchor (freight, hotels,
software, and precision parts in Italian), with rules that changed, nicknames, exclusions written
elsewhere and terms that nobody defined. The *large organization* is all eight in one database
of 74 tables, with 304 everyday papers added to the official documents.

| Round | Questions | Anchor | What it showed |
| --- | --- | --- | --- |
| First | 124, one company at a time, and 64 about the group | 0.3 | Equal alone, worse in the group. |
| Second | 64 new ones, small and large | 0.4, rewritten | Equal to context and files. |
| Third | 64 new and harder ones | 0.4, as delivered | 64/64 on facts that must be combined; 58/64 on facts from everyday papers, where searching the files got 63/64. |

[RESULTS.md](RESULTS.md) has every table, with intervals and tests.

## The arithmetic

**An ontology cannot know more than the documents it is made from.** Whatever an agent can work
out from the ontology, it could have worked out from the complete documents (information theory
calls this the data-processing inequality). Against a complete context the best possible result
is a draw, and a draw is what was measured. The advantage can only come from the cases where the
complete documents are not in front of the agent: they do not fit, nobody selected them, or
nobody keeps them up to date in every prompt.

**Reading.** In the large organization, in characters, for *n* questions in one conversation:

| | |
| --- | --- |
| Curated context | 145,800 |
| Anchor | 12,700 + 8,600 *n* |
| Files | 40,300 + 8,500 *n* |
| Memory | 40,400 + 10,700 *n* |

Anchor and the context cross at about 15 questions. The context's constant grows with every
document; Anchor's numbers do not. Files and memory start higher because they need the schema in
the prompt, and Anchor brings the tables with each look-up.

**How small a difference can be seen.** With 128 pairs, two arms must differ on at least six
questions, all in the same direction, before chance is unlikely (*p* < 0.05). That is about 5
points. Smaller differences may exist and were not measured.

## What this does not prove

- **One clean database.** Every question could be answered inside one PostgreSQL database whose keys
  agree. Data spread over several systems, where the same customer goes by different names and
  codes, was not tested.
- **Anchor against memory is not settled.** Over both rounds it is +3.5 points, 12 questions to 3,
  *p* = 0.035, and 0.07 after correcting for the two comparisons. The gain with the small model
  is clearer (*p* = 0.013), but looking at one model alone was not planned.
- **Only Claude models**, through agents that work in a shell. Try yours: see below.
- **The builder was a model too.** Claude Sonnet agents answered the requests of the build and of
  Mem0. They saw one request at a time and never a question.
- **The everyday papers are synthetic** and written by a small model. The notes on them, given
  identically to Mem0 and Anchor, are their authors' own: this measures finding a fact, not
  extracting it.
- **A small embedding model** was used for both. A better one should help both.
- **`ask_question` was not tested**, because it would add a second model.
- The three rounds use the same four rich companies. Questions were always new, and new authors
  wrote them, but the companies were known while Anchor was being improved.
- Sessions held 16 questions and agents were told to work economically.
- Reading counts each character once. A real conversation sends it again at every turn, mostly
  from the provider's cache.

Two rules of the grader were corrected along the way: close numbers no longer take each other's
row (found in the first round, it changed one answer, in favor of the memory), and a text that also mentions a
wrong answer is judged by what it says first (decided before the third round, it changed no
earlier score). Two questions of the third round accept the right text in another
language only in the *lenient* column. Some sessions were started again after they were cut off by
usage limits. One agent, which had the documents in its prompt, looked around in the
temporary directory of the machine; nothing about the test was there.

## Check it yourself

From this directory, with [uv](https://docs.astral.sh/uv/). PostgreSQL comes in a Python package
and runs from a local folder, `.bench`; it refuses to run as root.

```sh
uv run anchor-bench score
uv run anchor-bench rebuild
uv run anchor-bench report --check
uv run anchor-bench grow
```

`score` grades every recorded answer again. `rebuild` builds all five ontologies from the
documents and the recorded replies of the model, 558 requests, and confirms that they are the
ones the agents used. `grow` measures look-ups while companies join the group. None of these
calls a model.

### With your own agents

`seats` prepares one directory for each agent, with a task and a small program. Point Claude Code,
Codex, Cursor or a colleague at each of them. Keep the run outside this repository, because the
reference answers are in it:

```sh
uv run anchor-bench seats ../../my-run --companies software --arms context,anchor
```

### With your own key

`run` lets any model work through its API: OpenAI, Anthropic or a compatible endpoint, with the
key in the environment. It costs money and stops at `--max-tokens`.

```sh
uv run anchor-bench run ../../my-run --model <model id> --companies software --arms context,anchor
```

Add `--size large` for the large organization and `--extra memory` after `uv run` for the `memory`
arm. `--workspace` makes the Anchor arm read your own workspace instead of the stored ontologies.

## Layout

```
PROTOCOL.md      what was decided before each round
RESULTS.md       every table, generated from the evidence
evidence/        every call of every session, the verdicts, growth and load
organizations/   data, documents, papers, questions and reference answers
ontologies/      the ontologies the agents used, and the model replies that rebuild them
pilot/           the company Anchor was calibrated on before the first round; never counted
src/             the bench: grading, statistics, sessions, tools, command line
tests/           its tests: uv run pytest
```

Reference answers are in the repository so that everybody can check them. Whoever tests a new
model should keep that in mind.
