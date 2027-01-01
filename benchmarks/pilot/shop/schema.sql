CREATE TABLE customers (
  id integer PRIMARY KEY,
  email text NOT NULL,
  country char(2) NOT NULL,
  created_at date NOT NULL,
  tier char(1) NOT NULL, -- S, G, P
  is_test boolean NOT NULL DEFAULT false
);
CREATE TABLE products (
  id integer PRIMARY KEY,
  sku text UNIQUE NOT NULL,
  title text NOT NULL,
  family text NOT NULL,
  list_price numeric(10,2) NOT NULL
);
CREATE TABLE orders (
  id integer PRIMARY KEY,
  customer_id integer NOT NULL REFERENCES customers(id),
  ordered_at timestamp NOT NULL,
  shipped_at timestamp,
  channel text NOT NULL, -- web, app, mkt
  status text NOT NULL -- open, shipped, cancelled, returned
);
CREATE TABLE order_lines (
  order_id integer NOT NULL REFERENCES orders(id),
  line_no integer NOT NULL,
  product_id integer NOT NULL REFERENCES products(id),
  quantity integer NOT NULL,
  unit_price numeric(10,2) NOT NULL,
  discount numeric(10,2) NOT NULL DEFAULT 0,
  PRIMARY KEY (order_id, line_no)
);
CREATE TABLE refunds (
  id integer PRIMARY KEY,
  order_id integer NOT NULL REFERENCES orders(id),
  amount_cents integer NOT NULL,
  reason_code text NOT NULL, -- R1..R5
  refunded_at date NOT NULL
);
CREATE TABLE warehouse_moves (
  id integer PRIMARY KEY,
  product_id integer NOT NULL REFERENCES products(id),
  site text NOT NULL,
  delta integer NOT NULL,
  moved_at timestamp NOT NULL
);
