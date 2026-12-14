-- ============================================================
-- MALAYSIA JOB MARKET ANALYTICS
-- Medallion Architecture: raw -> staging -> analytics
-- All statements are idempotent (IF NOT EXISTS / role check).
-- Apply with Unix LF endings:
--   tr -d '\r' < db/schema.sql | docker exec -i jobmarket_db psql -U postgres -d jobmarket
-- ============================================================


-- ------------------------------------------------------------
-- SCHEMAS
-- ------------------------------------------------------------
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS analytics;
CREATE SCHEMA IF NOT EXISTS eval;


-- ------------------------------------------------------------
-- RAW SCHEMA (Bronze)
-- Stores API responses exactly as received. Never modified after insert.
-- source_job_id + data_source prevents duplicate raw ingestion.
-- processed_at tracks incremental transformation into staging.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS raw.jobs (
    id             SERIAL PRIMARY KEY,
    source_job_id  TEXT,
    raw_json       JSONB NOT NULL,
    data_source    VARCHAR(20) NOT NULL,
    search_query   VARCHAR(100),
    ingested_at    TIMESTAMP DEFAULT NOW(),
    processed_at   TIMESTAMP DEFAULT NULL,
    UNIQUE (source_job_id, data_source)
);

CREATE INDEX IF NOT EXISTS idx_raw_jobs_unprocessed
    ON raw.jobs (data_source, id)
    WHERE processed_at IS NULL;


