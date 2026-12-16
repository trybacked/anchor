# Synthetic store

`init.sql` is a one-time bootstrap for a fresh, isolated PostgreSQL Docker
volume. It changes cluster-wide access to `postgres` and `template1`. Do not
run it on a shared cluster. Have the Docker init shell run it as the bootstrap
administrator with the psql variable `reader_password` set to a nonempty,
random secret. Do not also auto-run the SQL as a separate entrypoint script.

The script creates `anchor_demo` if needed and grants `anchor_reader` read
access to six synthetic tables: `customers`, `products`, `orders`,
`order_items`, `payments` and `refunds`. For a service named `demo`, allow
`demo:5432` and follow the [source instructions](../docs/sources.md).

Ask: **What is net revenue for completed orders after refunds?**

Run `reference.sql` as `anchor_reader` in `anchor_demo`. The expected result
is **140.00**: completed payments total 100 + 70, less two refunds of 10 and
20. The pending payment is excluded. Grouping refunds by payment first avoids
counting the same payment twice.

From the repository root, run the checks with a temporary local PostgreSQL
cluster (no Docker required):

    uv run --no-project --with pytest --with "psycopg[binary]" --with pgserver python -m pytest -q tests/test_source.py

Omit `--with pgserver` to run only unit tests when no compatible wheel is available.
