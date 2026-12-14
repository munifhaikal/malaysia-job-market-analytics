# Legacy Extraction Baseline Replica (`backend/benchmarks/baseline_v1/`)

This folder preserves a clean, safe replica of the **original unoptimised (`v1-verbose`) LLM extraction pipeline** so you can benchmark **Before vs After** token consumption, latency, and extraction quality against the current optimised `v2-compact` system in `backend/etl/analytics/loader.py`.

---

## Why This Baseline Consumes More Tokens

Three high-token characteristics from the initial design are intentionally preserved inside `backend/benchmarks/baseline_v1/loader_v1.py`:

1. **Unconstrained Reasoning Model (`gpt-6-luna`):**
   Does not pass `reasoning_effort`, letting `gpt-6-luna` generate full internal chain-of-thought reasoning tokens (billed at completion rates) on every single posting.
2. **Verbose Pydantic Schema Descriptions:**
   Retains every `Field(description="...")` string across `SkillItem`, `EducationItem`, `ExperienceItem`, `CertificationItem`, and `JobExtraction`, injecting redundant instructions into the OpenAI JSON schema on every call.
3. **Original 95-Line `SYSTEM_PROMPT`:**
   Keeps the full verbose prompt instead of the compressed `v2-compact` specification.

---

## Safety Guarantee for Your Gold Data

`backend/benchmarks/baseline_v1/loader_v1.py` **never inserts, updates, or deletes rows** in `analytics.jobs` or the four enrichment tables (`extracted_skills`, `job_education_requirements`, `job_experience_requirements`, `job_certifications`). It operates strictly in benchmark mode, appending `prompt_version = 'v1-verbose'` rows into `analytics.model_scans`.

---

## Usage (From Project Root)

```bash
source venv/Scripts/activate

# Benchmark Staging ID 33 with the legacy v1-verbose system
python backend/benchmarks/baseline_v1/loader_v1.py --staging-id 33

# Benchmark multiple exact staging IDs for a paired A/B sample
python backend/benchmarks/baseline_v1/loader_v1.py --staging-id 6 7 9 33

# Or auto-select up to 5 active jobs already scanned under v2-compact
python backend/benchmarks/baseline_v1/loader_v1.py --limit 5
```

---

## Side-by-Side SQL Comparison (`v1-verbose` vs `v2-compact`)

Once you have scanned the same `staging_id`(s) with both `backend/benchmarks/baseline_v1/loader_v1.py` and `backend/etl/analytics/loader.py`, run this query in PostgreSQL (or view **Section 9** in Streamlit `archive/legacy_dashboards/visualizer/app.py` / `notebooks/analytics_verification.ipynb`) to measure exact token savings:

```sql
SELECT
    m.staging_id,
    s.job_title,
    m.prompt_version,
    m.model_name,
    m.reasoning_effort,
    m.input_tokens,
    m.cached_tokens,
    m.output_tokens,
    m.reasoning_tokens,
    m.total_tokens,
    m.latency_ms,
    m.skills_count,
    m.education_count,
    m.certifications_count
FROM analytics.model_scans m
JOIN staging.jobs s ON s.id = m.staging_id
WHERE m.status = 'success'
  AND m.staging_id IN (
      SELECT staging_id
      FROM analytics.model_scans
      WHERE status = 'success'
      GROUP BY staging_id
      HAVING COUNT(DISTINCT prompt_version) > 1
  )
ORDER BY m.staging_id, m.prompt_version, m.scan_id;
```
