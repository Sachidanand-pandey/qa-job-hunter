"""Filtering, experience parsing, skill detection, and location/visa classification."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import re

from qa_job_hunter.contact_extractor import html_to_text
from qa_job_hunter.models import JobCategory, RawJob

# High-signal QA Automation titles.
STRONG_QA_TITLE_RE = re.compile(
    r"(?i)\b("
    r"qa\s*automation|automation\s*qa|test\s*automation|automation\s*test(?:er|ing)?|"
    r"sdet|software\s+(?:development\s+)?engineer\s+in\s+test|"
    r"quality\s+automation|automation\s+(?:quality|qe)|"
    r"playwright|selenium|cypress|appium|tosca|katalon|restassured"
    r")\b"
)

# Broader software QA, Manual QA, and Software Test Engineer titles.
BROAD_QA_TITLE_RE = re.compile(
    r"(?i)\b("
    r"qa\s+engineer|quality\s+(?:assurance\s+)?engineer|qe\s+engineer|"
    r"quality\s+analyst|qa\s+analyst|qa\s+lead|software\s+test\s+engineer|"
    r"test\s+engineer|testing\s+engineer|software\s+tester|qa\s+tester|"
    r"manual\s+qa(?:\s+(?:engineer|tester|analyst|lead))?|manual\s+test(?:er|ing)?(?:\s+engineer)?|"
    r"qa\s+specialist|test\s+analyst|quality\s+assurance\s+(?:tester|specialist|analyst)"
    r")\b"
)

AUTOMATION_TECH_KEYWORDS: dict[str, re.Pattern[str]] = {
    "Selenium": re.compile(r"(?i)\bselenium\b"),
    "Playwright": re.compile(r"(?i)\bplaywright\b"),
    "Cypress": re.compile(r"(?i)\bcypress\b"),
    "Appium": re.compile(r"(?i)\bappium\b"),
    "RestAssured": re.compile(r"(?i)\brest[\s\-]?assured\b"),
    "Pytest": re.compile(r"(?i)\bpytest\b"),
    "TestNG": re.compile(r"(?i)\btestng\b"),
    "JUnit": re.compile(r"(?i)\bjunit\b"),
    "Cucumber/BDD": re.compile(r"(?i)\b(?:cucumber|behave|bdd)\b"),
    "API Testing": re.compile(r"(?i)\b(?:api\s+test(?:ing)?|api\s+automation|postman)\b"),
    "Java": re.compile(r"(?i)\bjava\b(?!script)"),
    "Python": re.compile(r"(?i)\bpython\b"),
    "JavaScript/TS": re.compile(r"(?i)\b(?:javascript|typescript)\b"),
    "CI/CD": re.compile(r"(?i)\b(?:jenkins|github\s+actions|gitlab\s+ci|ci/cd)\b"),
    "JMeter/Perf": re.compile(r"(?i)\b(?:jmeter|k6|gatling|locust|load\s+testing)\b"),
    "Robot Framework": re.compile(r"(?i)\brobot\s+framework\b"),
    "Katalon/Tosca": re.compile(r"(?i)\b(?:katalon|tosca)\b"),
    "Manual/Regression": re.compile(r"(?i)\b(?:manual\s+testing|regression\s+testing|functional\s+testing|exploratory\s+testing)\b"),
    "SQL/ETL": re.compile(r"(?i)\b(?:sql|etl\s+testing|data\s+validation)\b"),
    "JIRA/ALM": re.compile(r"(?i)\b(?:jira|alm|test\s+plans?|test\s+cases?)\b"),
}

AUTOMATION_CONCEPT_RE = re.compile(
    r"(?i)\b(?:test\s+automation|automation\s+framework|automated\s+test(?:s|ing)?|"
    r"e2e\s+test(?:s|ing)?|end-to-end\s+test(?:s|ing)?|ui\s+automation|mobile\s+automation)\b"
)

NON_SOFTWARE_QA_RE = re.compile(
    r"(?i)\b(?:marketing\s+automation|sales\s+automation|industrial\s+automation|"
    r"plc\b|scada\b|warehouse\s+automation|building\s+automation|home\s+automation|"
    r"gmp\b|fda\b|clinical\s+trial|food\s+safety|pharma(?:ceutical)?|cnc\b|welding|"
    r"manufacturing\s+quality|mechanical|civil\s+engineer|pcb\s+assembly|automotive\s+plant)\b"
)

SOFTWARE_QA_CONTEXT_RE = re.compile(
    r"(?i)\b(?:software|web|mobile|app|application|api|qa|sdlc|stlc|agile|scrum|"
    r"regression|smoke|sanity|bug|defect|jira|alm|test\s*case|test\s*plan|uat|"
    r"selenium|cypress|playwright|appium|manual\s+testing|functional\s+testing|sql|browser)\b"
)

EXPERIENCE_RANGE_RE = re.compile(
    r"(?i)\b(\d{1,2}(?:\.\d+)?)\s*(?:-|–|—|to)\s*(\d{1,2}(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\b"
)
EXPERIENCE_PLUS_RE = re.compile(
    r"(?i)\b(?:min(?:imum)?\.?\s+|at\s+least\s+)?(\d{1,2}(?:\.\d+)?)\s*\+\s*(?:years?|yrs?)\b"
)
EXPERIENCE_MIN_RE = re.compile(
    r"(?i)\b(?:min(?:imum)?\.?|at\s+least)\s+(\d{1,2}(?:\.\d+)?)\s*(?:years?|yrs?)\b"
)
EXPERIENCE_SINGLE_RE = re.compile(
    r"(?i)\b(\d{1,2}(?:\.\d+)?)\s*(?:years?|yrs?)\s+(?:of\s+)?(?:experience|exp\b|in\s+(?:qa|test|automation))"
)

JUNIOR_TITLE_RE = re.compile(r"(?i)\b(?:intern|internship|trainee|fresher|entry[\s\-]?level|junior|jr\.?)\b")
TOO_SENIOR_TITLE_RE = re.compile(r"(?i)\b(?:director|vp\b|vice\s+president|head\s+of|principal|distinguished)\b")

NEGATIVE_VISA_RE = re.compile(
    r"(?i)(?:"
    r"no\s+visa\s+sponsorship|not\s+(?:able\s+to\s+)?sponsor|unable\s+to\s+sponsor|"
    r"cannot\s+sponsor|can't\s+sponsor|won't\s+sponsor|will\s+not\s+sponsor|"
    r"do\s+not\s+sponsor|without\s+(?:visa\s+)?sponsorship|"
    r"sponsorship\s+(?:is\s+)?not\s+(?:available|offered|provided)"
    r")"
)

POSITIVE_VISA_RE = re.compile(
    r"(?i)\b(?:"
    r"visa\s+sponsorship|visa\s+support|sponsor(?:s|ing)?\s+(?:work\s+)?visas?|"
    r"sponsorship\s+(?:available|provided|offered)|"
    r"relocation\s+(?:package|assistance|support|provided|available)|"
    r"eu\s+blue\s+card|blue\s+card|skilled\s+worker\s+visa|"
    r"work\s+permit\s+(?:sponsorship|support|provided)|"
    r"visa\s+and\s+relocation|relocate\s+(?:to|abroad)"
    r")\b"
)

INDIA_CITIES_RE = re.compile(
    r"(?i)\b(?:"
    r"india|pan[\s\-]?india|"
    r"karnataka|maharashtra|telangana|tamil\s+nadu|andhra\s+pradesh|"
    r"uttar\s+pradesh|haryana|gujarat|kerala|west\s+bengal|rajasthan|madhya\s+pradesh|punjab|odisha|"
    r"bengaluru|bangalore|hyderabad|pune|chennai|mumbai|navi\s+mumbai|thane|"
    r"noida|greater\s+noida|noida\s+extension|gurugram|gurgaon|manesar|"
    r"delhi|new\s+delhi|delhi[\s/\-&]*ncr|(?:gurugram|gurgaon|noida)[\s/\-&]*ncr|ncr\s*,?\s*india|faridabad|ghaziabad|"
    r"kolkata|ahmedabad|kochi|cochin|trivandrum|thiruvananthapuram|indore|lucknow|surat|"
    r"jaipur|chandigarh|mohali|sas\s+nagar|s\.a\.s\.?\s+nagar|sahibzada\s+ajit\s+singh\s+nagar|panchkula|zirakpur|tricity|"
    r"coimbatore|vadodara|bhubaneswar|nagpur|mysuru|mysore|"
    r"visakhapatnam|vishakhapatnam|vizag|mangalore|mangaluru|nashik|vijayawada|guwahati|dehradun"
    r")\b"
)

DEFAULT_TARGET_CITIES: tuple[str, ...] = ("gurgaon", "noida", "delhi ncr", "mohali")

_CITY_ALIAS_PATTERNS: dict[str, re.Pattern[str]] = {
    "gurgaon": re.compile(r"(?i)\b(?:gurgaon|gurugram|manesar)\b"),
    "gurugram": re.compile(r"(?i)\b(?:gurgaon|gurugram|manesar)\b"),
    "manesar": re.compile(r"(?i)\b(?:gurgaon|gurugram|manesar)\b"),
    "noida": re.compile(r"(?i)\b(?:noida|greater\s+noida|noida\s+extension)\b"),
    "greater noida": re.compile(r"(?i)\b(?:noida|greater\s+noida|noida\s+extension)\b"),
    "delhi": re.compile(r"(?i)\b(?:delhi|new\s+delhi|delhi[\s/\-&]*ncr)\b"),
    "new delhi": re.compile(r"(?i)\b(?:delhi|new\s+delhi|delhi[\s/\-&]*ncr)\b"),
    "delhi ncr": re.compile(
        r"(?i)\b(?:delhi|new\s+delhi|delhi[\s/\-&]*ncr|(?:gurugram|gurgaon|noida)[\s/\-&]*ncr|"
        r"ncr(?:\s*,?\s*india)?|gurgaon|gurugram|manesar|noida|greater\s+noida|noida\s+extension|faridabad|ghaziabad)\b"
    ),
    "ncr": re.compile(
        r"(?i)\b(?:delhi|new\s+delhi|delhi[\s/\-&]*ncr|(?:gurugram|gurgaon|noida)[\s/\-&]*ncr|"
        r"ncr(?:\s*,?\s*india)?|gurgaon|gurugram|manesar|noida|greater\s+noida|noida\s+extension|faridabad|ghaziabad)\b"
    ),
    "mohali": re.compile(
        r"(?i)\b(?:mohali|sas\s+nagar|s\.a\.s\.?\s+nagar|sahibzada\s+ajit\s+singh\s+nagar|"
        r"zirakpur|chandigarh|panchkula|tricity)\b"
    ),
    "chandigarh": re.compile(
        r"(?i)\b(?:mohali|sas\s+nagar|s\.a\.s\.?\s+nagar|sahibzada\s+ajit\s+singh\s+nagar|"
        r"zirakpur|chandigarh|panchkula|tricity)\b"
    ),
    "bengaluru": re.compile(r"(?i)\b(?:bengaluru|bangalore)\b"),
    "bangalore": re.compile(r"(?i)\b(?:bengaluru|bangalore)\b"),
}


def matches_cities(
    location: str,
    title: str = "",
    cities: list[str] | tuple[str, ...] | None = None,
) -> bool:
    """Return True when location/title matches any requested city or region alias."""
    if not cities:
        return True
    cleaned = [re.sub(r"[\s\-_/]+", " ", c).strip().lower() for c in cities if c and c.strip()]
    if not cleaned:
        return True
    haystack = f"{location}\n{title}"
    for city in cleaned:
        pattern = _CITY_ALIAS_PATTERNS.get(city)
        if pattern is None:
            pattern = re.compile(rf"(?i)\b{re.escape(city)}\b")
        if pattern.search(haystack):
            return True
    return False

INDIA_CODE_RE = re.compile(r",\s*IN\b")

NEGATIVE_REMOTE_RE = re.compile(r"(?i)\b(?:not\s+remote|no\s+remote|non[\s\-]?remote)\b")
REMOTE_RE = re.compile(
    r"(?i)\b(?:remote|work\s+from\s+home|wfh|telecommute|fully\s+distributed|work\s+from\s+anywhere)\b"
)
HYBRID_RE = re.compile(r"(?i)\bhybrid\b")

# Freelance / Contract signals (avoid false positives like "permanent contract").
FREELANCE_CONTRACT_RE = re.compile(
    r"(?i)\b(?:"
    r"freelance(?:r)?|independent\s+contractor|contractor|subcontractor|"
    r"contract\s+(?:role|position|basis|duration|engagement|to\s+hire|qa|sdet|engineer)|"
    r"c2c|corp[\s\-]to[\s\-]corp|1099|outside\s+ir35|hourly\s+rate|upwork|part[\s\-]time"
    r")\b"
)

PERMANENT_CONTRACT_RE = re.compile(r"(?i)\b(?:permanent|indefinite|full[\s\-]time)\s+contract\b")
# Remote locations clearly open to candidates in India / globally.
OPEN_REMOTE_RE = re.compile(
    r"(?i)\b(?:worldwide|anywhere|global|everywhere|apac)\b"
)

# Remote locations explicitly scoped to other countries/regions.
FOREIGN_ONLY_REMOTE_RE = re.compile(
    r"(?i)\b(?:"
    r"us|usa|u\.s\.|united\s+states|north\s+america|americas|canada|latam|latin\s+america|"
    r"uk|united\s+kingdom|eu|europe|emea|dach|d/at|germany|netherlands|france|spain|"
    r"poland|portugal|ireland|sweden|australia|philippines|singapore|hong\s+kong|"
    r"brazil|mexico|argentina|colombia|remote\s*-\s*us"
    r")\b"
)

ALL_FOREIGN_LANGUAGES = (
    "german",
    "deutsch",
    "dutch",
    "nederlands",
    "french",
    "français",
    "francais",
    "spanish",
    "español",
    "espanol",
    "italian",
    "italiano",
    "polish",
    "polski",
    "portuguese",
    "swedish",
    "danish",
    "norwegian",
    "finnish",
    "japanese",
    "korean",
    "mandarin",
    "chinese",
    "arabic",
    "russian",
    "turkish",
    "czech",
    "hungarian",
)

NON_ENGLISH_JD_RE = re.compile(
    r"(?i)\b(?:"
    r"wir\s+suchen|deine\s+aufgaben|dein\s+profil|unsere\s+anforderungen|"
    r"berufserfahrung|unbefristet|vollzeit|arbeitsort|bewerbung|"
    r"deutschkenntnisse|flie(?:ss|ß)end\s+deutsch|"
    r"wij\s+zoeken|wat\s+ga\s+je\s+doen|wat\s+breng\s+je\s+mee|vloeiend\s+nederlands|"
    r"nous\s+recherchons|vos\s+missions|profil\s+recherché"
    r")\b"
)

OPTIONAL_LANGUAGE_RE = re.compile(
    r"(?i)\b(?:plus|bonus|nice\s+to\s+have|preferred|advantage|optional|not\s+required|"
    r"not\s+mandatory|no\s+\w+\s+required|don't\s+need|without)\b"
)

STRICT_FLUENCY_BEFORE_RE = (
    r"(?:fluent|native|business[\s\-]?fluent|c1|c2|b2|mandatory|required|"
    r"must\s+speak|proficient\s+in|proficiency\s+in|strong\s+command\s+of|"
    r"verhandlungssicher\w*|flie(?:ss|ß)end\w*|vloeiend\w*)"
)
STRICT_FLUENCY_AFTER_RE = (
    r"(?:fluent|native|required|mandatory|c1|c2|b2|proficiency|is\s+a\s+must|"
    r"is\s+required|speaker|speaking\s+required)"
)


@dataclass(slots=True)
class ExperienceAnalysis:
    """Result of evaluating a job's experience requirements against target years."""

    matched: bool
    min_years: float | None
    max_years: float | None
    experience_text: str
    match_label: str
    score_bonus: int


