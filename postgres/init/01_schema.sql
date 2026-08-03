-- Portfolio write model (versioned / append-only).
--
-- Versioning (same idea as instruction-service):
--   "in"  = validity start (inclusive)
--   "out" = validity end (current rows use CURRENT_OUT)
--   CURRENT_OUT = timestamptz '9999-12-31 23:59:59+00'
--   Never DELETE a row. Close a version by updating only "out", then INSERT the next.
--
-- Referential integrity: no declarative FKs. Deferred CONSTRAINT TRIGGERs require a
-- current parent row (out = CURRENT_OUT) at COMMIT, so ETL insert order is free
-- inside a transaction.

CREATE SCHEMA IF NOT EXISTS portfolio;

COMMENT ON SCHEMA portfolio IS
  'Client portfolio write model with in/out versioning. Referential integrity via deferred constraint triggers. Reads will use CQRS views later.';

-- Far-future sentinel for the open (current) version.
-- Keep this literal identical everywhere (indexes, triggers, app code, ETL).
-- CONSTANT: CURRENT_OUT = '9999-12-31 23:59:59+00'

CREATE SEQUENCE portfolio.security_id_seq AS BIGINT;

-- ---------------------------------------------------------------------------
-- advisor
-- ---------------------------------------------------------------------------

CREATE TABLE portfolio.advisor (
    id               BIGSERIAL PRIMARY KEY,
    advisor_id       TEXT        NOT NULL,
    version_number   INTEGER     NOT NULL,
    event_timestamp  TIMESTAMPTZ NOT NULL,
    "in"             TIMESTAMPTZ NOT NULL,
    "out"            TIMESTAMPTZ NOT NULL,
    CONSTRAINT advisor_version_positive CHECK (version_number >= 1),
    CONSTRAINT advisor_in_before_out CHECK ("in" < "out"),
    CONSTRAINT advisor_business_version_uq UNIQUE (advisor_id, version_number),
    CONSTRAINT advisor_business_out_uq UNIQUE (advisor_id, "out")
);

CREATE UNIQUE INDEX advisor_current_uq
    ON portfolio.advisor (advisor_id)
    WHERE "out" = TIMESTAMPTZ '9999-12-31 23:59:59+00';

CREATE INDEX advisor_out_idx ON portfolio.advisor ("out");

COMMENT ON TABLE portfolio.advisor IS
  'Versioned advisor. Feed field: advisor_id.';
COMMENT ON COLUMN portfolio.advisor.event_timestamp IS
  'Feed last_updated (or ingest clock when the feed has no per-entity timestamp), stored as event_timestamp.';
COMMENT ON COLUMN portfolio.advisor."in" IS 'Version validity start (inclusive).';
COMMENT ON COLUMN portfolio.advisor."out" IS
  'Version validity end. Current row uses 9999-12-31 23:59:59+00. Only column updated on close.';

-- ---------------------------------------------------------------------------
-- client
-- ---------------------------------------------------------------------------

CREATE TABLE portfolio.client (
    id               BIGSERIAL PRIMARY KEY,
    client_id        TEXT        NOT NULL,
    version_number   INTEGER     NOT NULL,
    first_name       TEXT        NOT NULL,
    last_name        TEXT        NOT NULL,
    email            TEXT        NOT NULL,
    advisor_id       TEXT        NOT NULL,
    event_timestamp  TIMESTAMPTZ NOT NULL,
    "in"             TIMESTAMPTZ NOT NULL,
    "out"            TIMESTAMPTZ NOT NULL,
    CONSTRAINT client_version_positive CHECK (version_number >= 1),
    CONSTRAINT client_in_before_out CHECK ("in" < "out"),
    CONSTRAINT client_business_version_uq UNIQUE (client_id, version_number),
    CONSTRAINT client_business_out_uq UNIQUE (client_id, "out")
);

