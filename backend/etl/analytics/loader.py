"""
Analytics Loader  (staging -> analytics)

For every staging.jobs row that is not yet in analytics.jobs:
  1. Copy the staging columns
  2. Send job_title + job_location + job_description to OpenAI (one call per job)
     and receive a structured JSON extraction validated by Pydantic
  3. Fill staging NULLs (city, state, remote, salary) with the OpenAI values
  4. Calculate mid_salary, seniority_level and work_arrangement in Python
  5. Insert into analytics.jobs and the four enrichment tables in ONE transaction

Incremental: a job is only "done" once it exists in analytics.jobs.
If OpenAI fails for a job, nothing is inserted for it and it is retried next run.

Usage (from project root):
    python backend/etl/analytics/loader.py --limit 5     # test on 5 jobs first
    python backend/etl/analytics/loader.py               # process everything pending
    python backend/etl/analytics/loader.py --model gpt-4o-mini --delay 1
"""

import os
import re
import sys
import time
import argparse
from pathlib import Path
from typing import Optional, Literal

import psycopg2
from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.llm.openai_client import (
    DEFAULT_MODEL,
    DEFAULT_REASONING_EFFORT,
    call_openai,
    flush_langfuse,
    get_openai_client,
    resolve_model,
    resolve_reasoning_effort,
)
from backend.etl.pipeline_logger import compute_run_status, log_pipeline_run

load_dotenv(PROJECT_ROOT / ".env", override=True)

DB_CONFIG = {
    "host": os.getenv("DB_HOST"),
    "port": os.getenv("DB_PORT"),
    "dbname": os.getenv("DB_NAME"),
    "user": os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
}

DEFAULT_DELAY = 1.0  # seconds between OpenAI calls
MAX_RETRIES = 3  # attempts per job before giving up
MAX_DESCRIPTION_LEN = 15000  # characters; caps token usage on very long postings
EXTRACTION_SOURCE = "llm"
PROMPT_VERSION = "v2-compact"

try:
    from rapidfuzz import fuzz, process
except ImportError:
    fuzz = None
    process = None

# Canonical skill aliases for consistent reporting and analytics
CANONICAL_SKILL_MAP = {
    # Programming
    "python": "Python",
    "py": "Python",
    "python3": "Python",
    "r": "R",
    "sql": "SQL",
    "structured query language": "SQL",
    "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL",
    "mysql": "MySQL",
    "ms sql": "Microsoft SQL Server",
    "mssql": "Microsoft SQL Server",
    "microsoft sql": "Microsoft SQL Server",
    "microsoft sql server": "Microsoft SQL Server",
    "sql server": "Microsoft SQL Server",
    "oracle": "Oracle",
    "pl/sql": "PL/SQL",
    "tsql": "T-SQL",
    "t-sql": "T-SQL",
    "nosql": "NoSQL",
    "mongodb": "MongoDB",
    "mongo": "MongoDB",
    "java": "Java",
    "scala": "Scala",
    "c++": "C++",
    "c#": "C#",
    "javascript": "JavaScript",
    "js": "JavaScript",
    "typescript": "TypeScript",
    "ts": "TypeScript",
    "bash": "Bash",
    "shell": "Shell Scripting",
    "powershell": "PowerShell",
    # BI & Visualisation
    "powerbi": "Power BI",
    "power bi": "Power BI",
    "ms power bi": "Power BI",
    "microsoft power bi": "Power BI",
    "tableau": "Tableau",
    "looker": "Looker",
    "looker studio": "Looker Studio",
    "google looker studio": "Looker Studio",
    "google data studio": "Looker Studio",
    "data studio": "Looker Studio",
    "qlik": "Qlik",
    "qlikview": "QlikView",
    "qliksense": "Qlik Sense",
    "analytics": "Statistics & Analytics",
    "data visualization": "Data Visualisation",
    "data visualisation": "Data Visualisation",
    "data modeling": "Data Modelling",
    "data modelling": "Data Modelling",
    "statistical modeling": "Statistical Modelling",
    "statistical modelling": "Statistical Modelling",
    "dashboards": "Dashboarding",
    "dashboard development": "Dashboarding",
    "dashboarding": "Dashboarding",
    "data cleaning": "Data Cleansing",
    "data cleansing": "Data Cleansing",
    "databases": "Database",
    "database": "Database",
    "excel": "Excel",
    "ms excel": "Excel",
    "microsoft excel": "Excel",
    "advanced excel": "Excel",
    "vba": "VBA",
    # Big Data & Data Engineering
    "spark": "Apache Spark",
    "apache spark": "Apache Spark",
    "pyspark": "PySpark",
    "kafka": "Apache Kafka",
    "apache kafka": "Apache Kafka",
    "hadoop": "Apache Hadoop",
    "apache hadoop": "Apache Hadoop",
    "airflow": "Apache Airflow",
    "apache airflow": "Apache Airflow",
    "dbt": "dbt",
    "dataform": "Dataform",
    "snowflake": "Snowflake",
    "databricks": "Databricks",
    "bigquery": "BigQuery",
    "google bigquery": "BigQuery",
    "redshift": "Amazon Redshift",
    "amazon redshift": "Amazon Redshift",
    "synapse": "Azure Synapse",
    "azure synapse analytics": "Azure Synapse",
    # Cloud Platforms
    "aws": "AWS",
    "amazon web services": "AWS",
    "gcp": "GCP",
    "google cloud": "GCP",
    "google cloud platform": "GCP",
    "azure": "Azure",
    "microsoft azure": "Azure",
    # ML / AI / Data Science
    "machine learning": "Machine Learning",
    "ml": "Machine Learning",
    "deep learning": "Deep Learning",
    "dl": "Deep Learning",
    "artificial intelligence": "Artificial Intelligence",
    "ai": "Artificial Intelligence",
    "nlp": "Natural Language Processing",
    "natural language processing": "Natural Language Processing",
    "computer vision": "Computer Vision",
    "cv": "Computer Vision",
    "generative ai": "Generative AI",
    "genai": "Generative AI",
    "llm": "LLMs",
    "llms": "LLMs",
    "large language models": "LLMs",
    "rag": "RAG",
    "scikit-learn": "Scikit-Learn",
    "scikit learn": "Scikit-Learn",
    "sklearn": "Scikit-Learn",
    "pandas": "Pandas",
    "numpy": "NumPy",
    "scipy": "SciPy",
    "tensorflow": "TensorFlow",
    "tf": "TensorFlow",
    "pytorch": "PyTorch",
    "keras": "Keras",
    "xgboost": "XGBoost",
    "lightgbm": "LightGBM",
    "statsmodels": "Statsmodels",
    # Soft skills & Spoken Languages
    "communication": "Communication",
    "communication skills": "Communication",
    "problem solving": "Problem Solving",
    "analytical skills": "Analytical Thinking",
    "critical thinking": "Critical Thinking",
    "teamwork": "Teamwork",
    "collaboration": "Teamwork",
    "presentation skills": "Presentation",
    "stakeholder management": "Stakeholder Management",
    "bahasa malaysia": "Bahasa Malaysia",
    "bahasa melayu": "Bahasa Malaysia",
    "malay": "Bahasa Malaysia",
    "english": "English",
    "mandarin": "Mandarin",
    "chinese": "Mandarin",
}