@dataclass(slots=True)
class LocationAnalysis:
    """Result of classifying a job into Freelance / Visa-Onsite / Remote / India / Other."""

    category: JobCategory
    country: str
    work_mode: str
    employment_type: str
    is_freelance: bool
    visa_sponsored: bool
    is_eligible: bool


def extract_skills(title: str, description_text: str, tags: list[str] | None = None) -> list[str]:
    """Extract recognized QA automation tools and languages."""
    combined = " ".join([title, description_text, " ".join(tags or [])])
    return [name for name, pattern in AUTOMATION_TECH_KEYWORDS.items() if pattern.search(combined)]


def is_qa_automation_role(title: str, description_text: str, tags: list[str] | None = None) -> bool:
    """Return True if the job is a software QA (Automation, Manual, Software Test, or SDET) role."""
    clean_title = (title or "").strip()
    if not clean_title:
        return False
    combined = " ".join([clean_title, description_text, " ".join(tags or [])])

    if NON_SOFTWARE_QA_RE.search(combined) and not STRONG_QA_TITLE_RE.search(clean_title):
        return False

    if STRONG_QA_TITLE_RE.search(clean_title):
        return True

    if BROAD_QA_TITLE_RE.search(clean_title):
        if description_text.strip():
            return bool(
                SOFTWARE_QA_CONTEXT_RE.search(combined)
                or any(p.search(combined) for p in AUTOMATION_TECH_KEYWORDS.values())
                or AUTOMATION_CONCEPT_RE.search(combined)
            )
        return True

    return False


