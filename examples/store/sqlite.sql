-- The synthetic store for SQLite, used by examples/local_engine.py.
-- Same six tables and rows as init.sql, which sets up the PostgreSQL demo.
CREATE TABLE customers (
    customer_id integer PRIMARY KEY,
    name text NOT NULL,
    country text NOT NULL
);
CREATE TABLE products (
    product_id integer PRIMARY KEY,
    name text NOT NULL,
    unit_price numeric(10,2) NOT NULL CHECK (unit_price >= 0)
);
CREATE TABLE orders (
    order_id integer PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES customers (customer_id),
    ordered_on date NOT NULL,
    status text NOT NULL CHECK (status IN ('completed', 'pending', 'cancelled'))
);
CREATE TABLE order_items (
    order_id integer REFERENCES orders (order_id),
    product_id integer REFERENCES products (product_id),
    quantity integer NOT NULL CHECK (quantity > 0),
    unit_price numeric(10,2) NOT NULL CHECK (unit_price >= 0),
    PRIMARY KEY (order_id, product_id)
);
CREATE TABLE payments (
    payment_id integer PRIMARY KEY,
    order_id integer NOT NULL REFERENCES orders (order_id),
    amount numeric(10,2) NOT NULL CHECK (amount > 0)
);
CREATE TABLE refunds (
    refund_id integer PRIMARY KEY,
    payment_id integer NOT NULL REFERENCES payments (payment_id),
    amount numeric(10,2) NOT NULL CHECK (amount > 0)
);

INSERT INTO customers VALUES (1, 'Mira', 'IT'), (2, 'Lin', 'FR'), (3, 'Alex', 'DE');
INSERT INTO products VALUES (1, 'Lamp', 60), (2, 'Tray', 20), (3, 'Clock', 70);
INSERT INTO orders VALUES
    (101, 1, '2026-01-03', 'completed'),
    (102, 2, '2026-01-04', 'completed'),
    (103, 1, '2026-01-05', 'pending'),
    (104, 3, '2026-01-06', 'cancelled');
INSERT INTO order_items VALUES
    (101, 1, 1, 60), (101, 2, 2, 20), (102, 3, 1, 70),
    (103, 2, 1, 20), (104, 1, 1, 60);
INSERT INTO payments VALUES (1, 101, 100), (2, 102, 70), (3, 103, 20);
INSERT INTO refunds VALUES (1, 1, 10), (2, 1, 20);