CREATE UNIQUE INDEX client_current_uq
    ON portfolio.client (client_id)
    WHERE "out" = TIMESTAMPTZ '9999-12-31 23:59:59+00';

CREATE INDEX client_out_idx ON portfolio.client ("out");
CREATE INDEX client_advisor_id_idx ON portfolio.client (advisor_id);

COMMENT ON TABLE portfolio.client IS
  'Versioned client. Feed vocabulary uses client_id.';
COMMENT ON COLUMN portfolio.client.event_timestamp IS
  'Feed last_updated stored as event_timestamp to avoid naming confusion.';

-- ---------------------------------------------------------------------------
-- account (cash_balance + total_value USD; as_of_date = UTC date of feed last_updated)
-- ---------------------------------------------------------------------------

CREATE TYPE portfolio.account_status AS ENUM (
    'ACTIVE',
    'PENDING',
    'UPDATING',
    'INACTIVE',
    'SUSPENDED',
    'CLOSED'
);

COMMENT ON TYPE portfolio.account_status IS
  'Operational/verification status. Soft holds (PENDING/UPDATING/INACTIVE/SUSPENDED) keep holdings; CLOSED expects an empty book.';

CREATE TABLE portfolio.account (
    id               BIGSERIAL PRIMARY KEY,
    account_id       TEXT           NOT NULL,
    client_id        TEXT           NOT NULL,
    version_number   INTEGER        NOT NULL,
    account_type     TEXT           NOT NULL,
    custodian        TEXT           NOT NULL,
    opened_date      DATE           NOT NULL,
    status           portfolio.account_status NOT NULL,
    cash_balance     NUMERIC(20, 4) NOT NULL,
    total_value      NUMERIC(20, 4) NOT NULL,
    as_of_date       DATE           NOT NULL,
    event_timestamp  TIMESTAMPTZ    NOT NULL,
    "in"             TIMESTAMPTZ    NOT NULL,
    "out"            TIMESTAMPTZ    NOT NULL,
    CONSTRAINT account_version_positive CHECK (version_number >= 1),
    CONSTRAINT account_in_before_out CHECK ("in" < "out"),
    CONSTRAINT account_business_version_uq UNIQUE (account_id, version_number),
    CONSTRAINT account_business_out_uq UNIQUE (account_id, "out")
);

CREATE UNIQUE INDEX account_current_uq
    ON portfolio.account (account_id)
    WHERE "out" = TIMESTAMPTZ '9999-12-31 23:59:59+00';

CREATE INDEX account_out_idx ON portfolio.account ("out");
CREATE INDEX account_client_id_idx ON portfolio.account (client_id);
CREATE INDEX account_as_of_date_idx ON portfolio.account (as_of_date);
CREATE INDEX account_account_id_as_of_date_idx ON portfolio.account (account_id, as_of_date);

COMMENT ON TABLE portfolio.account IS
  'Versioned account. Currency assumed USD. total_value stored from feed; ETL still validates vs cash_balance + sum(holding.market_value).';
COMMENT ON COLUMN portfolio.account.cash_balance IS 'Account cash balance in USD.';
COMMENT ON COLUMN portfolio.account.total_value IS
  'Custodian account total (cash + holdings) in USD from the feed; persisted for as-of-day balance queries.';
COMMENT ON COLUMN portfolio.account.as_of_date IS
  'Business/as-of calendar date for this snapshot: UTC date portion of feed last_updated (same instant as event_timestamp). Prefer over value_date (settlement jargon).';
COMMENT ON COLUMN portfolio.account.status IS
  'Canonical status (ACTIVE/PENDING/UPDATING/INACTIVE/SUSPENDED/CLOSED). ETL normalizes feed aliases before insert.';
COMMENT ON COLUMN portfolio.account.account_type IS 'Feed account_type, e.g. INDIVIDUAL, ROTH_IRA.';

-- ---------------------------------------------------------------------------
-- security (security_id from portfolio.security_id_seq for new securities)
-- ---------------------------------------------------------------------------

