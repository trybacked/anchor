CREATE TABLE depots (
    depot_id        integer PRIMARY KEY,
    depot_code      char(3) NOT NULL UNIQUE,
    depot_name      text NOT NULL,
    country_code    char(2) NOT NULL,
    depot_type      varchar(3) NOT NULL,
    opened_on       date NOT NULL
);

CREATE TABLE customers (
    customer_id     integer PRIMARY KEY,
    cust_no         varchar(10) NOT NULL UNIQUE,
    cust_name       text NOT NULL,
    cust_type       char(1) NOT NULL,
    segment_cd      varchar(3) NOT NULL,
    country_code    char(2) NOT NULL,
    status_cd       char(1) NOT NULL,
    acct_mgr        text,
    created_on      date NOT NULL
);

CREATE TABLE contracts (
    contract_id     integer PRIMARY KEY,
    contract_no     varchar(12) NOT NULL UNIQUE,
    customer_id     integer NOT NULL REFERENCES customers,
    service_cd      varchar(3) NOT NULL,
    am_name         text NOT NULL,
    status_cd       char(1) NOT NULL,
    signed_on       date,
    valid_from      date NOT NULL,
    valid_to        date,
    annual_commit_eur numeric(12,2)
);

CREATE TABLE vehicles (
    vehicle_id      integer PRIMARY KEY,
    fleet_no        varchar(8) NOT NULL UNIQUE,
    reg_plate       varchar(10) NOT NULL,
    body_type       varchar(5) NOT NULL,
    ownership       char(1) NOT NULL,
    home_depot_id   integer NOT NULL REFERENCES depots,
    payload_kg      integer NOT NULL,
    in_service_from date NOT NULL
);

CREATE TABLE routes (
    route_id        integer PRIMARY KEY,
    route_code      varchar(10) NOT NULL UNIQUE,
    depot_id        integer NOT NULL REFERENCES depots,
    route_type      char(2) NOT NULL,
    planned_km      integer NOT NULL
);

CREATE TABLE route_runs (
    run_id          integer PRIMARY KEY,
    route_id        integer NOT NULL REFERENCES routes,
    run_date        date NOT NULL,
    vehicle_id      integer NOT NULL REFERENCES vehicles,
    driver_ref      varchar(8) NOT NULL,
    status_cd       smallint NOT NULL,
    km_actual       integer
);

CREATE TABLE shipments (
    shipment_id     integer PRIMARY KEY,
    tracking_no     varchar(16) NOT NULL UNIQUE,
    customer_id     integer NOT NULL REFERENCES customers,
    origin_depot_id integer NOT NULL REFERENCES depots,
    dest_depot_id   integer NOT NULL REFERENCES depots,
    service_cd      varchar(3) NOT NULL,
    handling_cd     char(2) NOT NULL,
    weight_kg       numeric(6,1) NOT NULL,
    booked_at       timestamp NOT NULL,
    promised_date   date NOT NULL,
    delivered_at    timestamp,
    dlv_date        date,           -- old TMS, still read by the BI export
    status_cd       char(2) NOT NULL,
    charge_cents    integer NOT NULL,
    surcharge_cents integer NOT NULL
);

-- bridge: what dispatch put on each run
CREATE TABLE run_shipments (
    run_id          integer NOT NULL REFERENCES route_runs,
    shipment_id     integer NOT NULL REFERENCES shipments,
    stop_seq        smallint NOT NULL,
    PRIMARY KEY (run_id, shipment_id)
);

CREATE TABLE scan_events (
    scan_id         integer PRIMARY KEY,
    shipment_id     integer NOT NULL REFERENCES shipments,
    depot_id        integer NOT NULL REFERENCES depots,
    run_id          integer REFERENCES route_runs,
    scan_type       varchar(3) NOT NULL,
    reason_cd       varchar(3),
    scanned_at      timestamp NOT NULL,
    uploaded_at     timestamp NOT NULL
);

CREATE TABLE claims (
    claim_id        integer PRIMARY KEY,
    claim_no        varchar(12) NOT NULL UNIQUE,
    shipment_id     integer NOT NULL REFERENCES shipments,
    claim_type      char(3) NOT NULL,
    status_cd       char(2) NOT NULL,
    opened_on       date NOT NULL,
    decided_on      date,
    claimed_eur     numeric(10,2) NOT NULL,
    approved_eur    numeric(10,2)
);

CREATE TABLE invoices (
    invoice_id      integer PRIMARY KEY,
    invoice_no      varchar(12) NOT NULL UNIQUE,
    customer_id     integer NOT NULL REFERENCES customers,
    period_start    date NOT NULL,
    period_end      date NOT NULL,
    issued_on       date NOT NULL,
    status_cd       char(1) NOT NULL,
    total_eur       numeric(12,2) NOT NULL
);
