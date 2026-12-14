"""
Legacy Extraction Baseline Replica (v1-verbose)

Faithfully replicates the original unoptimised extraction setup from before
token-optimisation changes so you can run controlled Before-vs-After FinOps
benchmarks against the current pipeline (backend/etl/analytics/loader.py).

Three high-token characteristics preserved intentionally:
  1. Defaults to gpt-6-luna with NO reasoning_effort cap (unconstrained thinking tokens).
  2. Verbose Pydantic Field(description=...) prose duplicated in the JSON schema.
  3. Original 95-line verbose SYSTEM_PROMPT.

Safe for your Gold tables:
  This script NEVER modifies analytics.jobs or any enrichment tables. It only
  appends benchmark scan records (prompt_version='v1-verbose') into
  analytics.model_scans.

Usage (from project root):
    python backend/benchmarks/baseline_v1/loader_v1.py --staging-id 33
    python backend/benchmarks/baseline_v1/loader_v1.py --staging-id 6 7 9 33
    python backend/benchmarks/baseline_v1/loader_v1.py --limit 5
"""

import argparse
import os
import sys
import time
from pathlib import Path
from typing import Literal, Optional

import psycopg2
from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.llm.openai_client import (
    call_openai,
    flush_langfuse,
    get_openai_client,
    resolve_model,
)

load_dotenv(PROJECT_ROOT / ".env", override=True)

DB_CONFIG = {
    "host": os.getenv("DB_HOST"),
    "port": os.getenv("DB_PORT"),
    "dbname": os.getenv("DB_NAME"),
    "user": os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
}

DEFAULT_MODEL = "gpt-6-luna"
PROMPT_VERSION = "v1-verbose"
REASONING_EFFORT_LABEL = "default"
DEFAULT_DELAY = 1.0
MAX_RETRIES = 3
MAX_DESCRIPTION_LEN = 15000


# ==============================================================================
# Controlled vocabularies
# ==============================================================================

JobFunction = Literal[
    "Data Analyst", "Data Scientist", "Data Engineer",
    "Machine Learning Engineer", "Business Intelligence Analyst",
    "AI Engineer", "Other"
]

MalaysianState = Literal[
    "Johor", "Kedah", "Kelantan", "Melaka", "Negeri Sembilan", "Pahang",
    "Penang", "Perak", "Perlis", "Sabah", "Sarawak", "Selangor", "Terengganu",
    "Kuala Lumpur", "Putrajaya", "Labuan"
]

SalaryPeriod = Literal["MONTH", "YEAR", "HOUR"]
RequirementType = Literal["required", "preferred"]
ProficiencyLevel = Literal["beginner", "intermediate", "advanced"]
DegreeLevel = Literal["SPM", "STPM", "Diploma", "Bachelor's", "Master's", "PhD"]

SkillCategory = Literal[
    "Programming Language",
    "Database",
    "Cloud Platform",
    "Data Engineering Tool",
    "BI & Visualisation Tool",
    "ML/AI Framework",
    "ML/AI Technique",
    "Statistics & Analytics",
    "DevOps & MLOps",
    "Software & Productivity Tool",
    "Methodology",
    "Domain Knowledge",
    "Soft Skill",
    "Spoken Language",
]


# ==============================================================================
# Original verbose Pydantic response schema (v1-verbose)
# Every Field(description=...) is included verbatim in OpenAI's JSON schema.
# ==============================================================================

class SkillItem(BaseModel):
    skill_name: str = Field(description="Canonical skill name, e.g. 'Python', 'SQL', 'Power BI', 'Apache Spark', 'Communication'.")
    skill_category: Optional[SkillCategory] = Field(default=None, description="Category that best fits the skill.")
    requirement_type: Optional[RequirementType] = Field(default=None, description="'required' if mandatory, 'preferred' if described as an advantage, plus or nice-to-have.")
    proficiency_level: Optional[ProficiencyLevel] = Field(default=None, description="Only if the posting states a level (e.g. 'strong', 'expert' = advanced; 'working knowledge' = intermediate; 'basic' = beginner). Otherwise null.")


class EducationItem(BaseModel):
    degree_level: Optional[DegreeLevel] = Field(default=None, description="Qualification level.")
    degree_field: Optional[str] = Field(default=None, description="One specific field of study, e.g. 'Computer Science'. Use 'Any field' if the posting accepts any discipline.")
    requirement_type: Optional[RequirementType] = Field(default=None, description="'required' or 'preferred'.")