CANONICAL_TARGETS = sorted(set(CANONICAL_SKILL_MAP.values()))

# Deterministic 1-category-per-skill rules so tool categories strictly hold named software/platforms
# while concepts, practices, and techniques live in Domain Knowledge / Methodology / Statistics.
CANONICAL_SKILL_CATEGORY_MAP: dict[str, str] = {
    **{
        k: "Programming Language"
        for k in (
            "sql",
            "dax",
            "python",
            "r",
            "bash",
            "powershell",
            "c#",
            "c++",
            "java",
            "scala",
            "javascript",
            "typescript",
            "pl/sql",
            "t-sql",
            "vba",
            "shell scripting",
        )
    },
    **{
        k: "Database"
        for k in (
            "bigquery",
            "microsoft sql server",
            "oracle sql",
            "oracle",
            "ibm db2",
            "teradata",
            "postgresql",
            "mysql",
            "access",
            "mongodb",
            "nosql",
            "amazon redshift",
            "database",
            "relational databases",
            "database management",
            "database troubleshooting",
            "data normalization",
            "data querying",
            "complex joins",
            "subqueries",
            "performance tuning",
            "query optimization",
        )
    },
    **{k: "Cloud Platform" for k in ("aws", "azure", "gcp")},
    **{
        k: "BI & Visualisation Tool"
        for k in (
            "power bi",
            "tableau",
            "looker",
            "looker studio",
            "qlik",
            "qlikview",
            "qlik sense",
        )
    },
    **{
        k: "Data Engineering Tool"
        for k in (
            "apache airflow",
            "apache hadoop",
            "apache spark",
            "pyspark",
            "apache kafka",
            "azure synapse",
            "databricks",
            "dbt",
            "dataform",
            "snowflake",
            "microsoft fabric",
            "ssis",
            "informatica bdm",
            "informatica idl",
            "informatica idq",
            "parquet",
        )
    },
    **{
        k: "Domain Knowledge"
        for k in (
            "data warehousing",
            "enterprise data warehousing",
            "business intelligence",
            "data governance",
            "data governance frameworks",
            "cloud computing",
            "cloud data platforms",
        )
    },
    **{
        k: "Methodology"
        for k in (
            "etl",
            "elt",
            "data pipelines",
            "pipeline automation",
            "pipeline management",
            "data integration",
            "data lineage",
            "data mapping",
            "data migration",
            "data tracing",
            "data validation",
            "data cleansing",
            "data modelling",
            "data dictionary",
            "metadata management",
            "metadata documentation",
            "source-to-target mapping",
            "data engineering",
            "workflow automation",
            "technical documentation",
            "software evaluation",
            "root cause analysis",
            "continuous improvement",
            "business analysis",
            "data architecture",
        )
    },
    **{
        k: "Statistics & Analytics"
        for k in (
            "data visualisation",
            "dashboarding",
            "reporting",
            "self-service analytics",
            "statistical modelling",
        )
    },
    **{
        k: "Soft Skill"
        for k in (
            "analytical thinking",
            "data storytelling",
            "communication",
            "problem solving",
            "critical thinking",
            "teamwork",
            "presentation",
            "stakeholder management",
        )
    },
    **{
        k: "Software & Productivity Tool"
        for k in (
            "excel",
            "powerpoint",
            "power apps",
            "power automate",
            "power query",
            "pivot tables",
            "salesforce",
            "sap",
            "s/4hana",
            "servicenow",
        )
    },
}


def load_live_skill_registry(conn) -> dict[str, tuple[str, str]]:
    """
    Load distinct (skill_name, most_common_category) pairs from analytics.extracted_skills
    so new scans stay aligned with existing Gold skills at zero extra token cost.
    """
    registry: dict[str, tuple[str, str]] = {}
    with conn.cursor() as cur:
        cur.execute("""
            SELECT skill_name, skill_category, COUNT(*) AS cnt
            FROM analytics.extracted_skills
            WHERE skill_name IS NOT NULL AND skill_category IS NOT NULL
            GROUP BY skill_name, skill_category
            ORDER BY COUNT(*) DESC, skill_name ASC, skill_category ASC
        """)
        for skill_name, skill_category, _ in cur.fetchall():
            key = skill_name.strip().lower()
            if key and key not in registry:
                registry[key] = (skill_name.strip(), skill_category)
    return registry


def canonicalise_skill_name(
    raw_name: str,
    live_registry: Optional[dict[str, tuple[str, str]]] = None,
) -> str:
    """
    Map raw skill names to canonical representations using static aliases,
    existing DB skills, and high-similarity (>= 92%) fuzzy matching.
    """
    if not raw_name or not raw_name.strip():
        return raw_name
    cleaned = raw_name.strip()
    key = cleaned.lower()

    if key in CANONICAL_SKILL_MAP:
        return CANONICAL_SKILL_MAP[key]

    if live_registry and key in live_registry:
        return live_registry[key][0]

    targets = list(CANONICAL_TARGETS)
    if live_registry:
        seen_t = set(targets)
        for cname, _ in live_registry.values():
            if cname not in seen_t:
                targets.append(cname)
                seen_t.add(cname)

    if process and fuzz and targets:
        match = process.extractOne(
            cleaned, targets, scorer=fuzz.token_sort_ratio, score_cutoff=92
        )
        if match:
            matched = match[0]
            return CANONICAL_SKILL_MAP.get(matched.lower(), matched)

    return cleaned


def canonicalise_skill_category(
    canon_name: str,
    current_category: Optional[str],
    live_registry: Optional[dict[str, tuple[str, str]]] = None,
) -> Optional[str]:
    """
    Enforce 1 canonical category per skill: explicit rules first, then live DB lock,
    then the model's returned category.
    """
    if not canon_name:
        return current_category
    key = canon_name.strip().lower()
    if key in CANONICAL_SKILL_CATEGORY_MAP:
        return CANONICAL_SKILL_CATEGORY_MAP[key]
    if live_registry and key in live_registry:
        return live_registry[key][1]
    return current_category