CREATE TABLE portfolio.security (
    id               BIGSERIAL PRIMARY KEY,
    security_id      BIGINT      NOT NULL,
    version_number   INTEGER     NOT NULL,
    ticker           TEXT        NOT NULL,
    cusip            TEXT        NOT NULL,
    description      TEXT        NOT NULL,
    asset_class      TEXT        NOT NULL,
    event_timestamp  TIMESTAMPTZ NOT NULL,
    "in"             TIMESTAMPTZ NOT NULL,
    "out"            TIMESTAMPTZ NOT NULL,
    CONSTRAINT security_version_positive CHECK (version_number >= 1),
    CONSTRAINT security_in_before_out CHECK ("in" < "out"),
    CONSTRAINT security_business_version_uq UNIQUE (security_id, version_number),
    CONSTRAINT security_business_out_uq UNIQUE (security_id, "out")
);

CREATE UNIQUE INDEX security_current_uq
    ON portfolio.security (security_id)
    WHERE "out" = TIMESTAMPTZ '9999-12-31 23:59:59+00';

CREATE UNIQUE INDEX security_current_cusip_uq
    ON portfolio.security (cusip)
    WHERE "out" = TIMESTAMPTZ '9999-12-31 23:59:59+00';

CREATE INDEX security_out_idx ON portfolio.security ("out");
CREATE INDEX security_ticker_idx ON portfolio.security (ticker);
CREATE INDEX security_cusip_idx ON portfolio.security (cusip);

COMMENT ON TABLE portfolio.security IS
  'Versioned security master. Resolve by cusip (unique among current rows), ticker as secondary.';
COMMENT ON COLUMN portfolio.security.security_id IS
  'Stable generated id (nextval portfolio.security_id_seq for new securities); reused across versions.';
COMMENT ON COLUMN portfolio.security.asset_class IS
  'Feed asset_class, e.g. US_EQUITY, FIXED_INCOME, INTL_EQUITY.';

-- ---------------------------------------------------------------------------
-- holding
-- ---------------------------------------------------------------------------

CREATE TABLE portfolio.holding (
    id               BIGSERIAL PRIMARY KEY,
    account_id       TEXT           NOT NULL,
    security_id      BIGINT         NOT NULL,
    version_number   INTEGER        NOT NULL,
    quantity         NUMERIC(28, 8) NOT NULL,
    cost_basis       NUMERIC(20, 4) NOT NULL,
    market_value     NUMERIC(20, 4) NOT NULL,
    price            NUMERIC(20, 8) NOT NULL,
    event_timestamp  TIMESTAMPTZ    NOT NULL,
    "in"             TIMESTAMPTZ    NOT NULL,
    "out"            TIMESTAMPTZ    NOT NULL,
    CONSTRAINT holding_version_positive CHECK (version_number >= 1),
    CONSTRAINT holding_in_before_out CHECK ("in" < "out"),
    CONSTRAINT holding_business_version_uq UNIQUE (account_id, security_id, version_number),
    CONSTRAINT holding_business_out_uq UNIQUE (account_id, security_id, "out")
);

CREATE UNIQUE INDEX holding_current_uq
    ON portfolio.holding (account_id, security_id)
    WHERE "out" = TIMESTAMPTZ '9999-12-31 23:59:59+00';

CREATE INDEX holding_out_idx ON portfolio.holding ("out");
CREATE INDEX holding_account_id_idx ON portfolio.holding (account_id);
CREATE INDEX holding_security_id_idx ON portfolio.holding (security_id);

COMMENT ON TABLE portfolio.holding IS
  'Versioned account holding. Custodian feed values are authoritative (no derived overwrite of market_value).';
COMMENT ON COLUMN portfolio.holding.market_value IS 'Feed market_value (USD); not recomputed from quantity * price on write.';
COMMENT ON COLUMN portfolio.holding.price IS 'Feed price (USD).';