def analyze_experience(
    title: str,
    description_text: str,
    min_target: int = 3,
    max_target: int = 5,
    include_unspecified: bool = True,
) -> ExperienceAnalysis:
    """Parse experience years and check compatibility with the target experience window."""
    if JUNIOR_TITLE_RE.search(title):
        return ExperienceAnalysis(False, 0.0, 2.0, "Junior / Intern", "Rejected (Too Junior)", -50)

    if TOO_SENIOR_TITLE_RE.search(title):
        return ExperienceAnalysis(False, 10.0, None, "Director / Principal", "Rejected (Too Senior)", -50)

    text = f"{title}\n{description_text}"
    candidates: list[tuple[float, float | None, str]] = []

    for match in EXPERIENCE_RANGE_RE.finditer(text):
        low, high = float(match.group(1)), float(match.group(2))
        if 0 <= low <= high <= 20:
            candidates.append((low, high, match.group(0)))

    for match in EXPERIENCE_PLUS_RE.finditer(text):
        low = float(match.group(1))
        if 0 <= low <= 20:
            candidates.append((low, None, match.group(0)))

    for match in EXPERIENCE_MIN_RE.finditer(text):
        low = float(match.group(1))
        if 0 <= low <= 20:
            candidates.append((low, None, match.group(0)))

    for match in EXPERIENCE_SINGLE_RE.finditer(text):
        val = float(match.group(1))
        if 0 <= val <= 20:
            candidates.append((val, val, match.group(0)))

    if not candidates:
        if include_unspecified:
            return ExperienceAnalysis(
                True,
                None,
                None,
                "Not specified",
                "Mid/Senior (Years Unspecified)",
                5,
            )
        return ExperienceAnalysis(False, None, None, "Not specified", "Rejected (Years Unspecified)", 0)

    # Prefer explicit ranges closest to 4-5 years if multiple mentions appear (e.g., team age vs role exp).
    best_exact = None
    for low, high, raw in candidates:
        if high is not None:
            overlaps = low <= max_target and high >= min_target
            if overlaps:
                # Tighter match around 4-5 gets higher score.
                distance = abs(low - min_target) + abs(high - max_target)
                bonus = 35 if distance <= 1.0 else 25
                return ExperienceAnalysis(True, low, high, raw, f"Exact/Overlap ({raw})", bonus)
        else:
            # Open-ended N+ years: 3+, 4+, 5+ fit 3-5 yrs; 2+ is borderline; 6+ is too senior.
            if min_target <= low <= max_target:
                return ExperienceAnalysis(
                    True,
                    low,
                    None,
                    raw,
                    f"Fits {min_target}-{max_target} yrs ({raw})",
                    25,
                )
            if max(1, min_target - 1) <= low < min_target:
                best_exact = ExperienceAnalysis(True, low, None, raw, f"Fits ({raw})", 15)

    if best_exact is not None:
        return best_exact

    first_low, first_high, first_raw = candidates[0]
    if first_high is not None and first_high < min_target:
        return ExperienceAnalysis(False, first_low, first_high, first_raw, f"Rejected Junior ({first_raw})", -30)
    return ExperienceAnalysis(False, first_low, first_high, first_raw, f"Rejected Senior ({first_raw})", -30)


