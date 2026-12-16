-- Only in a fresh, dedicated demo database. A second run fails without writes.
BEGIN;
CREATE TABLE public.orders (
  id integer PRIMARY KEY,
  status text NOT NULL,
  amount integer NOT NULL,
  refund integer NOT NULL
);
INSERT INTO public.orders VALUES
  (1, 'completed', 100, 20),
  (2, 'completed', 60, 0),
  (3, 'cancelled', 80, 0);
COMMIT;
