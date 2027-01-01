# The made-up store

Six small tables and the policy that explains how revenue is counted. Nothing in it is real.

| File | |
| ---- | --- |
| `store/sqlite.sql` | The tables for SQLite. `anchor example` writes them in `store.db` |
| `store/init.sql` | The same for PostgreSQL, with a role that can only read |
| `store/policy.md`, `store/policy.pdf` | The policy, twice: as text and as a PDF |
| `store/reference.sql` | Net revenue written by a person. It gives 140 |

The tables alone do not say that pending orders are left out and refunds subtracted. The policy does: that is what the example shows.