def infer_country(location: str, country_hint: str = "") -> str:
    """Infer a concise country/region label from location text or API country code."""
    if country_hint:
        code = country_hint.strip().upper()
        country_map = {
            "IN": "India",
            "GB": "United Kingdom",
            "UK": "United Kingdom",
            "DE": "Germany",
            "NL": "Netherlands",
            "SG": "Singapore",
            "AE": "UAE",
            "US": "United States",
            "CA": "Canada",
            "AU": "Australia",
            "IE": "Ireland",
            "SE": "Sweden",
            "FR": "France",
        }
        if code in country_map:
            return country_map[code]

    loc = (location or "").strip()
    if INDIA_CITIES_RE.search(loc) or INDIA_CODE_RE.search(loc):
        return "India"

    known_countries = [
        ("Germany", r"\b(?:germany|berlin|munich|münchen|hamburg|frankfurt|stuttgart|cologne)\b"),
        ("Netherlands", r"\b(?:netherlands|amsterdam|rotterdam|utrecht|eindhoven|delft)\b"),
        ("United Kingdom", r"\b(?:united kingdom|uk|london|manchester|edinburgh|bristol|birmingham)\b"),
        ("Ireland", r"\b(?:ireland|dublin|cork|galway)\b"),
        ("Singapore", r"\bsingapore\b"),
        ("UAE", r"\b(?:uae|dubai|abu dhabi|united arab emirates)\b"),
        ("Canada", r"\b(?:canada|toronto|vancouver|montreal|ottawa)\b"),
        ("Australia", r"\b(?:australia|sydney|melbourne|brisbane|perth)\b"),
        ("Sweden", r"\b(?:sweden|stockholm|gothenburg)\b"),
        ("Spain", r"\b(?:spain|madrid|barcelona)\b"),
        ("Poland", r"\b(?:poland|warsaw|krakow|wroclaw)\b"),
        ("United States", r"\b(?:united states|usa|new york|san francisco|austin|seattle|boston)\b"),
    ]
    for name, pattern in known_countries:
        if re.search(pattern, loc, flags=re.IGNORECASE):
            return name
    if re.search(r"(?i)\b(?:worldwide|anywhere|global|remote)\b", loc):
        return "Worldwide"
    return loc or "Unspecified"