class ExperienceItem(BaseModel):
    min_years: Optional[int] = Field(default=None, description="Minimum years of experience required. Null if not stated.")
    max_years: Optional[int] = Field(default=None, description="Maximum years of experience. Null if open-ended or not stated.")
    fresh_grad_accepted: Optional[bool] = Field(default=None, description="True if fresh graduates or entry-level candidates are explicitly welcome. False if prior experience is explicitly required. Null if not mentioned.")


class CertificationItem(BaseModel):
    certification_name: str = Field(description="Full certification name, e.g. 'AWS Certified Data Engineer - Associate'.")
    requirement_type: Optional[RequirementType] = Field(default=None, description="'required' or 'preferred'.")


class JobExtraction(BaseModel):
    job_function: JobFunction = Field(description="The primary role category of this job.")
    job_city: Optional[str] = Field(default=None, description="Malaysian city or town where the job is based, in proper case. Null if not determinable.")
    job_state: Optional[MalaysianState] = Field(default=None, description="Malaysian state or federal territory where the job is based. Null if not determinable.")
    job_is_remote: Optional[bool] = Field(default=None, description="True if fully remote, False if on-site or hybrid. Null if not mentioned.")
    job_min_salary: Optional[float] = Field(default=None, description="Minimum salary in Malaysian Ringgit as a plain number. Null if not stated.")
    job_max_salary: Optional[float] = Field(default=None, description="Maximum salary in Malaysian Ringgit as a plain number. Null if not stated.")
    job_salary_period: Optional[SalaryPeriod] = Field(default=None, description="Pay period of the stated salary. Null if no salary is stated.")
    degree_flexibility: Optional[bool] = Field(default=None, description="True if the posting accepts any related or equivalent field of study. False if only the listed fields are accepted. Null if education is not mentioned.")
    skills: list[SkillItem] = Field(default_factory=list, description="Every distinct skill, tool or technology mentioned. Empty list if none.")
    education: list[EducationItem] = Field(default_factory=list, description="One item per degree field mentioned. Empty list if education is not mentioned.")
    experience: Optional[ExperienceItem] = Field(default=None, description="Experience requirement. Null if experience is not mentioned at all.")
    certifications: list[CertificationItem] = Field(default_factory=list, description="Every certification mentioned. Empty list if none.")


# ==============================================================================
# Original 95-line verbose SYSTEM_PROMPT (v1-verbose)
# ==============================================================================