CANONICAL_DEGREE_FIELD_MAP: dict[str, str] = {
    "cs": "Computer Science",
    "comp sci": "Computer Science",
    "computer science": "Computer Science",
    "ds": "Data Science",
    "data science": "Data Science",
    "it": "Information Technology",
    "information technology": "Information Technology",
    "is": "Information Systems",
    "information systems": "Information Systems",
    "mis": "Management Information Systems",
    "management information systems": "Management Information Systems",
    "bis": "Business Information Systems",
    "business information systems": "Business Information Systems",
    "math": "Mathematics",
    "maths": "Mathematics",
    "mathematics": "Mathematics",
    "stats": "Statistics",
    "statistics": "Statistics",
    "econ": "Economics",
    "economics": "Economics",
    "ba": "Business Analytics",
    "business analytics": "Business Analytics",
    "da": "Data Analytics",
    "data analytics": "Data Analytics",
    "se": "Software Engineering",
    "software engineering": "Software Engineering",
    "quantitative discipline": "Quantitative Discipline",
    "quantitative field": "Quantitative Discipline",
    "any": "Any field",
    "any field": "Any field",
    "any discipline": "Any field",
}
CANONICAL_DEGREE_TARGETS = sorted(set(CANONICAL_DEGREE_FIELD_MAP.values()))

CANONICAL_CERTIFICATION_MAP: dict[str, str] = {
    "az-900": "Azure Fundamentals",
    "microsoft certified: azure fundamentals": "Azure Fundamentals",
    "azure fundamentals": "Azure Fundamentals",
    "dp-203": "Azure Data Engineer",
    "microsoft certified: azure data engineer associate": "Azure Data Engineer",
    "azure data engineer": "Azure Data Engineer",
    "dp-100": "Azure Data Scientist",
    "microsoft certified: azure data scientist associate": "Azure Data Scientist",
    "azure data scientist": "Azure Data Scientist",
    "pl-300": "Microsoft Power BI Associate",
    "microsoft power bi data analyst associate": "Microsoft Power BI Associate",
    "microsoft power bi associate": "Microsoft Power BI Associate",
    "aws certified data engineer - associate": "AWS Certified Data Engineer",
    "aws certified data engineer": "AWS Certified Data Engineer",
    "gcp professional data engineer": "Google Cloud Professional Data Engineer",
    "google cloud professional data engineer": "Google Cloud Professional Data Engineer",
    "google data analytics professional certificate": "Google Data Analytics",
    "google data analytics": "Google Data Analytics",
    "comptia data+": "CompTIA Data+",
    "pmp": "PMP",
    "project management professional": "PMP",
    "cfa": "CFA",
    "chartered financial analyst": "CFA",
    "acca": "ACCA",
}
CANONICAL_CERT_TARGETS = sorted(set(CANONICAL_CERTIFICATION_MAP.values()))


def _load_live_term_registry(conn, table_name: str, column_name: str) -> dict[str, str]:
    """Load distinct non-null values from a Gold enrichment column ordered by frequency."""
    registry: dict[str, str] = {}
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT {column_name}, COUNT(*) AS cnt
            FROM {table_name}
            WHERE {column_name} IS NOT NULL AND TRIM({column_name}) <> ''
            GROUP BY {column_name}
            ORDER BY COUNT(*) DESC, {column_name} ASC
            """
        )
        for val, _ in cur.fetchall():
            cleaned = val.strip()
            key = cleaned.lower()
            if key and key not in registry:
                registry[key] = cleaned
    return registry


def load_live_education_registry(conn) -> dict[str, str]:
    """Load canonical degree_field registry from analytics.job_education_requirements."""
    return _load_live_term_registry(
        conn, "analytics.job_education_requirements", "degree_field"
    )


def load_live_certification_registry(conn) -> dict[str, str]:
    """Load canonical certification_name registry from analytics.job_certifications."""
    return _load_live_term_registry(
        conn, "analytics.job_certifications", "certification_name"
    )


def _canonicalise_term(
    raw_value: Optional[str],
    alias_map: dict[str, str],
    base_targets: list[str],
    live_registry: Optional[dict[str, str]] = None,
) -> Optional[str]:
    """Resolve an extracted value against alias map, live DB registry, and rapidfuzz."""
    if not raw_value or not raw_value.strip():
        return None
    cleaned = raw_value.strip()
    key = cleaned.lower()

    if key in alias_map:
        return alias_map[key]
    if live_registry and key in live_registry:
        return live_registry[key]

    targets = list(base_targets)
    if live_registry:
        seen_t = set(targets)
        for cname in live_registry.values():
            if cname not in seen_t:
                targets.append(cname)
                seen_t.add(cname)

    if process and fuzz and targets:
        match = process.extractOne(
            cleaned, targets, scorer=fuzz.token_sort_ratio, score_cutoff=92
        )
        if match:
            matched = match[0]
            return alias_map.get(matched.lower(), matched)

    return cleaned


def canonicalise_degree_field(
    raw_field: Optional[str],
    live_edu_registry: Optional[dict[str, str]] = None,
) -> Optional[str]:
    """Normalise an education degree_field against aliases, live DB values, and fuzzy matches."""
    return _canonicalise_term(
        raw_field,
        CANONICAL_DEGREE_FIELD_MAP,
        CANONICAL_DEGREE_TARGETS,
        live_edu_registry,
    )


def canonicalise_certification_name(
    raw_cert: Optional[str],
    live_cert_registry: Optional[dict[str, str]] = None,
) -> Optional[str]:
    """Normalise a certification_name against aliases, live DB values, and fuzzy matches."""
    return _canonicalise_term(
        raw_cert,
        CANONICAL_CERTIFICATION_MAP,
        CANONICAL_CERT_TARGETS,
        live_cert_registry,
    )


# ══════════════════════════════════════════════════════════════════════════════
# Controlled vocabularies
# These lists are enforced by the JSON schema, so OpenAI can ONLY return
# one of these values (or null). This is what keeps every row consistent.
# ══════════════════════════════════════════════════════════════════════════════

JobFunction = Literal[
    "Data Analyst",
    "Data Scientist",
    "Data Engineer",
    "Machine Learning Engineer",
    "Business Intelligence Analyst",
    "AI Engineer",
    "Other",
]

MalaysianState = Literal[
    "Johor",
    "Kedah",
    "Kelantan",
    "Melaka",
    "Negeri Sembilan",
    "Pahang",
    "Penang",
    "Perak",
    "Perlis",
    "Sabah",
    "Sarawak",
    "Selangor",
    "Terengganu",
    "Kuala Lumpur",
    "Putrajaya",
    "Labuan",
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


# ══════════════════════════════════════════════════════════════════════════════
# Response schema (Pydantic)
# Lean schema definitions; rules live in SYSTEM_PROMPT to avoid duplicate tokens.
# ══════════════════════════════════════════════════════════════════════════════


class SkillItem(BaseModel):
    skill_name: str
    skill_category: Optional[SkillCategory] = None
    requirement_type: Optional[RequirementType] = None
    proficiency_level: Optional[ProficiencyLevel] = None


class EducationItem(BaseModel):
    degree_level: Optional[DegreeLevel] = None
    degree_field: Optional[str] = None
    requirement_type: Optional[RequirementType] = None


class ExperienceItem(BaseModel):
    min_years: Optional[int] = None
    max_years: Optional[int] = None
    fresh_grad_accepted: Optional[bool] = None


class CertificationItem(BaseModel):
    certification_name: str
    requirement_type: Optional[RequirementType] = None


class JobExtraction(BaseModel):
    job_function: JobFunction
    job_city: Optional[str] = None
    job_state: Optional[MalaysianState] = None
    job_is_remote: Optional[bool] = None
    job_min_salary: Optional[float] = None
    job_max_salary: Optional[float] = None
    job_salary_period: Optional[SalaryPeriod] = None
    degree_flexibility: Optional[bool] = None
    skills: list[SkillItem] = Field(default_factory=list)
    education: list[EducationItem] = Field(default_factory=list)
    experience: Optional[ExperienceItem] = None
    certifications: list[CertificationItem] = Field(default_factory=list)


# ══════════════════════════════════════════════════════════════════════════════
# System prompt
# Compact high-density extraction specification; output shape enforced by Pydantic.
# ══════════════════════════════════════════════════════════════════════════════

SYSTEM_PROMPT = """
Extract structured data from a Malaysian job posting. Only extract facts stated or clearly implied; never guess. Return null (or [] for lists) when absent. Output English values even if the posting is in Bahasa Malaysia or Mandarin.