def detect_employment_type(raw: RawJob, description_text: str) -> tuple[str, bool]:
    """Detect whether a role is Freelance/Contract or Full-Time without false positives."""
    hint = (raw.employment_type_hint or "").strip().lower()
    if any(tok in hint for tok in ("freelance", "contract", "contractor", "part_time", "part-time", "temp")):
        return "Freelance / Contract", True

    combined = f"{raw.title}\n{raw.work_mode_hint}\n{' '.join(raw.tags)}\n{description_text}"
    cleaned = PERMANENT_CONTRACT_RE.sub("", combined)
    if FREELANCE_CONTRACT_RE.search(cleaned):
        return "Freelance / Contract", True
    return "Full-Time", False


def classify_location_and_visa(raw: RawJob, description_text: str) -> LocationAnalysis:
    """Classify job into Freelance / Visa Sponsored Onsite / Remote / India / Other."""
    combined = f"{raw.title}\n{raw.location}\n{raw.work_mode_hint}\n{description_text}"

    employment_type, is_freelance = detect_employment_type(raw, description_text)
    negative_visa = bool(NEGATIVE_VISA_RE.search(combined))
    positive_visa = (raw.visa_hint is True or bool(POSITIVE_VISA_RE.search(combined))) and not negative_visa

    is_india = bool(
        INDIA_CITIES_RE.search(raw.location)
        or INDIA_CODE_RE.search(raw.location)
        or raw.country_hint.strip().upper() == "IN"
    )

    is_remote = False
    if not NEGATIVE_REMOTE_RE.search(raw.work_mode_hint):
        is_remote = bool(
            raw.remote_hint is True
            or REMOTE_RE.search(raw.location)
            or REMOTE_RE.search(raw.work_mode_hint)
            or REMOTE_RE.search(raw.title)
        )
    if not is_remote and re.search(r"(?i)\b(?:100%\s+remote|fully\s+remote)\b", description_text):
        is_remote = True

    is_hybrid = bool(HYBRID_RE.search(raw.location) or HYBRID_RE.search(raw.work_mode_hint))
    country = infer_country(raw.location, raw.country_hint)

    if is_remote:
        loc_text = raw.location or ""
        worldwide_open = bool(
            OPEN_REMOTE_RE.search(loc_text)
            or re.fullmatch(r"(?i)\s*(?:flexible\s*/\s*)?remote\s*", loc_text or "remote")
        )
        foreign_locked = bool(
            FOREIGN_ONLY_REMOTE_RE.search(f"{raw.title}\n{loc_text}")
            or re.search(
                r"(?i)\b(?:us|usa|uk|canada|eu|europe|latam)\s+only\b",
                description_text,
            )
        )
        # Exclude foreign region-locked remote roles unless India, Worldwide/APAC, or Visa Sponsorship is present.
        if foreign_locked and not is_india and not worldwide_open and not positive_visa:
            return LocationAnalysis(
                JobCategory.OTHER, country, "Remote (Region Restricted)", employment_type, is_freelance, False, False
            )
        if is_india:
            country = "India"
        category = JobCategory.FREELANCE if is_freelance else JobCategory.REMOTE
        return LocationAnalysis(category, country, "Remote", employment_type, is_freelance, positive_visa, True)

    if is_india:
        work_mode = "Hybrid" if is_hybrid else "Onsite"
        category = JobCategory.FREELANCE if is_freelance else JobCategory.INDIA
        return LocationAnalysis(category, "India", work_mode, employment_type, is_freelance, positive_visa, True)

    if positive_visa:
        work_mode = "Hybrid" if is_hybrid else "Onsite"
        return LocationAnalysis(
            JobCategory.VISA_ONSITE, country, work_mode, employment_type, is_freelance, True, True
        )

    return LocationAnalysis(JobCategory.OTHER, country, "Onsite", employment_type, is_freelance, False, False)


