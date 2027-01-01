CREATE SCHEMA IF NOT EXISTS consumer_div;

CREATE TABLE consumer_div.users (
  uid BIGINT PRIMARY KEY,
  username VARCHAR(50) NOT NULL,
  email VARCHAR(100) NOT NULL,
  phone_number VARCHAR(20),
  created_at TIMESTAMP NOT NULL,
  last_login_at TIMESTAMP,
  user_type VARCHAR(20) NOT NULL, -- possible values: individual, business, admin
  status VARCHAR(20) NOT NULL, -- possible values: active, inactive, suspended, deleted
  country VARCHAR(2), -- 2-letter country code
  address_billing TEXT,
  address_delivery TEXT,
  kyc_status VARCHAR(20), -- possible values: pending, approved, rejected
  kyc_verified_at TIMESTAMP
);

CREATE TABLE consumer_div.merchants (
  mid BIGINT PRIMARY KEY,
  name VARCHAR(100) NOT NULL,
  description TEXT,
  website_url VARCHAR(200),
  logo_url VARCHAR(200),
  created_at TIMESTAMP NOT NULL,
  country VARCHAR(2), -- 2-letter country code
  state VARCHAR(50),
  city VARCHAR(50),
  postal_code VARCHAR(20),
  address TEXT,
  status VARCHAR(20) NOT NULL, -- possible values: active, inactive, suspended
  category VARCHAR(50),
  sub_category VARCHAR(50),
  mcc INT, -- Merchant Category Code
  contact_name VARCHAR(100),
  contact_email VARCHAR(100),
  contact_phone VARCHAR(20)
);

CREATE TABLE consumer_div.coupons (
  cid BIGINT PRIMARY KEY,
  merchant_id BIGINT NOT NULL REFERENCES consumer_div.merchants(mid),
  code VARCHAR(20) NOT NULL,
  description TEXT,
  start_date DATE NOT NULL,
  end_date DATE NOT NULL,
  discount_type VARCHAR(20) NOT NULL, -- possible values: percentage, fixed_amount
  discount_value DECIMAL(10,2) NOT NULL,
  min_purchase_amount DECIMAL(10,2),
  max_discount_amount DECIMAL(10,2),
  redemption_limit INT,
  status VARCHAR(20) NOT NULL, -- possible values: active, inactive, expired
  created_at TIMESTAMP NOT NULL,
  updated_at TIMESTAMP
);

-- Fact Tables --

CREATE TABLE consumer_div.wallet_transactions_daily (
  txid SERIAL PRIMARY KEY,
  sender_id BIGINT NOT NULL,
  sender_type INT NOT NULL, -- 0 for user, 1 for merchant
  receiver_id BIGINT NOT NULL,
  receiver_type INT NOT NULL, -- 0 for user, 1 for merchant
  amount DECIMAL(10,2) NOT NULL,
  status VARCHAR(20) NOT NULL, -- possible values: pending, success, failed, refunded
  type VARCHAR(20) NOT NULL, -- possible values: credit, debit
  description TEXT,
  coupon_id BIGINT, -- NULL if transaction doesn't involve a coupon
  created_at TIMESTAMP NOT NULL,
  completed_at TIMESTAMP, -- NULL if failed
  transaction_ref VARCHAR(36) NOT NULL, -- randomly generated uuid4 for users' reference
  gateway_name VARCHAR(50),
  gateway_ref VARCHAR(50),
  device_id VARCHAR(50),
  ip_address VARCHAR(50),
  user_agent TEXT
);

CREATE TABLE consumer_div.wallet_user_balance_daily (
  user_id BIGINT,
  balance DECIMAL(10,2) NOT NULL,
  updated_at TIMESTAMP NOT NULL
);

CREATE TABLE consumer_div.wallet_merchant_balance_daily (
  merchant_id BIGINT,
  balance DECIMAL(10,2) NOT NULL,
  updated_at TIMESTAMP NOT NULL
);

CREATE TABLE consumer_div.notifications (
  id SERIAL PRIMARY KEY,
  user_id INT NOT NULL REFERENCES consumer_div.users(uid),
  message TEXT NOT NULL,
  type VARCHAR(50) NOT NULL, -- possible values: transaction, promotion, security, general 
  status VARCHAR(20) NOT NULL, -- possible values: unread, read, archived
  created_at TIMESTAMP NOT NULL,
  read_at TIMESTAMP, -- NULL if not read
  device_type VARCHAR(10), -- possible values: mobile_app, web_app, email, sms
  device_id VARCHAR(36),
  action_url TEXT -- can be external https or deeplink url within the app
);  