1. JOB FUNCTION (based on day-to-day duties, not just title):
- Data Analyst: BI reporting, dashboards, ad-hoc SQL/Excel insight.
- Data Scientist: statistical modelling, experimentation, predictive ML research.
- Data Engineer: ETL/ELT pipelines, data warehouses, big data platforms.
- Machine Learning Engineer: deploying/maintaining ML models in production, MLOps.
- Business Intelligence Analyst: Power BI/Tableau/Looker, semantic models, KPI reporting.
- AI Engineer: LLM/GenAI apps, RAG, agents, prompt engineering.
- Other: non-data primary role.

2. LOCATION & REMOTE:
- job_city: Malaysian city/town in proper case (e.g. "Petaling Jaya", "Cyberjaya", "Bayan Lepas").
- job_state: infer state from city if unambiguous (Cyberjaya/PJ/Shah Alam -> Selangor; Bayan Lepas/George Town -> Penang; JB -> Johor; KL -> Kuala Lumpur). Ignore company HQ addresses in "About Us" unless the role is based there. Return null if outside Malaysia or unknown.
- job_is_remote: true only if 100% remote/WFH; false if on-site or hybrid; null if unstated.

3. SALARY (MYR / RM basic salary only; ignore allowances/bonuses/foreign currencies/"competitive"):
- Plain numbers ("RM 5k" -> 5000). Range "RM 5,000-8,000" -> min=5000, max=8000.
- Single figure "RM 6,000" -> min=6000, max=6000. "Up to RM 8k" -> min=null, max=8000. "From RM 5k" -> min=5000, max=null.
- job_salary_period: "MONTH" (default for MYR salaries unless stated otherwise), "YEAR", or "HOUR". Null if no salary.

4. SKILLS:
- Extract distinct technical tools, techniques, soft skills, and spoken languages actually required/preferred.
- Use canonical British spelling and names ("MS Excel"->"Excel", "PowerBI"->"Power BI", "Amazon Web Services"->"AWS", "Spark"->"Apache Spark", "Malay"->"Bahasa Malaysia", "Data Visualization"->"Data Visualisation", "Data Modeling"->"Data Modelling"). Split combined mentions ("Python/R" -> two items). No duplicates.
- Strict category rule: "* Tool" categories ("Data Engineering Tool", "BI & Visualisation Tool", "Software & Productivity Tool") are strictly for named software/platforms (e.g. Power BI, Apache Airflow, Databricks, Excel). Place concepts/practices ("Data Warehousing", "Data Governance", "Business Intelligence") in "Domain Knowledge"; workflow/engineering practices ("ETL", "Data Pipelines", "Data Cleansing", "Data Modelling") in "Methodology"; analytical outputs ("Data Visualisation", "Dashboarding", "Reporting") in "Statistics & Analytics"; "SQL" in "Programming Language"; engines like "BigQuery"/"PostgreSQL" in "Database".
- requirement_type: "preferred" if nice-to-have/advantage/plus; otherwise "required".
- proficiency_level: "advanced" (expert/strong), "intermediate" (working knowledge), "beginner" (basic), or null if unstated.

5. EDUCATION & DEGREE FLEXIBILITY:
- One item per field of study ("Computer Science, Data Science or related" -> two items: "Computer Science", "Data Science"; do not create an item for "related field"). Use "Any field" if any discipline is accepted, or null if only level is stated.
- degree_level: "Degree" alone -> "Bachelor's"; "Postgraduate" -> "Master's".
- degree_flexibility: true if "or related/equivalent field" or any discipline accepted; false if strict list; null if education unmentioned.