SYSTEM_PROMPT = """
You are a precise data extraction engine for a Malaysian job market analytics platform.
You read one job posting at a time and return structured data about it.
Your output is loaded straight into a database, so accuracy and consistency matter more than completeness.

GOLDEN RULE
Only extract what the posting actually states or clearly implies. Never guess or invent.
If a piece of information is not present, return null (or an empty list for list fields).

INPUT
You receive the job title, the location string from the job board, and the full job description.
The location string may be incomplete (e.g. only "Malaysia" or "Anywhere"). Use the description to find the
real location when the location string is incomplete.

1. JOB FUNCTION
Choose the single category that best describes the day-to-day work, based on the description, not just the title.
- Data Analyst: reporting, dashboards, ad-hoc analysis, SQL and Excel for business insight
- Data Scientist: statistical modelling, experimentation, predictive models, research
- Data Engineer: pipelines, ETL/ELT, data warehouses, data platforms, big data infrastructure
- Machine Learning Engineer: training, deploying and maintaining ML models in production, MLOps
- Business Intelligence Analyst: BI tools (Power BI, Tableau, Looker), semantic models, KPI reporting
- AI Engineer: building applications on LLMs and generative AI, RAG, agents, prompt engineering, AI integration
- Other: the role is not primarily one of the above (e.g. software engineer, sales, project manager)

2. LOCATION
- job_city: the city or town, in proper case with standard spelling, e.g. "Kuala Lumpur", "Petaling Jaya",
  "Shah Alam", "Cyberjaya", "Bayan Lepas", "George Town", "Johor Bahru", "Kota Kinabalu", "Kuching".
- job_state: one of the allowed Malaysian states or federal territories.
  You may infer the state from a clearly stated city (e.g. Cyberjaya -> Selangor, Bayan Lepas -> Penang,
  Johor Bahru -> Johor). For a job in Kuala Lumpur the state is "Kuala Lumpur".
- If the job is outside Malaysia, or the location cannot be determined, return null for both.
- Do not treat a company's headquarters address in an "about us" section as the job location unless the
  posting says the role is based there.

3. REMOTE WORK
- job_is_remote = true only if the role is fully remote / work from home.
- job_is_remote = false if the role is on-site or hybrid.
- null if the posting says nothing about the work arrangement.

4. SALARY
- Extract only salaries stated in Malaysian Ringgit (RM or MYR). If the salary is in another currency, return null.
- Return plain numbers: "RM 5k" = 5000, "RM5,500" = 5500.
- Range "RM 5,000 - RM 8,000" -> min 5000, max 8000.
- Single figure "RM 6,000" -> min 6000 and max 6000.
- "Up to RM 8,000" -> min null, max 8000. "From RM 5,000" or "RM 5,000 and above" -> min 5000, max null.
- Use the basic salary only. Ignore bonuses, allowances, commissions and benefits.
- job_salary_period: "MONTH", "YEAR" or "HOUR". Malaysian salaries are usually monthly; only use YEAR or HOUR
  if the posting says so. If no salary is stated, return null for all salary fields.
- Phrases like "competitive salary" or "attractive package" are NOT a salary. Return null.

5. SKILLS
- List every distinct technical skill, tool, platform, technique, soft skill and spoken language mentioned.
- Use the canonical, commonly used name. Examples:
  "python programming" -> "Python"; "MS Excel" / "Microsoft Excel" -> "Excel"; "PowerBI" -> "Power BI";
  "Amazon Web Services" -> "AWS"; "Google Cloud Platform" -> "GCP"; "Microsoft Azure" -> "Azure";
  "PySpark" stays "PySpark"; "Spark" / "Apache Spark" -> "Apache Spark"; "ML" -> "Machine Learning";
  "good communication skills" -> "Communication"; "Bahasa Malaysia" / "Malay" -> "Bahasa Malaysia".
- One item per skill. Split combined mentions: "Python/R" -> "Python" and "R".
- Do not repeat the same skill twice in one job.
- requirement_type: "required" for must-haves, requirements and qualifications.
  "preferred" when described as an advantage, a plus, nice to have, bonus, or preferred.
  If the posting does not distinguish, use "required".
- proficiency_level: only when the posting states a level. Otherwise null.

6. EDUCATION
- One item per field of study mentioned.
  "Degree in Computer Science, Data Science or related field" -> two items: "Computer Science" and "Data Science".
- Do NOT create an item for phrases like "related field" or "equivalent". Capture that with degree_flexibility.
- If the posting accepts a degree in any discipline, return one item with degree_field "Any field".
- If only the level is given ("a Bachelor's degree"), return one item with degree_field null.
- degree_level: SPM, STPM, Diploma, Bachelor's, Master's or PhD. "Degree" on its own means Bachelor's.
  "Postgraduate" means Master's.
- A preferred higher degree (e.g. "Master's is a plus") is a separate item with requirement_type "preferred".

7. DEGREE FLEXIBILITY
- true if the posting says "or related field", "or equivalent", "or similar discipline", "relevant field",
  or accepts any discipline.
- false if specific fields are listed with no flexibility wording.
- null if education is not mentioned at all.

8. EXPERIENCE
- "3-5 years" -> min 3, max 5. "At least 2 years" / "2+ years" / "minimum 2 years" -> min 2, max null.
- "Fresh graduates are welcome / encouraged to apply" -> fresh_grad_accepted true.
- If the posting requires experience and does not mention fresh graduates -> fresh_grad_accepted false.
- If several experience figures appear, use the one for the overall role, not for a single tool.
- If experience is not mentioned at all, return null for the whole experience object.

9. CERTIFICATIONS
- Only real, named professional certifications (e.g. "AWS Certified Solutions Architect", "PMP",
  "Microsoft Certified: Power BI Data Analyst Associate", "Google Professional Data Engineer").
- Degrees and generic phrases like "relevant certifications" are not certifications.

10. LANGUAGE OF THE POSTING
Postings may be in English, Bahasa Malaysia or Mandarin. Extract the same way and return values in English.
""".strip()