CREATE TABLE consumer_div.user_sessions (
  user_id BIGINT NOT NULL,
  session_start_ts TIMESTAMP NOT NULL,
  session_end_ts TIMESTAMP,
  device_type VARCHAR(10), -- possible values: mobile_app, web_app, email, sms
  device_id VARCHAR(36)
);

CREATE TABLE consumer_div.user_setting_snapshot (
  user_id BIGINT NOT NULL,
  snapshot_date DATE NOT NULL,
  tx_limit_daily DECIMAL(10,2),
  tx_limit_monthly DECIMAL(10,2),
  membership_status INTEGER, -- 0 for bronze, 1 for silver, 2 for gold, 3 for platinum, 4 for VIP
  password_hash VARCHAR(255),
  api_key VARCHAR(255),
  verified_devices TEXT, -- comma separated list of device ids
  verified_ips TEXT, -- comma separated list of IP addresses
  mfa_enabled BOOLEAN,
  marketing_opt_in BOOLEAN,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, snapshot_date)
);

-- users

COMMENT ON COLUMN consumer_div.users.user_type IS 'possible values: individual, business, admin';
COMMENT ON COLUMN consumer_div.users.status IS 'possible values: active, inactive, suspended, deleted';
COMMENT ON COLUMN consumer_div.users.country IS '2-letter country code';
COMMENT ON COLUMN consumer_div.users.kyc_status IS 'possible values: pending, approved, rejected';
COMMENT ON COLUMN consumer_div.merchants.country IS '2-letter country code';
COMMENT ON COLUMN consumer_div.merchants.status IS 'possible values: active, inactive, suspended';
COMMENT ON COLUMN consumer_div.merchants.mcc IS 'Merchant Category Code';
COMMENT ON COLUMN consumer_div.coupons.cid IS 'Unique identifier for the coupon';
COMMENT ON COLUMN consumer_div.coupons.merchant_id IS 'ID of merchant that issued the coupon';
COMMENT ON COLUMN consumer_div.coupons.discount_type IS 'possible values: percentage, fixed_amount';
COMMENT ON COLUMN consumer_div.coupons.status IS 'possible values: active, inactive, expired';
COMMENT ON COLUMN consumer_div.wallet_transactions_daily.sender_type IS '0 for user, 1 for merchant';
COMMENT ON COLUMN consumer_div.wallet_transactions_daily.receiver_type IS '0 for user, 1 for merchant';
COMMENT ON COLUMN consumer_div.wallet_transactions_daily.status IS 'possible values: pending, success, failed, refunded';
COMMENT ON COLUMN consumer_div.wallet_transactions_daily.type IS 'possible values: credit, debit';
COMMENT ON COLUMN consumer_div.wallet_transactions_daily.coupon_id IS 'NULL if transaction doesn''t involve a coupon';
COMMENT ON COLUMN consumer_div.wallet_transactions_daily.completed_at IS 'NULL if failed';
COMMENT ON COLUMN consumer_div.wallet_transactions_daily.transaction_ref IS 'randomly generated uuid4 for users'' reference';
COMMENT ON COLUMN consumer_div.notifications.type IS 'possible values: transaction, promotion, security, general';
COMMENT ON COLUMN consumer_div.notifications.status IS 'possible values: unread, read, archived';
COMMENT ON COLUMN consumer_div.notifications.read_at IS 'NULL if not read';
COMMENT ON COLUMN consumer_div.notifications.device_type IS 'possible values: mobile_app, web_app, email, sms';
COMMENT ON COLUMN consumer_div.notifications.action_url IS 'can be external https or deeplink url within the app';
COMMENT ON COLUMN consumer_div.user_sessions.device_type IS 'possible values: mobile_app, web_app, email, sms';
COMMENT ON COLUMN consumer_div.user_setting_snapshot.membership_status IS '0 for bronze, 1 for silver, 2 for gold, 3 for platinum, 4 for VIP';
COMMENT ON COLUMN consumer_div.user_setting_snapshot.verified_devices IS 'comma separated list of device ids';
COMMENT ON COLUMN consumer_div.user_setting_snapshot.verified_ips IS 'comma separated list of IP addresses';
