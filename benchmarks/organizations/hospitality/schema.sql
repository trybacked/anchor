CREATE TABLE properties (
    property_id     integer PRIMARY KEY,
    code            varchar(4) NOT NULL UNIQUE,
    name            text NOT NULL,
    city            text NOT NULL,
    country_code    char(2) NOT NULL,
    cluster_code    char(3) NOT NULL,
    opened_on       date NOT NULL
);

CREATE TABLE room_types (
    room_type_id    integer PRIMARY KEY,
    property_id     integer NOT NULL REFERENCES properties,
    code            varchar(4) NOT NULL,
    name            text NOT NULL,
    category        char(3) NOT NULL,
    max_occupancy   smallint NOT NULL,
    rack_rate_eur   numeric(8,2) NOT NULL
);

CREATE TABLE rooms (
    room_id         integer PRIMARY KEY,
    property_id     integer NOT NULL REFERENCES properties,
    room_type_id    integer NOT NULL REFERENCES room_types,
    room_no         varchar(6) NOT NULL,
    hk_status       char(2) NOT NULL
);

CREATE TABLE guests (
    guest_id        integer PRIMARY KEY,
    first_name      text NOT NULL,
    last_name       text NOT NULL,
    email           text,
    country_code    char(2) NOT NULL,
    guest_type      char(3) NOT NULL,
    lantern_tier    char(1),
    created_on      date NOT NULL
);

CREATE TABLE channels (
    channel_id      integer PRIMARY KEY,
    code            varchar(4) NOT NULL UNIQUE,
    name            text NOT NULL,
    channel_group   varchar(12) NOT NULL,
    commission_pct  numeric(4,1) NOT NULL
);

CREATE TABLE rate_plans (
    rate_plan_id    integer PRIMARY KEY,
    code            varchar(6) NOT NULL UNIQUE,
    name            text NOT NULL,
    plan_class      char(3) NOT NULL,
    refundable      boolean NOT NULL
);

CREATE TABLE bookings (
    booking_id        integer PRIMARY KEY,
    confirmation_no   varchar(12) NOT NULL UNIQUE,
    property_id       integer NOT NULL REFERENCES properties,
    guest_id          integer NOT NULL REFERENCES guests,
    channel_id        integer NOT NULL REFERENCES channels,
    rate_plan_id      integer NOT NULL REFERENCES rate_plans,
    room_type_id      integer NOT NULL REFERENCES room_types,
    booked_at         timestamp NOT NULL,
    arrival_date      date NOT NULL,
    departure_date    date NOT NULL,
    status            char(2) NOT NULL,
    cancelled_at      timestamp,
    quoted_total_eur  numeric(10,2) NOT NULL,
    src_code          varchar(8)   -- old PMS
);

CREATE TABLE stays (
    stay_id         integer PRIMARY KEY,
    booking_id      integer NOT NULL REFERENCES bookings,
    room_id         integer NOT NULL REFERENCES rooms,
    arr_bdate       date NOT NULL,
    dep_bdate       date NOT NULL,
    checked_in_at   timestamp NOT NULL,
    checked_out_at  timestamp,
    stay_status     char(3) NOT NULL
);

CREATE TABLE stay_guests (
    stay_id         integer NOT NULL REFERENCES stays,
    guest_id        integer NOT NULL REFERENCES guests,
    role            char(1) NOT NULL,
    PRIMARY KEY (stay_id, guest_id)
);

CREATE TABLE charges (
    charge_id       integer PRIMARY KEY,
    property_id     integer NOT NULL REFERENCES properties,
    booking_id      integer NOT NULL REFERENCES bookings,
    stay_id         integer REFERENCES stays,
    charge_code     varchar(8) NOT NULL,
    service_date    date NOT NULL,
    posted_at       timestamp NOT NULL,
    net_cents       integer NOT NULL,
    vat_cents       integer NOT NULL,
    voided          boolean NOT NULL DEFAULT false
);

CREATE TABLE maintenance_blocks (
    block_id        integer PRIMARY KEY,
    room_id         integer NOT NULL REFERENCES rooms,
    block_type      char(3) NOT NULL,
    from_date       date NOT NULL,
    to_date         date NOT NULL,
    reason          text NOT NULL,
    raised_by       text NOT NULL
);