def requires_unsupported_language(
    title: str,
    description_text: str,
    spoken_languages: list[str] | tuple[str, ...] = ("english", "hindi"),
) -> bool:
    """Return True if the job requires fluency in a language the candidate doesn't speak."""
    spoken = {lang.strip().lower() for lang in spoken_languages if lang.strip()}
    unsupported = [lang for lang in ALL_FOREIGN_LANGUAGES if lang not in spoken]
    if not unsupported:
        return False

    combined = f"{title}\n{description_text}"
    non_english_hits = NON_ENGLISH_JD_RE.findall(combined)
    if len(non_english_hits) >= 2:
        return True
    if any("deutschkenntnisse" in h.lower() or "fließend" in h.lower() or "fliessend" in h.lower() or "vloeiend" in h.lower() for h in non_english_hits):
        return True

    lang_alt = "|".join(re.escape(lang) for lang in unsupported)
    before_re = re.compile(rf"(?i)\b{STRICT_FLUENCY_BEFORE_RE}\b[^.\n]{{0,35}}\b(?:{lang_alt})\b")
    after_re = re.compile(rf"(?i)\b(?:{lang_alt})\b[^.\n]{{0,35}}\b{STRICT_FLUENCY_AFTER_RE}\b")

    for line in combined.splitlines():
        if OPTIONAL_LANGUAGE_RE.search(line):
            continue
        if before_re.search(line) or after_re.search(line):
            return True
    return False