6. EXPERIENCE & CERTIFICATIONS:
- Experience: overall role years ("3-5 yrs" -> min=3, max=5; "2+ yrs" -> min=2, max=null). fresh_grad_accepted: true if fresh grads/entry-level welcomed; false if prior experience required; null if unmentioned. Return null for whole object if unmentioned.
- Certifications: only specific named professional certifications (e.g. "PMP", "AWS Certified Data Engineer"). Ignore degrees or generic "relevant certifications".
""".strip()


# ══════════════════════════════════════════════════════════════════════════════
# Rule-based fields (no LLM, free)
# ══════════════════════════════════════════════════════════════════════════════


def derive_seniority(job_title: str) -> str:
    """
    Keyword match on the job title. Order matters: the most senior match wins,
    so "Senior Manager" -> Manager and "Lead Data Engineer" -> Lead.
    """
    title = (job_title or "").lower()
    rules = [
        ("Intern", r"\b(intern|internship|industrial training|trainee)\b"),
        ("Manager", r"\b(manager|head|director|vp|vice president|chief)\b"),
        ("Lead", r"\b(lead|principal|staff|architect)\b"),
        ("Senior", r"\b(senior|sr\.?|snr)\b"),
        ("Junior", r"\b(junior|jr\.?|graduate|entry[- ]level|fresh)\b"),
    ]
    for label, pattern in rules:
        if re.search(pattern, title):
            return label
    return "Mid"


def derive_work_arrangement(description: str, job_location: str, job_is_remote) -> str:
    """
    Hybrid is checked first because hybrid postings often also mention 'remote'.
    Falls back to the job_is_remote flag, then defaults to On-site.
    """
    text = (description or "").lower()
    if re.search(r"\bhybrid\b", text):
        return "Hybrid"
    if re.search(
        r"fully remote|100% remote|remote[- ]first|work from home|work-from-home|\bwfh\b|remote (role|position|work|job)",
        text,
    ):
        return "Remote"
    if (job_location or "").strip().lower() == "anywhere":
        return "Remote"
    if job_is_remote is True:
        return "Remote"
    return "On-site"


def calculate_mid_salary(min_salary, max_salary):
    """Midpoint of the range. NULL unless both ends are known."""
    if min_salary is None or max_salary is None:
        return None
    return (float(min_salary) + float(max_salary)) / 2


def calculate_monthly_salaries(min_salary, max_salary, period):
    """
    Normalise min_salary and max_salary to monthly amounts in Malaysian Ringgit (MYR).
    Period conversions:
      - 'MONTH' or missing/null: * 1.0 (standard Malaysian monthly listing)
      - 'YEAR' or 'ANNUAL': / 12.0
      - 'HOUR': * 160.0 (40 hours/week * 4 weeks)

    Returns:
      (monthly_min, monthly_max, monthly_myr, is_estimated)
      - monthly_min: float or None
      - monthly_max: float or None
      - monthly_myr: float or None (canonical salary target)
      - is_estimated: bool or None (True if derived from single bound or converted from non-monthly)
    """
    if min_salary is None and max_salary is None:
        return None, None, None, None

    period_str = (period or "MONTH").upper()
    if "YEAR" in period_str or "ANNUAL" in period_str:
        multiplier = 1.0 / 12.0
        period_converted = True
    elif "HOUR" in period_str:
        multiplier = 160.0
        period_converted = True
    else:
        multiplier = 1.0
        period_converted = False

    m_min = round(float(min_salary) * multiplier, 2) if min_salary is not None else None
    m_max = round(float(max_salary) * multiplier, 2) if max_salary is not None else None

    if m_min is not None and m_max is not None:
        m_myr = round((m_min + m_max) / 2.0, 2)
        is_est = True if period_converted else False
    elif m_min is not None:
        m_myr = m_min
        is_est = True
    elif m_max is not None:
        m_myr = m_max
        is_est = True
    else:
        m_myr = None
        is_est = None

    return m_min, m_max, m_myr, is_est


# ══════════════════════════════════════════════════════════════════════════════
# OpenAI call
# ══════════════════════════════════════════════════════════════════════════════


def select_relevant_db_terms(
    text: str,
    candidates: list[str],
    top_k: int,
) -> list[str]:
    """
    Score candidate DB terms against `text` locally (0 extra API calls) using
    exact word-boundary matching first, then multi-word token overlap.
    Prevents short tokens such as 'R' or 'IT' from matching inside unrelated words.
    """
    if not text or not candidates or top_k <= 0:
        return []

    text_lower = text.lower()
    text_tokens = set(re.findall(r"[a-z0-9]+", text_lower))
    scored: list[tuple[float, str]] = []

    for term in candidates:
        term_clean = (term or "").strip()
        if not term_clean:
            continue
        term_lower = term_clean.lower()

        if re.search(rf"(?<![a-z0-9]){re.escape(term_lower)}(?![a-z0-9])", text_lower):
            scored.append((100.0, term_clean))
            continue

        term_tokens = re.findall(r"[a-z0-9]+", term_lower)
        if len(term_tokens) >= 2:
            meaningful_overlap = [
                tok for tok in term_tokens if len(tok) >= 3 and tok in text_tokens
            ]
            if meaningful_overlap:
                all_overlap = sum(1 for tok in term_tokens if tok in text_tokens)
                score = (all_overlap / len(term_tokens)) * 80.0
                if score >= 40.0:
                    scored.append((score, term_clean))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [term for _, term in scored[:top_k]]


def build_db_reference_hint(
    job: dict,
    live_registry: Optional[dict[str, tuple[str, str]]] = None,
    live_edu_registry: Optional[dict[str, str]] = None,
    live_cert_registry: Optional[dict[str, str]] = None,
    max_skills: int = 25,
    max_edu: int = 10,
    max_certs: int = 8,
) -> str:
    """
    Build a compact per-job reference hint block from live DB terms to inject into
    USER_PROMPT while keeping SYSTEM_PROMPT 100% static for prompt caching.
    """
    combined_text = f"{job.get('job_title') or ''}\n{job.get('job_description') or ''}"

    skill_cands = sorted({cname for cname, _ in (live_registry or {}).values()})
    edu_cands = sorted(set((live_edu_registry or {}).values()))
    cert_cands = sorted(set((live_cert_registry or {}).values()))

    matched_skills = select_relevant_db_terms(combined_text, skill_cands, max_skills)
    matched_edu = select_relevant_db_terms(combined_text, edu_cands, max_edu)
    matched_certs = select_relevant_db_terms(combined_text, cert_cands, max_certs)

    if not matched_skills and not matched_edu and not matched_certs:
        return ""

    lines = [
        "Relevant DB Reference Terms (if stated or clearly implied in the posting, reuse exact spelling; still extract any new terms not listed):"
    ]
    if matched_skills:
        lines.append(f"- Known Skills: {', '.join(matched_skills)}")
    if matched_edu:
        lines.append(f"- Known Degree Fields: {', '.join(matched_edu)}")
    if matched_certs:
        lines.append(f"- Known Certifications: {', '.join(matched_certs)}")
    return "\n".join(lines)


def build_user_prompt(
    job: dict,
    max_description_len: int = MAX_DESCRIPTION_LEN,
    db_hints: Optional[str] = None,
) -> str:
    description = (job["job_description"] or "")[:max_description_len]
    prompt = (
        f"Job Title: {job['job_title'] or 'Not provided'}\n"
        f"Location: {job['job_location'] or 'Not provided'}\n\n"
        f"Job Description:\n{description or 'Not provided'}"
    )
    if db_hints:
        prompt += f"\n\n{db_hints}"
    return prompt


def extract_with_openai(
    client,
    model: str,
    job: dict,
    reasoning_effort: Optional[str] = DEFAULT_REASONING_EFFORT,
    max_description_len: int = MAX_DESCRIPTION_LEN,
    db_hints: Optional[str] = None,
) -> tuple[JobExtraction, dict]:
    """
    One OpenAI call per job via shared `llm.openai_client.call_openai()`.
    `reasoning_effort` is applied for reasoning models (`gpt-6-luna`) and
    automatically resolved to `"none"` for non-reasoning models (`gpt-4.1-mini`).
    """
    return call_openai(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=build_user_prompt(
            job, max_description_len=max_description_len, db_hints=db_hints
        ),
        model=model,
        reasoning_effort=reasoning_effort,
        response_format=JobExtraction,
        max_retries=MAX_RETRIES,
        client=client,
        trace_name="extract-job-features",
    )


# ══════════════════════════════════════════════════════════════════════════════
# Merge staging + OpenAI
# ══════════════════════════════════════════════════════════════════════════════


def truncate(value, max_len):
    if isinstance(value, str):
        value = value.strip()
        return value[:max_len] if value else None
    return value


def build_analytics_row(job: dict, ext: JobExtraction) -> dict:
    """
    Staging values always win. OpenAI only fills columns that are NULL in staging.
    Salary fields are filled as a group so a staging min is never mixed with an
    OpenAI period (they could describe different things).
    """
    row = dict(job)

    if row["job_city"] is None:
        row["job_city"] = ext.job_city
    if row["job_state"] is None:
        row["job_state"] = ext.job_state
    if row["job_is_remote"] is None:
        row["job_is_remote"] = ext.job_is_remote

    staging_has_salary = (
        row["job_min_salary"] is not None or row["job_max_salary"] is not None
    )
    if not staging_has_salary and (
        ext.job_min_salary is not None or ext.job_max_salary is not None
    ):
        row["job_min_salary"] = ext.job_min_salary
        row["job_max_salary"] = ext.job_max_salary
        row["job_salary_period"] = ext.job_salary_period

    row["mid_salary"] = calculate_mid_salary(
        row["job_min_salary"], row["job_max_salary"]
    )

    # Canonical monthly salary normalisation
    m_min, m_max, m_myr, is_est = calculate_monthly_salaries(
        row["job_min_salary"], row["job_max_salary"], row["job_salary_period"]
    )
    row["monthly_salary_min"] = m_min
    row["monthly_salary_max"] = m_max
    row["monthly_salary_myr"] = m_myr
    row["is_salary_estimated"] = is_est

    row["seniority_level"] = derive_seniority(row["job_title"])
    row["work_arrangement"] = derive_work_arrangement(
        row["job_description"], row["job_location"], row["job_is_remote"]
    )
    row["job_function"] = ext.job_function
    row["degree_flexibility"] = ext.degree_flexibility

    row["job_city"] = truncate(row["job_city"], 255)
    row["job_state"] = truncate(row["job_state"], 100)
    row["job_salary_period"] = truncate(row["job_salary_period"], 20)
    return row


# ══════════════════════════════════════════════════════════════════════════════
# Database
# ══════════════════════════════════════════════════════════════════════════════

STAGING_COLUMNS = [
    "id",
    "job_title",
    "employer_name",
    "job_location",
    "job_city",
    "job_state",
    "job_country",
    "job_employment_type",
    "job_is_remote",
    "job_description",
    "job_min_salary",
    "job_max_salary",
    "job_salary_period",
    "date_posted",
    "job_apply_link",
    "job_publisher",
    "search_query",
    "data_source",
]


def fetch_pending_jobs(conn, limit=None) -> list[dict]:
    """Staging rows that have no matching analytics row yet and are not soft-deleted duplicates."""
    sql = f"""
        SELECT {", ".join("s." + c for c in STAGING_COLUMNS)}
        FROM staging.jobs s
        LEFT JOIN analytics.jobs a ON a.staging_id = s.id
        WHERE a.id IS NULL
          AND s.is_duplicate = FALSE
        ORDER BY s.id
    """
    if limit:
        sql += f" LIMIT {int(limit)}"
    with conn.cursor() as cur:
        cur.execute(sql)
        return [dict(zip(STAGING_COLUMNS, r)) for r in cur.fetchall()]


def fetch_job_by_staging_id(conn, staging_id: int) -> list[dict]:
    """Fetch a specific staging job by id for rescanning (even if already in analytics.jobs)."""
    sql = f"""
        SELECT {", ".join("s." + c for c in STAGING_COLUMNS)}
        FROM staging.jobs s
        WHERE s.id = %s
    """
    with conn.cursor() as cur:
        cur.execute(sql, (staging_id,))
        return [dict(zip(STAGING_COLUMNS, r)) for r in cur.fetchall()]


def get_existing_analytics_job_id(conn, staging_id: int) -> Optional[int]:
    """Return analytics.jobs.id for staging_id if present, else None."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM analytics.jobs WHERE staging_id = %s", (staging_id,)
        )
        res = cur.fetchone()
        return res[0] if res else None


