CREATE TABLE cars (
  id SERIAL PRIMARY KEY,
  make TEXT NOT NULL, -- manufacturer of the car
  model TEXT NOT NULL, -- model name of the car
  year INTEGER NOT NULL, -- year of manufacture
  color TEXT NOT NULL, -- color of the car
  vin_number VARCHAR(17) NOT NULL UNIQUE, -- Vehicle Identification Number
  engine_type TEXT NOT NULL, -- type of engine (e.g., V6, V8, Electric)
  transmission TEXT NOT NULL, -- type of transmission (e.g., Automatic, Manual)
  cost NUMERIC(10, 2) NOT NULL, -- cost of the car
  crtd_ts TIMESTAMP NOT NULL DEFAULT NOW() -- timestamp when the car was added to the system
);

CREATE TABLE salespersons (
  id SERIAL PRIMARY KEY,
  first_name TEXT NOT NULL,
  last_name TEXT NOT NULL,
  email VARCHAR(255) NOT NULL UNIQUE,
  phone VARCHAR(20) NOT NULL,
  hire_date DATE NOT NULL,
  termination_date DATE,
  crtd_ts TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE customers (
  id SERIAL PRIMARY KEY,
  first_name TEXT NOT NULL,
  last_name TEXT NOT NULL,
  email VARCHAR(255) NOT NULL UNIQUE,
  phone VARCHAR(20) NOT NULL,
  address TEXT NOT NULL,
  city TEXT NOT NULL,
  state TEXT NOT NULL,
  zip_code VARCHAR(10) NOT NULL,
  crtd_ts TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE sales (
  id SERIAL PRIMARY KEY,
  car_id INTEGER NOT NULL REFERENCES cars(id),
  salesperson_id INTEGER NOT NULL REFERENCES salespersons(id),
  customer_id INTEGER NOT NULL REFERENCES customers(id),
  sale_price NUMERIC(10, 2) NOT NULL,
  sale_date DATE NOT NULL,
  crtd_ts TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE inventory_snapshots (
  id SERIAL PRIMARY KEY,
  snapshot_date DATE NOT NULL,
  car_id INTEGER NOT NULL REFERENCES cars(id),
  is_in_inventory BOOLEAN NOT NULL,
  crtd_ts TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE payments_received (
  id SERIAL PRIMARY KEY,
  sale_id INTEGER NOT NULL REFERENCES sales(id),
  payment_date DATE NOT NULL,
  payment_amount NUMERIC(10, 2) NOT NULL,
  payment_method TEXT NOT NULL, -- values: cash, check, credit_card, debit_card, financing
  crtd_ts TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE payments_made (
  id SERIAL PRIMARY KEY,
  vendor_name TEXT NOT NULL,
  payment_date DATE NOT NULL,
  payment_amount NUMERIC(10, 2) NOT NULL,
  payment_method TEXT NOT NULL, -- values: check, bank_transfer, credit_card
  invoice_number VARCHAR(50) NOT NULL,
  invoice_date DATE NOT NULL,
  due_date DATE NOT NULL,
  crtd_ts TIMESTAMP NOT NULL DEFAULT NOW()
);


-- cars

COMMENT ON COLUMN cars.id IS 'Primary key for the cars table';
COMMENT ON COLUMN cars.make IS 'Manufacturer of the car';
COMMENT ON COLUMN cars.model IS 'Model name of the car';
COMMENT ON COLUMN cars.year IS 'Year of manufacture';
COMMENT ON COLUMN cars.color IS 'Color of the car';
COMMENT ON COLUMN cars.vin_number IS 'Vehicle Identification Number';
COMMENT ON COLUMN cars.engine_type IS 'Type of engine (e.g., V6, V8, Electric)';
COMMENT ON COLUMN cars.transmission IS 'Type of transmission (e.g., Automatic, Manual)';
COMMENT ON COLUMN cars.cost IS 'Cost of the car';
COMMENT ON COLUMN cars.crtd_ts IS 'Timestamp when the car was added to the system';
COMMENT ON COLUMN salespersons.id IS 'Unique identifier for each salesperson';
COMMENT ON COLUMN salespersons.phone IS 'First 3 digits in brackets is the area code. Format: (123)-456-7890';
COMMENT ON COLUMN salespersons.crtd_ts IS 'Timestamp when the salesperson record was created';
COMMENT ON COLUMN customers.id IS 'Primary key for the customers table';
COMMENT ON COLUMN customers.crtd_ts IS 'Timestamp when the customer record was created';
COMMENT ON COLUMN sales.id IS 'Primary key that uniquely identifies each sale';
COMMENT ON COLUMN sales.car_id IS 'Foreign key referencing the cars table';
COMMENT ON COLUMN sales.salesperson_id IS 'Foreign key referencing the salespersons table';
COMMENT ON COLUMN sales.customer_id IS 'Foreign key referencing the customers table';
COMMENT ON COLUMN sales.sale_price IS 'Price at which the car was sold';
COMMENT ON COLUMN sales.sale_date IS 'Date when the car was sold';
COMMENT ON COLUMN sales.crtd_ts IS 'Timestamp when the sale record was created';
COMMENT ON COLUMN inventory_snapshots.id IS 'Primary key for the inventory_snapshots table';
COMMENT ON COLUMN inventory_snapshots.snapshot_date IS 'Date of the inventory snapshot';
COMMENT ON COLUMN inventory_snapshots.car_id IS 'Foreign key referencing the cars table';
COMMENT ON COLUMN inventory_snapshots.is_in_inventory IS 'Indicates if the car was in inventory on the snapshot date';
COMMENT ON COLUMN inventory_snapshots.crtd_ts IS 'Timestamp when the inventory snapshot record was created';
COMMENT ON COLUMN payments_received.id IS 'Uniquely identifies each payment received record';
COMMENT ON COLUMN payments_received.sale_id IS 'Foreign key referencing the sales table';
COMMENT ON COLUMN payments_received.payment_date IS 'Date when the payment was received. Can take place after the sale date, or in installments.';
COMMENT ON COLUMN payments_received.payment_amount IS 'Amount of the payment received. Can be less than the sale price if the payment is made in installments.';
COMMENT ON COLUMN payments_received.payment_method IS 'Method of payment (e.g., cash, check, card, banktrf, trp01)';
COMMENT ON COLUMN payments_received.crtd_ts IS 'Timestamp when the payment received record was created';
COMMENT ON COLUMN payments_made.id IS 'Primary key for the payments_made table';
COMMENT ON COLUMN payments_made.vendor_name IS 'Name of the vendor to whom the payment was made';
COMMENT ON COLUMN payments_made.payment_date IS 'Date when the payment was made';
COMMENT ON COLUMN payments_made.payment_amount IS 'Amount of the payment made';
COMMENT ON COLUMN payments_made.payment_method IS 'Method of payment (e.g., check, bank_transfer, credit_card)';
COMMENT ON COLUMN payments_made.invoice_number IS 'Invoice number associated with the payment';
COMMENT ON COLUMN payments_made.invoice_date IS 'Date of the invoice';
COMMENT ON COLUMN payments_made.due_date IS 'Due date of the invoice';
COMMENT ON COLUMN payments_made.crtd_ts IS 'Timestamp when the payment made record was created';