def parse_posted_datetime(posted_at: str) -> datetime | None:
    """Parse common ISO-8601, UTC-suffixed, and RSS RFC-2822 posting timestamps into UTC."""
    raw = (posted_at or "").strip()
    if not raw:
        return None
    normalized = raw[:-4].strip() + "+00:00" if raw.endswith(" UTC") else raw
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(raw)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (TypeError, ValueError, IndexError):
        return None


def is_fresh_job(
    posted_at: str,
    max_age_days: int = 14,
    *,
    now: datetime | None = None,
) -> bool:
    """Return True if posted_at is within max_age_days (or undated/disabled)."""
    if max_age_days <= 0:
        return True
    dt = parse_posted_datetime(posted_at)
    if dt is None:
        return True
    ref_now = now or datetime.now(tz=timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)
    return (ref_now - dt) <= timedelta(days=max_age_days)


def evaluate_raw_job(
    raw: RawJob,
    min_exp: int = 3,
    max_exp: int = 5,
    include_unspecified_exp: bool = True,
    spoken_languages: list[str] | tuple[str, ...] = ("english", "hindi"),
    max_age_days: int = 14,
    now: datetime | None = None,
) -> tuple[bool, ExperienceAnalysis, LocationAnalysis, list[str], str]:
    """Run role, freshness, experience, language, and location/visa checks on a RawJob."""
    description_text = html_to_text(raw.description)
    if not is_qa_automation_role(raw.title, description_text, raw.tags):
        return (
            False,
            ExperienceAnalysis(False, None, None, "", "Not QA Automation", 0),
            LocationAnalysis(JobCategory.OTHER, "", "", "Full-Time", False, False, False),
            [],
            description_text,
        )

    if not is_fresh_job(raw.posted_at, max_age_days=max_age_days, now=now):
        return (
            False,
            ExperienceAnalysis(False, None, None, "", f"Rejected (Older than {max_age_days} days)", 0),
            LocationAnalysis(JobCategory.OTHER, "", "", "Full-Time", False, False, False),
            [],
            description_text,
        )

    if requires_unsupported_language(raw.title, description_text, spoken_languages):
        return (
            False,
            ExperienceAnalysis(False, None, None, "", "Rejected (Foreign Language Required)", 0),
            LocationAnalysis(JobCategory.OTHER, "", "", "Full-Time", False, False, False),
            [],
            description_text,
        )

    exp = analyze_experience(
        raw.title,
        description_text,
        min_target=min_exp,
        max_target=max_exp,
        include_unspecified=include_unspecified_exp,
    )
    if not exp.matched:
        return (
            False,
            exp,
            LocationAnalysis(JobCategory.OTHER, "", "", "Full-Time", False, False, False),
            [],
            description_text,
        )

    loc = classify_location_and_visa(raw, description_text)
    if not loc.is_eligible:
        return False, exp, loc, [], description_text

    skills = extract_skills(raw.title, description_text, raw.tags)
    return True, exp, loc, skills, description_text