-- ---------------------------------------------------------------------------
-- Deferred referential integrity (current parent must exist at COMMIT)
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION portfolio.require_current_advisor()
RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM portfolio.advisor a
        WHERE a.advisor_id = NEW.advisor_id
          AND a."out" = TIMESTAMPTZ '9999-12-31 23:59:59+00'
    ) THEN
        RAISE EXCEPTION
            'referential integrity: no current advisor for advisor_id=%', NEW.advisor_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION portfolio.require_current_client()
RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM portfolio.client c
        WHERE c.client_id = NEW.client_id
          AND c."out" = TIMESTAMPTZ '9999-12-31 23:59:59+00'
    ) THEN
        RAISE EXCEPTION
            'referential integrity: no current client for client_id=%', NEW.client_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION portfolio.require_current_account()
RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM portfolio.account a
        WHERE a.account_id = NEW.account_id
          AND a."out" = TIMESTAMPTZ '9999-12-31 23:59:59+00'
    ) THEN
        RAISE EXCEPTION
            'referential integrity: no current account for account_id=%', NEW.account_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION portfolio.require_current_security()
RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM portfolio.security s
        WHERE s.security_id = NEW.security_id
          AND s."out" = TIMESTAMPTZ '9999-12-31 23:59:59+00'
    ) THEN
        RAISE EXCEPTION
            'referential integrity: no current security for security_id=%', NEW.security_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER client_requires_current_advisor
    AFTER INSERT OR UPDATE OF advisor_id ON portfolio.client
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    EXECUTE FUNCTION portfolio.require_current_advisor();

CREATE CONSTRAINT TRIGGER account_requires_current_client
    AFTER INSERT OR UPDATE OF client_id ON portfolio.account
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    EXECUTE FUNCTION portfolio.require_current_client();

CREATE CONSTRAINT TRIGGER holding_requires_current_account
    AFTER INSERT OR UPDATE OF account_id ON portfolio.holding
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    EXECUTE FUNCTION portfolio.require_current_account();

CREATE CONSTRAINT TRIGGER holding_requires_current_security
    AFTER INSERT OR UPDATE OF security_id ON portfolio.holding
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    EXECUTE FUNCTION portfolio.require_current_security();

-- ---------------------------------------------------------------------------
-- CQRS read model: holdings for a client feed day (as_of_date)
-- ---------------------------------------------------------------------------
-- Point-in-time at the account snapshot's "in" (not a window overlap).
-- Overlap joins explode when shared securities are version-bumped by other feeds.
-- Filter in the app: WHERE client_id = ? AND as_of_date = ?.

CREATE OR REPLACE VIEW portfolio.v_client_holding AS
SELECT
    c.client_id,
    c.first_name,
    c.last_name,
    c.email,
    c.advisor_id,
    a.as_of_date,
    a.account_id,
    a.account_type,
    a.custodian,
    a.status AS account_status,
    a.cash_balance,
    a.total_value AS account_total_value,
    a.version_number AS account_version,
    h.security_id,
    h.quantity,
    h.price,
    h.market_value,
    h.cost_basis,
    h.version_number AS holding_version,
    h.event_timestamp,
    s.ticker,
    s.cusip,
    s.description AS security_description,
    s.asset_class
FROM portfolio.account a
JOIN portfolio.client c
  ON c.client_id = a.client_id
 AND c."in" <= a."in"
 AND c."out" > a."in"
JOIN portfolio.holding h
  ON h.account_id = a.account_id
 AND h."in" <= a."in"
 AND h."out" > a."in"
JOIN portfolio.security s
  ON s.security_id = h.security_id
 AND s."in" <= a."in"
 AND s."out" > a."in";

COMMENT ON VIEW portfolio.v_client_holding IS
  'CQRS read model: one denormalized row per holding for an account feed day (PIT at account.in). Filter by client_id and as_of_date.';