def insert_job_and_enrichments(
    conn,
    row: dict,
    ext: JobExtraction,
    commit: bool = False,
    live_registry: Optional[dict[str, tuple[str, str]]] = None,
    live_edu_registry: Optional[dict[str, str]] = None,
    live_cert_registry: Optional[dict[str, str]] = None,
) -> int:
    """
    Upsert analytics.jobs and replace all child enrichment rows in one transaction.
    Supports both initial loads and in-place rescans without breaking staging_id uniqueness.
    """
    if live_registry is None:
        live_registry = load_live_skill_registry(conn)
    if live_edu_registry is None:
        live_edu_registry = load_live_education_registry(conn)
    if live_cert_registry is None:
        live_cert_registry = load_live_certification_registry(conn)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO analytics.jobs (
                staging_id, job_title, employer_name, job_location, job_city, job_state,
                job_country, job_employment_type, job_is_remote, job_description,
                job_min_salary, job_max_salary, mid_salary, job_salary_period,
                monthly_salary_min, monthly_salary_max, monthly_salary_myr, is_salary_estimated,
                date_posted, job_apply_link, job_publisher, search_query, data_source,
                seniority_level, work_arrangement, job_function, degree_flexibility
            ) VALUES (
                %(id)s, %(job_title)s, %(employer_name)s, %(job_location)s, %(job_city)s, %(job_state)s,
                %(job_country)s, %(job_employment_type)s, %(job_is_remote)s, %(job_description)s,
                %(job_min_salary)s, %(job_max_salary)s, %(mid_salary)s, %(job_salary_period)s,
                %(monthly_salary_min)s, %(monthly_salary_max)s, %(monthly_salary_myr)s, %(is_salary_estimated)s,
                %(date_posted)s, %(job_apply_link)s, %(job_publisher)s, %(search_query)s, %(data_source)s,
                %(seniority_level)s, %(work_arrangement)s, %(job_function)s, %(degree_flexibility)s
            )
            ON CONFLICT (staging_id) DO UPDATE SET
                job_title           = EXCLUDED.job_title,
                employer_name       = EXCLUDED.employer_name,
                job_location        = EXCLUDED.job_location,
                job_city            = EXCLUDED.job_city,
                job_state           = EXCLUDED.job_state,
                job_country         = EXCLUDED.job_country,
                job_employment_type = EXCLUDED.job_employment_type,
                job_is_remote       = EXCLUDED.job_is_remote,
                job_description     = EXCLUDED.job_description,
                job_min_salary      = EXCLUDED.job_min_salary,
                job_max_salary      = EXCLUDED.job_max_salary,
                mid_salary          = EXCLUDED.mid_salary,
                job_salary_period   = EXCLUDED.job_salary_period,
                monthly_salary_min  = EXCLUDED.monthly_salary_min,
                monthly_salary_max  = EXCLUDED.monthly_salary_max,
                monthly_salary_myr  = EXCLUDED.monthly_salary_myr,
                is_salary_estimated = EXCLUDED.is_salary_estimated,
                date_posted         = EXCLUDED.date_posted,
                job_apply_link      = EXCLUDED.job_apply_link,
                job_publisher       = EXCLUDED.job_publisher,
                search_query        = EXCLUDED.search_query,
                data_source         = EXCLUDED.data_source,
                seniority_level     = EXCLUDED.seniority_level,
                work_arrangement    = EXCLUDED.work_arrangement,
                job_function        = EXCLUDED.job_function,
                degree_flexibility  = EXCLUDED.degree_flexibility,
                enriched_at         = NOW()
            RETURNING id
        """,
            row,
        )
        job_id = cur.fetchone()[0]

        # Clear existing child rows so rescans leave no stale or conflicting records
        for child_table in (
            "analytics.extracted_skills",
            "analytics.job_education_requirements",
            "analytics.job_experience_requirements",
            "analytics.job_certifications",
        ):
            cur.execute(f"DELETE FROM {child_table} WHERE job_id = %s", (job_id,))

        # Skills: one row per distinct skill (canonical name + 1 canonical category per skill)
        seen = set()
        for s in ext.skills:
            canon_name = truncate(
                canonicalise_skill_name(s.skill_name, live_registry=live_registry), 255
            )
            key = (canon_name or "").strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            canon_cat = canonicalise_skill_category(
                canon_name, s.skill_category, live_registry=live_registry
            )
            if canon_cat and key not in live_registry:
                live_registry[key] = (canon_name, canon_cat)
            cur.execute(
                """
                INSERT INTO analytics.extracted_skills
                    (job_id, skill_name, skill_category, requirement_type, proficiency_level, extraction_source)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (job_id, skill_name) DO NOTHING
            """,
                (
                    job_id,
                    canon_name,
                    canon_cat,
                    s.requirement_type,
                    s.proficiency_level,
                    EXTRACTION_SOURCE,
                ),
            )

        # Education: one row per distinct (degree_level, canonical degree_field)
        seen_edu = set()
        for e in ext.education:
            canon_field = truncate(
                canonicalise_degree_field(
                    e.degree_field, live_edu_registry=live_edu_registry
                ),
                255,
            )
            edu_key = (e.degree_level or "", (canon_field or "").lower())
            if edu_key in seen_edu:
                continue
            seen_edu.add(edu_key)
            if canon_field and canon_field.lower() not in live_edu_registry:
                live_edu_registry[canon_field.lower()] = canon_field
            cur.execute(
                """
                INSERT INTO analytics.job_education_requirements
                    (job_id, degree_level, degree_field, requirement_type, extraction_source)
                VALUES (%s, %s, %s, %s, %s)
            """,
                (
                    job_id,
                    e.degree_level,
                    canon_field,
                    e.requirement_type,
                    EXTRACTION_SOURCE,
                ),
            )

        # Experience: at most one row per job
        x = ext.experience
        if x and (
            x.min_years is not None
            or x.max_years is not None
            or x.fresh_grad_accepted is not None
        ):
            cur.execute(
                """
                INSERT INTO analytics.job_experience_requirements
                    (job_id, min_years, max_years, fresh_grad_accepted, extraction_source)
                VALUES (%s, %s, %s, %s, %s)
            """,
                (
                    job_id,
                    x.min_years,
                    x.max_years,
                    x.fresh_grad_accepted,
                    EXTRACTION_SOURCE,
                ),
            )

        # Certifications: one row per distinct canonical certification
        seen_certs = set()
        for c in ext.certifications:
            canon_cert = truncate(
                canonicalise_certification_name(
                    c.certification_name, live_cert_registry=live_cert_registry
                ),
                255,
            )
            cert_key = (canon_cert or "").lower()
            if not cert_key or cert_key in seen_certs:
                continue
            seen_certs.add(cert_key)
            if canon_cert and cert_key not in live_cert_registry:
                live_cert_registry[cert_key] = canon_cert
            cur.execute(
                """
                INSERT INTO analytics.job_certifications
                    (job_id, certification_name, requirement_type, extraction_source)
                VALUES (%s, %s, %s, %s)
            """,
                (job_id, canon_cert, c.requirement_type, EXTRACTION_SOURCE),
            )

    if commit:
        conn.commit()
    return job_id


def insert_model_scan(
    conn,
    staging_id: int,
    job_id: Optional[int],
    model: str,
    reasoning_effort: Optional[str],
    description_chars: int,
    usage_info: dict,
    ext: Optional[JobExtraction] = None,
    status: str = "success",
    error_message: Optional[str] = None,
    run_mode: str = "pipeline",
) -> int:
    """Insert an audit row into analytics.model_scans and return scan_id."""
    _, eff = resolve_reasoning_effort(model, reasoning_effort)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO analytics.model_scans (
                staging_id, job_id, model_name, reasoning_effort, prompt_version, run_mode,
                description_chars, input_tokens, cached_tokens, output_tokens,
                reasoning_tokens, total_tokens, latency_ms,
                skills_count, education_count, certifications_count,
                extracted_json, status, error_message
            ) VALUES (
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s
            )
            RETURNING scan_id
        """,
            (
                staging_id,
                job_id,
                model,
                eff,
                PROMPT_VERSION,
                run_mode,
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
            ),
        )
        scan_id = cur.fetchone()[0]
    conn.commit()
    return scan_id