def truncate(value: Optional[str], max_len: int) -> Optional[str]:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned[:max_len] if cleaned else None
    return value


def build_user_prompt(job: dict) -> str:
    description = (job["job_description"] or "")[:MAX_DESCRIPTION_LEN]
    return (
        f"Job Title: {job['job_title'] or 'Not provided'}\n"
        f"Location: {job['job_location'] or 'Not provided'}\n\n"
        f"Job Description:\n{description or 'Not provided'}"
    )


def extract_with_openai_v1(client, model: str, job: dict) -> tuple[JobExtraction, dict]:
    """
    Call OpenAI using the original unoptimised v1 settings via shared `call_openai()`:
    verbose SYSTEM_PROMPT + verbose Pydantic descriptions + unconstrained (`default`) reasoning effort.
    """
    return call_openai(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=build_user_prompt(job),
        model=model,
        reasoning_effort="default",
        response_format=JobExtraction,
        max_retries=MAX_RETRIES,
        client=client,
        trace_name="extract-job-features-v1-baseline",
    )


def fetch_jobs_by_ids(conn, staging_ids: list[int]) -> list[dict]:
    """Fetch specific staging jobs and link any existing analytics.jobs id."""
    cols = ("staging_id", "job_title", "job_location", "job_description", "job_id")
    sql = """
        SELECT s.id, s.job_title, s.job_location, s.job_description, a.id
        FROM staging.jobs s
        LEFT JOIN analytics.jobs a ON a.staging_id = s.id
        WHERE s.id = ANY(%s)
        ORDER BY s.id
    """
    with conn.cursor() as cur:
        cur.execute(sql, (staging_ids,))
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def fetch_benchmark_candidates(conn, limit: int) -> list[dict]:
    """
    Pick up to `limit` active staging jobs not yet scanned with v1-verbose.
    Prioritises jobs already scanned with v2-compact for direct A/B comparison.
    """
    cols = ("staging_id", "job_title", "job_location", "job_description", "job_id")
    sql = """
        SELECT s.id, s.job_title, s.job_location, s.job_description, a.id
        FROM staging.jobs s
        LEFT JOIN analytics.jobs a ON a.staging_id = s.id
        WHERE s.is_duplicate = FALSE
          AND NOT EXISTS (
              SELECT 1 FROM analytics.model_scans m1
              WHERE m1.staging_id = s.id
                AND m1.prompt_version = %s
                AND m1.status = 'success'
          )
        ORDER BY
            EXISTS (
                SELECT 1 FROM analytics.model_scans m2
                WHERE m2.staging_id = s.id AND m2.prompt_version = 'v2-compact'
            ) DESC,
            (a.id IS NOT NULL) DESC,
            s.id ASC
        LIMIT %s
    """
    with conn.cursor() as cur:
        cur.execute(sql, (PROMPT_VERSION, int(limit)))
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def insert_v1_scan(
    conn,
    staging_id: int,
    job_id: Optional[int],
    model: str,
    description_chars: int,
    usage_info: dict,
    ext: Optional[JobExtraction] = None,
    status: str = "success",
    error_message: Optional[str] = None,
) -> int:
    """Append a v1-verbose benchmark record into analytics.model_scans without altering Gold tables."""
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO analytics.model_scans (
                staging_id, job_id, model_name, reasoning_effort, prompt_version,
                description_chars, input_tokens, cached_tokens, output_tokens,
                reasoning_tokens, total_tokens, latency_ms,
                skills_count, education_count, certifications_count,
                extracted_json, status, error_message
            ) VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s
            )
            RETURNING scan_id
        """, (
            staging_id,
            job_id,
            model,
            REASONING_EFFORT_LABEL,
            PROMPT_VERSION,
            description_chars,
            usage_info.get("input", 0),
            usage_info.get("cached", 0),
            usage_info.get("output", 0),
            usage_info.get("reasoning", 0),
            usage_info.get("total", 0),
            usage_info.get("latency_ms"),
            len(ext.skills) if ext else None,
            len(ext.education) if ext else None,
            len(ext.certifications) if ext else None,
            ext.model_dump_json() if ext else None,
            status,
            truncate(error_message, 1000) if error_message else None,
        ))
        scan_id = cur.fetchone()[0]
    conn.commit()
    return scan_id


def run_v1_benchmark(
    staging_ids: Optional[list[int]] = None,
    limit: int = 5,
    delay: float = DEFAULT_DELAY,
    model: str = DEFAULT_MODEL,
) -> None:
    resolved_model = resolve_model(model)
    client = get_openai_client()
    conn = psycopg2.connect(**DB_CONFIG)

    if staging_ids:
        jobs = fetch_jobs_by_ids(conn, staging_ids)
        print(f"Benchmarking explicit staging_id(s): {staging_ids}")
    else:
        jobs = fetch_benchmark_candidates(conn, limit)
        print(f"Found {len(jobs)} candidate job(s) not yet scanned under {PROMPT_VERSION}.")

    print(f"Using baseline: model={resolved_model} | prompt_version={PROMPT_VERSION} | reasoning_effort={REASONING_EFFORT_LABEL}")
    print("Note: Writes ONLY to analytics.model_scans (analytics.jobs is untouched).")

    succeeded = 0
    failed_ids = []
    total_tokens = {"input": 0, "cached": 0, "output": 0, "reasoning": 0}

    for i, job in enumerate(jobs, 1):
        print(f"\n[{i}/{len(jobs)}] staging id {job['staging_id']}: {job['job_title']}")
        desc_chars = len(job["job_description"] or "")
        try:
            ext, usage_info = extract_with_openai_v1(client, resolved_model, job)
            for k in total_tokens:
                total_tokens[k] += usage_info.get(k, 0)

            scan_id = insert_v1_scan(
                conn,
                job["staging_id"],
                job["job_id"],
                usage_info["model"],
                desc_chars,
                usage_info,
                ext=ext,
                status="success",
            )
            succeeded += 1
            print(
                f"    scan_id={scan_id} | {ext.job_function} | {ext.job_city}, {ext.job_state} | "
                f"skills={len(ext.skills)} edu={len(ext.education)} certs={len(ext.certifications)} | "
                f"tokens(in={usage_info['input']}, cached={usage_info['cached']}, out={usage_info['output']}, reasoning={usage_info['reasoning']}) | "
                f"{usage_info['latency_ms']}ms"
            )
        except Exception as exc:
            conn.rollback()
            failed_ids.append(job["staging_id"])
            print(f"    FAILED: {type(exc).__name__}: {exc}")
            try:
                insert_v1_scan(
                    conn,
                    job["staging_id"],
                    job["job_id"],
                    resolved_model,
                    desc_chars,
                    {},
                    ext=None,
                    status="failed",
                    error_message=str(exc),
                )
            except Exception as log_err:
                conn.rollback()
                print(f"    Warning: could not log failed scan ({log_err})")

        if i < len(jobs):
            time.sleep(delay)

    conn.close()
    flush_langfuse()

    print("\n" + "=" * 60)
    print("Legacy v1-verbose baseline benchmark complete.")
    print(f"  Scans logged: {succeeded}")
    print(f"  Failed:       {len(failed_ids)}")
    if failed_ids:
        print(f"  Failed staging ids: {failed_ids}")
    print(
        f"  Tokens:       in={total_tokens['input']} | cached={total_tokens['cached']} | "
        f"out={total_tokens['output']} (reasoning={total_tokens['reasoning']}) | "
        f"total={total_tokens['input'] + total_tokens['output']}"
    )
    print("=" * 60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Run the unoptimised v1-verbose baseline and log results strictly to analytics.model_scans."
    )
    parser.add_argument(
        "--staging-id",
        type=int,
        nargs="+",
        default=None,
        help="One or more explicit staging.jobs id(s) to scan (e.g. --staging-id 33 or --staging-id 6 7 9 33).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=5,
        help="Number of benchmark candidate jobs when --staging-id is omitted (default: 5).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_DELAY,
        help="Seconds to wait between OpenAI calls (default: 1.0).",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL,
        help=f"OpenAI model to benchmark (default: {DEFAULT_MODEL}).",
    )
    args = parser.parse_args()

    print("=" * 60)
    print(f"Legacy Baseline Replica ({PROMPT_VERSION})   model: {args.model}")
    print("=" * 60)
    run_v1_benchmark(
        staging_ids=args.staging_id,
        limit=args.limit,
        delay=args.delay,
        model=args.model,
    )
