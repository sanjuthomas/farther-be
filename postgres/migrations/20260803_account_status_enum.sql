-- Canonical account operational/verification statuses (DB-enforced).
-- Soft holds keep holdings; CLOSED is end-of-life (empty book expected from custodian).
-- v_client_holding must be dropped before altering account.status (view depends on the column).

DO $$
BEGIN
    CREATE TYPE portfolio.account_status AS ENUM (
        'ACTIVE',
        'PENDING',
        'UPDATING',
        'INACTIVE',
        'SUSPENDED',
        'CLOSED'
    );
EXCEPTION
    WHEN duplicate_object THEN NULL;
END $$;

COMMENT ON TYPE portfolio.account_status IS
  'Operational/verification status. Soft holds (PENDING/UPDATING/INACTIVE/SUSPENDED) keep holdings; CLOSED expects an empty book.';

DROP VIEW IF EXISTS portfolio.v_client_holding;

ALTER TABLE portfolio.account
    ALTER COLUMN status TYPE portfolio.account_status
    USING status::portfolio.account_status;

COMMENT ON COLUMN portfolio.account.status IS
  'Canonical status (ACTIVE/PENDING/UPDATING/INACTIVE/SUSPENDED/CLOSED). ETL normalizes feed aliases before insert.';

-- Recreate CQRS read view (same definition as postgres/init/01_schema.sql).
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
