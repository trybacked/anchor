CREATE TABLE staff (
    staff_id     integer PRIMARY KEY,
    full_name    text NOT NULL,
    email        text NOT NULL UNIQUE,
    team_cd      text NOT NULL,
    job_title    text NOT NULL,
    hired_on     date NOT NULL
);

CREATE TABLE accounts (
    account_id     integer PRIMARY KEY,
    account_name   text NOT NULL,
    country        char(2) NOT NULL,
    type_cd        char(3) NOT NULL,
    segment_cd     text NOT NULL,
    created_on     date NOT NULL,
    owner_staff_id integer REFERENCES staff (staff_id),
    partner_id     integer REFERENCES accounts (account_id),
    tier           text            -- old CRM
);

CREATE TABLE plans (
    plan_id          integer PRIMARY KEY,
    plan_code        text NOT NULL UNIQUE,
    plan_name        text NOT NULL,
    family           text NOT NULL,
    list_price_cents integer NOT NULL
);

CREATE TABLE subscriptions (
    subscription_id      integer PRIMARY KEY,
    account_id           integer NOT NULL REFERENCES accounts (account_id),
    plan_id              integer NOT NULL REFERENCES plans (plan_id),
    status_cd            char(3) NOT NULL,
    billing_cycle        char(1) NOT NULL,
    seats                integer NOT NULL,
    unit_price_cents     integer NOT NULL,
    mrr_eur              numeric(10,2),   -- from the old billing system
    signed_on            date NOT NULL,
    start_date           date NOT NULL,
    cancel_requested_on  date,
    end_date             date
);

CREATE TABLE invoices (
    invoice_id      integer PRIMARY KEY,
    invoice_no      text NOT NULL UNIQUE,
    account_id      integer NOT NULL REFERENCES accounts (account_id),
    subscription_id integer NOT NULL REFERENCES subscriptions (subscription_id),
    kind_cd         char(3) NOT NULL,
    status_cd       char(2) NOT NULL,
    issued_on       date NOT NULL,
    due_on          date NOT NULL,
    paid_on         date,
    amount_eur      numeric(12,2) NOT NULL
);

CREATE TABLE credits (
    credit_id    integer PRIMARY KEY,
    account_id   integer NOT NULL REFERENCES accounts (account_id),
    invoice_id   integer REFERENCES invoices (invoice_id),
    reason_cd    char(3) NOT NULL,
    amount_cents integer NOT NULL,
    granted_on   date NOT NULL,
    granted_by   integer NOT NULL REFERENCES staff (staff_id),
    approved_by  integer REFERENCES staff (staff_id)
);

CREATE TABLE workspaces (
    workspace_id integer PRIMARY KEY,
    account_id   integer NOT NULL REFERENCES accounts (account_id),
    slug         text NOT NULL UNIQUE,
    env_cd       char(3) NOT NULL,
    region_cd    text NOT NULL,
    created_on   date NOT NULL,
    deleted_on   date
);

CREATE TABLE users (
    user_id        integer PRIMARY KEY,
    account_id     integer NOT NULL REFERENCES accounts (account_id),
    email          text NOT NULL UNIQUE,
    full_name      text NOT NULL,
    user_type      char(1) NOT NULL,
    created_on     date NOT NULL,
    last_seen_on   date,
    deactivated_on date
);

CREATE TABLE workspace_members (
    workspace_id integer NOT NULL REFERENCES workspaces (workspace_id),
    user_id      integer NOT NULL REFERENCES users (user_id),
    role_cd      char(3) NOT NULL,
    added_on     date NOT NULL,
    removed_on   date,
    PRIMARY KEY (workspace_id, user_id)
);

CREATE TABLE usage_monthly (
    workspace_id integer NOT NULL REFERENCES workspaces (workspace_id),
    usage_month  date NOT NULL,
    api_calls    integer NOT NULL,
    storage_mb   integer NOT NULL,
    automations  integer NOT NULL,
    PRIMARY KEY (workspace_id, usage_month)
);

CREATE TABLE support_tickets (
    ticket_id         integer PRIMARY KEY,
    account_id        integer NOT NULL REFERENCES accounts (account_id),
    workspace_id      integer REFERENCES workspaces (workspace_id),
    priority_cd       char(2) NOT NULL,
    status_cd         char(3) NOT NULL,
    source_cd         char(3) NOT NULL,
    subject           text NOT NULL,
    opened_at         timestamp NOT NULL,
    first_response_at timestamp,
    resolved_at       timestamp,
    assignee_id       integer REFERENCES staff (staff_id),
    csat              smallint
);