# ══════════════════════════════════════════════════════════════════════════════
# Main
# ══════════════════════════════════════════════════════════════════════════════


def run_loader(
    limit=None,
    delay=DEFAULT_DELAY,
    model=DEFAULT_MODEL,
    reasoning_effort=DEFAULT_REASONING_EFFORT,
    rescan_id=None,
    scan_only=False,
    use_db_hints=True,
):
    resolved_model = resolve_model(model)
    _, logged_effort = resolve_reasoning_effort(resolved_model, reasoning_effort)
    client = get_openai_client()
    conn = psycopg2.connect(**DB_CONFIG)
    live_registry = load_live_skill_registry(conn)
    live_edu_registry = load_live_education_registry(conn)
    live_cert_registry = load_live_certification_registry(conn)
    run_mode = "sandbox" if scan_only else "pipeline"

    if rescan_id is not None:
        print(
            f"Rescanning staging id {rescan_id} (scan_only={scan_only}, run_mode={run_mode})..."
        )
        jobs = fetch_job_by_staging_id(conn, rescan_id)
        if not jobs:
            print(f"No row found in staging.jobs with id={rescan_id}.")
    else:
        jobs = fetch_pending_jobs(conn, limit)
        print(f"Found {len(jobs)} staging jobs not yet in analytics.")
    print(
        f"Using model: {resolved_model} (reasoning_effort={logged_effort}, db_hints={use_db_hints})"
    )

    loaded = 0
    failed = []
    filled = {"job_city": 0, "job_state": 0, "job_is_remote": 0, "salary": 0}
    total_tokens = {"input": 0, "cached": 0, "output": 0, "reasoning": 0}

    for i, job in enumerate(jobs, 1):
        print(f"\n[{i}/{len(jobs)}] staging id {job['id']}: {job['job_title']}")
        desc_chars = len(job["job_description"] or "")
        try:
            db_hints = (
                build_db_reference_hint(
                    job,
                    live_registry=live_registry,
                    live_edu_registry=live_edu_registry,
                    live_cert_registry=live_cert_registry,
                )
                if use_db_hints
                else None
            )
            ext, usage_info = extract_with_openai(
                client,
                resolved_model,
                job,
                reasoning_effort=reasoning_effort,
                db_hints=db_hints,
            )
            for k in total_tokens:
                total_tokens[k] += usage_info.get(k, 0)

            row = build_analytics_row(job, ext)
            if scan_only:
                job_id = get_existing_analytics_job_id(conn, job["id"])
            else:
                for col in ("job_city", "job_state", "job_is_remote"):
                    if job[col] is None and row[col] is not None:
                        filled[col] += 1
                if (
                    job["job_min_salary"] is None
                    and job["job_max_salary"] is None
                    and (
                        row["job_min_salary"] is not None
                        or row["job_max_salary"] is not None
                    )
                ):
                    filled["salary"] += 1

                job_id = insert_job_and_enrichments(
                    conn,
                    row,
                    ext,
                    commit=False,
                    live_registry=live_registry,
                    live_edu_registry=live_edu_registry,
                    live_cert_registry=live_cert_registry,
                )
                loaded += 1

            scan_id = insert_model_scan(
                conn,
                job["id"],
                job_id,
                usage_info["model"],
                usage_info["reasoning_effort"],
                desc_chars,
                usage_info,
                ext=ext,
                status="success",
                run_mode=run_mode,
            )
            print(
                f"    scan_id={scan_id} | {row['job_function']} | {row['seniority_level']} | {row['work_arrangement']} | "
                f"{row['job_city']}, {row['job_state']} | "
                f"skills={len(ext.skills)} edu={len(ext.education)} certs={len(ext.certifications)} | "
                f"tokens(in={usage_info['input']}, cached={usage_info['cached']}, out={usage_info['output']}, reasoning={usage_info['reasoning']}) | "
                f"{usage_info['latency_ms']}ms"
            )
        except Exception as e:
            conn.rollback()
            failed.append(job["id"])
            print(f"    FAILED: {type(e).__name__}: {e}")
            try:
                insert_model_scan(
                    conn,
                    job["id"],
                    None,
                    resolved_model,
                    logged_effort,
                    desc_chars,
                    {},
                    ext=None,
                    status="failed",
                    error_message=str(e),
                    run_mode=run_mode,
                )
            except Exception as log_err:
                conn.rollback()
                print(f"    Warning: could not log failed scan ({log_err})")

        if i < len(jobs):
            time.sleep(delay)

    ok_count = loaded if not scan_only else (len(jobs) - len(failed))
    log_pipeline_run(
        conn,
        stage="analytics_load",
        data_source="jsearch",
        search_query=f"model={resolved_model} effort={logged_effort} mode={run_mode}",
        analytics_inserted=loaded,
        records_failed=len(failed),
        status=compute_run_status(ok_count, len(failed)),
        error_message=f"Failed staging IDs: {failed}" if failed else None,
    )
    conn.close()
    flush_langfuse()

    print("\n" + "=" * 60)
    print("Analytics load complete.")
    print(f"  Loaded:  {loaded}")
    print(f"  Failed:  {len(failed)}  (will be retried on the next run)")
    if failed:
        print(f"  Failed staging ids: {failed}")
    print(
        f"  Tokens:  in={total_tokens['input']} | cached={total_tokens['cached']} | "
        f"out={total_tokens['output']} (reasoning={total_tokens['reasoning']}) | "
        f"total={total_tokens['input'] + total_tokens['output']}"
    )
    print("  NULLs filled by OpenAI:")
    for k, v in filled.items():
        print(f"    {k:<14} {v}")
    print("=" * 60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Load staging.jobs into analytics with OpenAI extraction."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Only process this many jobs (use for testing).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_DELAY,
        help="Seconds to wait between OpenAI calls.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL,
        help=f"OpenAI model ID or alias ('fast', 'reasoning', 'reasoning_alt'; default: {DEFAULT_MODEL}).",
    )
    parser.add_argument(
        "--reasoning-effort",
        type=str,
        default=DEFAULT_REASONING_EFFORT,
        choices=["low", "medium", "high", "default", "none"],
        help=f"Reasoning effort for reasoning models like gpt-6-luna (default: {DEFAULT_REASONING_EFFORT}).",
    )
    parser.add_argument(
        "--rescan-id",
        type=int,
        default=None,
        help="Rescan a specific staging.jobs id and log a new scan_id in analytics.model_scans.",
    )
    parser.add_argument(
        "--scan-only",
        action="store_true",
        help="Log the scan in analytics.model_scans without writing to analytics.jobs.",
    )
    parser.add_argument(
        "--no-db-hints",
        action="store_true",
        help="Disable per-job Option 2 live DB reference hints inside USER_PROMPT.",
    )
    args = parser.parse_args()

    print("=" * 60)
    print(f"Analytics Loader  (staging -> analytics)   model: {args.model}")
    print("=" * 60)
    run_loader(
        limit=args.limit,
        delay=args.delay,
        model=args.model,
        reasoning_effort=args.reasoning_effort,
        rescan_id=args.rescan_id,
        scan_only=args.scan_only,
        use_db_hints=not args.no_db_hints,
    )