-- ------------------------------------------------------------
-- STAGING SCHEMA (Silver)
-- Cleaned, standardised, flattened from JSONB.
-- Soft-delete deduplication preserves foreign key integrity with
-- analytics.jobs and tracks posting lifespan across collection runs.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS staging.jobs (
    id                  SERIAL PRIMARY KEY,
    raw_id              INTEGER REFERENCES raw.jobs(id),
    source_job_id       TEXT,
    job_title           VARCHAR(255),
    employer_name       VARCHAR(255),
    job_location        VARCHAR(255),
    job_city            VARCHAR(255),
    job_state           VARCHAR(100),
    job_country         VARCHAR(10),
    job_employment_type VARCHAR(50),
    job_is_remote       BOOLEAN,
    job_description     TEXT,
    description_hash    VARCHAR(32),
    job_min_salary      NUMERIC,
    job_max_salary      NUMERIC,
    job_salary_period   VARCHAR(20),
    date_posted         DATE,
    job_apply_link      TEXT,
    job_publisher       VARCHAR(255),
    search_query        VARCHAR(100),
    data_source         VARCHAR(20),
    is_duplicate        BOOLEAN NOT NULL DEFAULT FALSE,
    duplicate_of        INTEGER REFERENCES staging.jobs(id),
    first_seen_at       TIMESTAMP NOT NULL DEFAULT NOW(),
    last_seen_at        TIMESTAMP NOT NULL DEFAULT NOW(),
    cleaned_at          TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_staging_jobs_raw_id
    ON staging.jobs (raw_id);

CREATE INDEX IF NOT EXISTS idx_staging_jobs_description_hash
    ON staging.jobs (description_hash);

CREATE INDEX IF NOT EXISTS idx_staging_jobs_active
    ON staging.jobs (id)
    WHERE is_duplicate = FALSE;


-- ------------------------------------------------------------
-- ANALYTICS SCHEMA (Gold)
-- Business-ready data enriched with derived fields, canonical
-- monthly MYR salary normalisation, and OpenAI extraction.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS analytics.jobs (
    id                  SERIAL PRIMARY KEY,
    staging_id          INTEGER NOT NULL UNIQUE REFERENCES staging.jobs(id),
    job_title           VARCHAR(255),
    employer_name       VARCHAR(255),
    job_location        VARCHAR(255),
    job_city            VARCHAR(255),
    job_state           VARCHAR(100),
    job_country         VARCHAR(10),
    job_employment_type VARCHAR(50),
    job_is_remote       BOOLEAN,
    job_description     TEXT,
    job_min_salary      NUMERIC,
    job_max_salary      NUMERIC,
    mid_salary          NUMERIC,
    job_salary_period   VARCHAR(20),
    monthly_salary_min  NUMERIC,
    monthly_salary_max  NUMERIC,
    monthly_salary_myr  NUMERIC,
    is_salary_estimated BOOLEAN,
    date_posted         DATE,
    job_apply_link      TEXT,
    job_publisher       VARCHAR(255),
    search_query        VARCHAR(100),
    data_source         VARCHAR(20),
    seniority_level     VARCHAR(50),
    work_arrangement    VARCHAR(20),
    job_function        VARCHAR(50),
    degree_flexibility  BOOLEAN,
    enriched_at         TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_analytics_jobs_function
    ON analytics.jobs (job_function);

CREATE INDEX IF NOT EXISTS idx_analytics_jobs_state
    ON analytics.jobs (job_state);

CREATE INDEX IF NOT EXISTS idx_analytics_jobs_seniority
    ON analytics.jobs (seniority_level);

CREATE INDEX IF NOT EXISTS idx_analytics_jobs_date_posted
    ON analytics.jobs (date_posted);

CREATE INDEX IF NOT EXISTS idx_analytics_jobs_monthly_salary
    ON analytics.jobs (monthly_salary_myr)
    WHERE monthly_salary_myr IS NOT NULL;


-- ------------------------------------------------------------
-- ENRICHMENT TABLES (Gold)
-- All reference analytics.jobs(id) with ON DELETE CASCADE.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS analytics.extracted_skills (
    id                SERIAL PRIMARY KEY,
    job_id            INTEGER NOT NULL REFERENCES analytics.jobs(id) ON DELETE CASCADE,
    skill_name        VARCHAR(255) NOT NULL,
    skill_category    VARCHAR(100),
    requirement_type  VARCHAR(20),
    proficiency_level VARCHAR(20),
    extraction_source VARCHAR(20),
    extracted_at      TIMESTAMP NOT NULL DEFAULT NOW(),
    UNIQUE (job_id, skill_name)
);

CREATE INDEX IF NOT EXISTS idx_extracted_skills_job_id
    ON analytics.extracted_skills (job_id);

CREATE INDEX IF NOT EXISTS idx_extracted_skills_name
    ON analytics.extracted_skills (skill_name);

CREATE INDEX IF NOT EXISTS idx_extracted_skills_category
    ON analytics.extracted_skills (skill_category);

CREATE TABLE IF NOT EXISTS analytics.job_education_requirements (
    id                SERIAL PRIMARY KEY,
    job_id            INTEGER NOT NULL REFERENCES analytics.jobs(id) ON DELETE CASCADE,
    degree_level      VARCHAR(50),
    degree_field      VARCHAR(255),
    requirement_type  VARCHAR(20),
    extraction_source VARCHAR(20),
    extracted_at      TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_job_education_job_id
    ON analytics.job_education_requirements (job_id);

CREATE TABLE IF NOT EXISTS analytics.job_experience_requirements (
    id                  SERIAL PRIMARY KEY,
    job_id              INTEGER NOT NULL UNIQUE REFERENCES analytics.jobs(id) ON DELETE CASCADE,
    min_years           INTEGER,
    max_years           INTEGER,
    fresh_grad_accepted BOOLEAN,
    extraction_source   VARCHAR(20),
    extracted_at        TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS analytics.job_certifications (
    id                  SERIAL PRIMARY KEY,
    job_id              INTEGER NOT NULL REFERENCES analytics.jobs(id) ON DELETE CASCADE,
    certification_name  VARCHAR(255) NOT NULL,
    requirement_type    VARCHAR(20),
    extraction_source   VARCHAR(20),
    extracted_at        TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_job_certifications_job_id
    ON analytics.job_certifications (job_id);

CREATE TABLE IF NOT EXISTS analytics.model_scans (
    scan_id              SERIAL PRIMARY KEY,
    staging_id           INTEGER NOT NULL REFERENCES staging.jobs(id),
    job_id               INTEGER REFERENCES analytics.jobs(id) ON DELETE SET NULL,
    model_name           VARCHAR(50) NOT NULL,
    reasoning_effort     VARCHAR(20),
    prompt_version       VARCHAR(30) NOT NULL DEFAULT 'v2-compact',
    run_mode             VARCHAR(20) NOT NULL DEFAULT 'pipeline',
    description_chars    INTEGER,
    input_tokens         INTEGER NOT NULL DEFAULT 0,
    cached_tokens        INTEGER NOT NULL DEFAULT 0,
    output_tokens        INTEGER NOT NULL DEFAULT 0,
    reasoning_tokens     INTEGER NOT NULL DEFAULT 0,
    total_tokens         INTEGER NOT NULL DEFAULT 0,
    latency_ms           INTEGER,
    skills_count         INTEGER,
    education_count      INTEGER,
    certifications_count INTEGER,
    extracted_json       JSONB,
    status               VARCHAR(20) NOT NULL DEFAULT 'success',
    error_message        TEXT,
    scanned_at           TIMESTAMP NOT NULL DEFAULT NOW()
);

ALTER TABLE analytics.model_scans
    ADD COLUMN IF NOT EXISTS run_mode VARCHAR(20) NOT NULL DEFAULT 'pipeline';

CREATE INDEX IF NOT EXISTS idx_model_scans_staging_id ON analytics.model_scans (staging_id);
CREATE INDEX IF NOT EXISTS idx_model_scans_job_id     ON analytics.model_scans (job_id);
CREATE INDEX IF NOT EXISTS idx_model_scans_model_name ON analytics.model_scans (model_name);


-- ------------------------------------------------------------
-- EVAL SCHEMA (Isolated Sandbox & Model Experiment Views)
-- Reads directly from analytics.model_scans.extracted_json so
-- sandbox experiments stay isolated from Gold analytics tables.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS eval.model_pricing (
    model_name              VARCHAR(50) PRIMARY KEY,
    input_usd_per_1m        NUMERIC(10, 4) NOT NULL DEFAULT 0.40,
    cached_input_usd_per_1m NUMERIC(10, 4) NOT NULL DEFAULT 0.10,
    output_usd_per_1m       NUMERIC(10, 4) NOT NULL DEFAULT 1.60,
    usd_to_myr              NUMERIC(10, 4) NOT NULL DEFAULT 4.45,
    updated_at              TIMESTAMP NOT NULL DEFAULT NOW()
);

INSERT INTO eval.model_pricing
    (model_name, input_usd_per_1m, cached_input_usd_per_1m, output_usd_per_1m, usd_to_myr)
VALUES
    ('gpt-4.1-mini', 0.4000, 0.1000,  1.6000, 4.4500),
    ('gpt-6-luna',   1.2500, 0.1250, 10.0000, 4.4500),
    ('gpt-5.6-luna', 1.2500, 0.1250, 10.0000, 4.4500)
ON CONFLICT (model_name) DO NOTHING;

CREATE OR REPLACE VIEW eval.v_scan_skills AS
SELECT
    m.scan_id,
    m.staging_id,
    m.job_id,
    s.job_title,
    m.model_name,
    m.reasoning_effort,
    m.prompt_version,
    m.run_mode,
    m.status,
    m.scanned_at,
    sk.elem->>'skill_name'        AS skill_name,
    sk.elem->>'skill_category'    AS skill_category,
    sk.elem->>'requirement_type'  AS requirement_type,
    sk.elem->>'proficiency_level' AS proficiency_level
FROM analytics.model_scans m
JOIN staging.jobs s ON m.staging_id = s.id
CROSS JOIN LATERAL jsonb_array_elements(
    CASE
        WHEN jsonb_typeof(m.extracted_json->'skills') = 'array' THEN m.extracted_json->'skills'
        ELSE '[]'::jsonb
    END
) AS sk(elem)
WHERE m.extracted_json IS NOT NULL;

CREATE OR REPLACE VIEW eval.v_scan_education AS
SELECT
    m.scan_id,
    m.staging_id,
    m.job_id,
    s.job_title,
    m.model_name,
    m.reasoning_effort,
    m.prompt_version,
    m.run_mode,
    m.status,
    m.scanned_at,
    ed.elem->>'degree_level'     AS degree_level,
    ed.elem->>'degree_field'     AS degree_field,
    ed.elem->>'requirement_type' AS requirement_type
FROM analytics.model_scans m
JOIN staging.jobs s ON m.staging_id = s.id
CROSS JOIN LATERAL jsonb_array_elements(
    CASE
        WHEN jsonb_typeof(m.extracted_json->'education') = 'array' THEN m.extracted_json->'education'
        ELSE '[]'::jsonb
    END
) AS ed(elem)
WHERE m.extracted_json IS NOT NULL;

CREATE OR REPLACE VIEW eval.v_scan_certifications AS
SELECT
    m.scan_id,
    m.staging_id,
    m.job_id,
    s.job_title,
    m.model_name,
    m.reasoning_effort,
    m.prompt_version,
    m.run_mode,
    m.status,
    m.scanned_at,
    ct.elem->>'certification_name' AS certification_name,
    ct.elem->>'requirement_type'   AS requirement_type
FROM analytics.model_scans m
JOIN staging.jobs s ON m.staging_id = s.id
CROSS JOIN LATERAL jsonb_array_elements(
    CASE
        WHEN jsonb_typeof(m.extracted_json->'certifications') = 'array' THEN m.extracted_json->'certifications'
        ELSE '[]'::jsonb
    END
) AS ct(elem)
WHERE m.extracted_json IS NOT NULL;

CREATE OR REPLACE VIEW eval.v_scan_experience AS
SELECT
    m.scan_id,
    m.staging_id,
    m.job_id,
    s.job_title,
    m.model_name,
    m.reasoning_effort,
    m.prompt_version,
    m.run_mode,
    m.status,
    m.scanned_at,
    NULLIF(m.extracted_json->'experience'->>'min_years', '')::INTEGER           AS min_years,
    NULLIF(m.extracted_json->'experience'->>'max_years', '')::INTEGER           AS max_years,
    NULLIF(m.extracted_json->'experience'->>'fresh_grad_accepted', '')::BOOLEAN AS fresh_grad_accepted
FROM analytics.model_scans m
JOIN staging.jobs s ON m.staging_id = s.id
WHERE m.extracted_json IS NOT NULL
  AND jsonb_typeof(m.extracted_json->'experience') = 'object';


-- ------------------------------------------------------------
-- PIPELINE LOGS
-- Operational tracking outside the medallion schemas.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.pipeline_logs (
    id                 SERIAL PRIMARY KEY,
    run_at             TIMESTAMP NOT NULL DEFAULT NOW(),
    stage              VARCHAR(30),
    search_query       VARCHAR(100),
    data_source        VARCHAR(20),
    raw_inserted       INTEGER DEFAULT 0,
    staging_inserted   INTEGER DEFAULT 0,
    staging_skipped    INTEGER DEFAULT 0,
    analytics_inserted INTEGER DEFAULT 0,
    records_failed     INTEGER DEFAULT 0,
    status             VARCHAR(20),
    error_message      TEXT
);


-- ------------------------------------------------------------
-- READ-ONLY ROLE FOR CONVERSATIONAL AI (Phase 5 Text-to-SQL)
-- Grants SELECT access strictly on analytics.* and blocks access
-- to raw, staging, public, and any write operations.
-- ------------------------------------------------------------
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_reader') THEN
        -- Placeholder: change it after setup with
        --   ALTER ROLE analytics_reader PASSWORD '<your-password>';
        -- and put the same value in EXPLORER_DB_PASSWORD in .env.
        CREATE ROLE analytics_reader LOGIN PASSWORD 'change-me';
    END IF;
END
$$;

REVOKE ALL ON SCHEMA public, raw, staging, analytics, eval FROM analytics_reader;
GRANT USAGE ON SCHEMA analytics TO analytics_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO analytics_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA analytics GRANT SELECT ON TABLES TO analytics_reader;


-- ------------------------------------------------------------
-- MARKET VIEW (shared definition of "a market job")
-- One row per canonical (non-duplicate) Gold job, joined to its
-- experience requirement. `in_scope` marks rows the public Market
-- Explorer shows by default: a categorised role (not 'Other') and a
-- Malaysian posting (NULL country is treated as Malaysia because every
-- collection query is pinned to country=my).
-- Runs with the owner's privileges, so analytics_reader can read it
-- without any access to staging.
-- ------------------------------------------------------------
CREATE OR REPLACE VIEW analytics.v_market_jobs AS
SELECT
    j.id                                   AS job_id,
    j.job_title,
    j.employer_name,
    j.job_city,
    NULLIF(TRIM(j.job_state), '')          AS job_state,
    COALESCE(j.job_country, 'MY')          AS job_country,
    COALESCE(j.job_function, 'Other')      AS job_function,
    j.seniority_level,
    j.work_arrangement,
    j.job_employment_type,
    j.monthly_salary_myr,
    COALESCE(j.is_salary_estimated, FALSE) AS is_salary_estimated,
    j.degree_flexibility,
    j.date_posted,
    j.job_apply_link,
    j.job_publisher,
    j.job_description,
    j.enriched_at,
    x.min_years,
    x.max_years,
    x.fresh_grad_accepted,
    (COALESCE(j.job_function, 'Other') <> 'Other'
        AND COALESCE(j.job_country, 'MY') = 'MY') AS in_scope
FROM analytics.jobs j
JOIN staging.jobs s
  ON s.id = j.staging_id
 AND s.is_duplicate = FALSE
LEFT JOIN analytics.job_experience_requirements x
  ON x.job_id = j.id;

GRANT SELECT ON analytics.v_market_jobs TO analytics_reader;

-- The Explorer has no business reading LLM token/cost telemetry.
REVOKE SELECT ON analytics.model_scans FROM analytics_reader;
