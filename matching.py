"""Skill normalisation, eligibility checks and the recommendation engine.

Design (kept deliberately transparent so you can defend it in a viva):

1. ELIGIBILITY is checked first and is separate from the skill score.
   Mandatory conditions: qualification, minimum experience, application still open.
2. SCORE (0-100) = 0.60*Skill + 0.20*Qualification + 0.10*Location + 0.10*Experience
   The weights are design choices, NOT scientifically established values.
3. Ranking order: eligible first, then score, then TF-IDF cosine similarity between the
   student's profile text and the listing text (tie-breaker), then newest first.
Everything is plain Python - no machine-learning dependency to deploy.
"""
import math
import re
from collections import Counter
from dataclasses import dataclass, field

from django.utils import timezone

from .models import Skill

W_SKILL, W_QUAL, W_LOC, W_EXP = 0.60, 0.20, 0.10, 0.10

# --------------------------------------------------------------------------
# Skill normalisation
# --------------------------------------------------------------------------
KNOWN_SKILLS = {
    "python": "Python", "java": "Java", "javascript": "JavaScript", "typescript": "TypeScript",
    "html": "HTML", "css": "CSS", "sql": "SQL", "mysql": "MySQL", "postgresql": "PostgreSQL",
    "mongodb": "MongoDB", "django": "Django", "flask": "Flask", "react": "React",
    "angular": "Angular", "vue": "Vue.js", "node.js": "Node.js", "express": "Express",
    "php": "PHP", "c": "C", "c++": "C++", "c#": "C#", "go": "Go", "kotlin": "Kotlin",
    "git": "Git", "github": "GitHub", "linux": "Linux", "docker": "Docker",
    "kubernetes": "Kubernetes", "aws": "AWS", "azure": "Azure", "rest api": "REST API",
    "bootstrap": "Bootstrap", "tailwind css": "Tailwind CSS", "excel": "Excel",
    "power bi": "Power BI", "tableau": "Tableau", "pandas": "Pandas", "numpy": "NumPy",
    "machine learning": "Machine Learning", "deep learning": "Deep Learning",
    "data analysis": "Data Analysis", "data structures": "Data Structures",
    "algorithms": "Algorithms", "oop": "OOP", "selenium": "Selenium", "testing": "Testing",
    "manual testing": "Manual Testing", "figma": "Figma", "networking": "Networking",
    "cybersecurity": "Cybersecurity", "communication": "Communication",
    "problem solving": "Problem Solving", "teamwork": "Teamwork", "spring boot": "Spring Boot",
    "android": "Android", "flutter": "Flutter", "ci/cd": "CI/CD", "agile": "Agile",
    "seo": "SEO", "ui/ux": "UI/UX", "jira": "Jira",
}
ALIASES = {
    "js": "javascript", "java script": "javascript", "ecmascript": "javascript",
    "ts": "typescript", "py": "python", "python3": "python", "html5": "html", "css3": "css",
    "reactjs": "react", "react.js": "react", "vuejs": "vue", "vue.js": "vue",
    "node": "node.js", "nodejs": "node.js", "expressjs": "express", "express.js": "express",
    "postgres": "postgresql", "mongo": "mongodb", "ml": "machine learning",
    "dl": "deep learning", "dsa": "data structures",
    "restful api": "rest api", "restful apis": "rest api", "rest apis": "rest api", "rest": "rest api",
    "ms excel": "excel", "microsoft excel": "excel", "powerbi": "power bi", "tailwind": "tailwind css",
    "oops": "oop", "object oriented programming": "oop", "cpp": "c++", "csharp": "c#",
    "golang": "go", "k8s": "kubernetes", "cicd": "ci/cd", "ux": "ui/ux", "ui": "ui/ux",
    "cyber security": "cybersecurity", "problem-solving": "problem solving",
    "spring": "spring boot", "springboot": "spring boot",
}
_SKILL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 .+#&/()\-]{0,49}$")
_SPLIT_RE = re.compile(r"[,;\n|]+")
MAX_SKILLS = 40


def canonical_skill(raw):
    """Return (slug, display_name) for a raw skill string. Raises ValueError if invalid."""
    name = " ".join(str(raw).split())
    if not name or not _SKILL_RE.match(name):
        raise ValueError("Invalid skill: %r" % name[:50])
    key = name.lower()
    key = ALIASES.get(key, key)
    display = KNOWN_SKILLS.get(key)
    if display is None:
        if name == name.lower():
            display = " ".join(word[:1].upper() + word[1:] for word in name.split(" "))
        else:
            display = name
        key = name.lower()
    return key[:60], display[:60]


def parse_skills(text):
    """Parse 'Python, SQL; js' -> ([(slug, name), ...], [error messages]). De-duplicated."""
    pairs, errors, seen = [], [], set()
    for chunk in _SPLIT_RE.split(text or ""):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            slug, display = canonical_skill(chunk)
        except ValueError:
            errors.append(
                "'%s' is not a valid skill name (use letters, numbers and . + # & / ( ) - only, max 50 characters)."
                % chunk[:30]
            )
            continue
        if slug not in seen:
            seen.add(slug)
            pairs.append((slug, display))
    return pairs, errors


def resolve_skills(pairs):
    """Get-or-create Skill rows for [(slug, name)] pairs and return them."""
    skills = []
    for slug, display in pairs:
        skill, _ = Skill.objects.get_or_create(slug=slug, defaults={"name": display})
        skills.append(skill)
    return skills


def student_skill_slugs(profile):
    if profile is None:
        return set()
    return {skill.slug for skill in profile.skills.all()}


# --------------------------------------------------------------------------
# Eligibility + score
# --------------------------------------------------------------------------
@dataclass
class MatchResult:
    skill_score: float = 0.0
    qual_score: float = 0.0
    loc_score: float = 0.0
    exp_score: float = 0.0
    total: float = 0.0
    matched: list = field(default_factory=list)  # Skill names the student has
    missing: list = field(default_factory=list)  # Skill names the student lacks
    matched_slugs: set = field(default_factory=set)
    eligible: bool = True
    blockers: list = field(default_factory=list)  # mandatory conditions that fail
    notes: list = field(default_factory=list)  # non-blocking remarks
    text_sim: float = 0.0

    @property
    def percent(self):
        return int(round(self.skill_score))

    @property
    def total_percent(self):
        return int(round(self.total))

    @property
    def band(self):
        value = self.skill_score
        if value >= 75:
            return "success"
        if value >= 50:
            return "warning"
        return "secondary"


def _location_matches(preferred, location):
    preferred = (preferred or "").strip().lower()
    location = (location or "").strip().lower()
    if not preferred or not location:
        return False
    return preferred in location or location in preferred


def evaluate(profile, opportunity, student_slugs=None):
    """Compare one student profile with one opportunity. `profile` must not be None."""
    if student_slugs is None:
        student_slugs = student_skill_slugs(profile)

    result = MatchResult()
    required = list(opportunity.required_skills.all())

    # ---- skill score ----------------------------------------------------
    for skill in required:
        if skill.slug in student_slugs:
            result.matched.append(skill.name)
            result.matched_slugs.add(skill.slug)
        else:
            result.missing.append(skill.name)
    if required:
        result.skill_score = 100.0 * len(result.matched) / len(required)
    else:
        result.skill_score = 50.0
        result.notes.append("No required skills were listed, so the skill score is neutral.")

    # ---- qualification (mandatory) -------------------------------------
    allowed = opportunity.allowed_list
    if not allowed or "ANY" in allowed:
        result.qual_score = 100.0
    elif not profile.qualification:
        result.qual_score = 50.0
        result.notes.append("Add your qualification to your profile so eligibility can be checked.")
    elif profile.qualification in allowed:
        result.qual_score = 100.0
    else:
        result.qual_score = 0.0
        result.blockers.append(
            "Requires one of: %s (your qualification: %s)."
            % (", ".join(opportunity.allowed_labels), profile.get_qualification_display())
        )

    # ---- experience (mandatory) ----------------------------------------
    needed = float(opportunity.min_experience_years or 0)
    have = float(profile.experience_years or 0)
    if have >= needed:
        result.exp_score = 100.0
    else:
        result.exp_score = 0.0
        result.blockers.append(
            "Requires %g+ year(s) of experience (you have %g)." % (needed, have)
        )

    # ---- location (preference, not mandatory) --------------------------
    if opportunity.work_mode == "remote":
        result.loc_score = 100.0
    elif not (profile.preferred_location or "").strip():
        result.loc_score = 50.0
    elif _location_matches(profile.preferred_location, opportunity.location):
        result.loc_score = 100.0
    else:
        result.loc_score = 0.0
        result.notes.append(
            "Location differs from your preference (%s)." % profile.preferred_location.strip()
        )

    # ---- other remarks / blockers ---------------------------------------
    if profile.preferred_kind not in ("any", opportunity.kind):
        result.notes.append("This is not the opportunity type you prefer.")
    if opportunity.status != "approved":
        result.blockers.append("This listing is not open for applications.")
    elif opportunity.deadline < timezone.localdate():
        result.blockers.append("The application deadline has passed.")

    result.eligible = not result.blockers
    result.total = round(
        W_SKILL * result.skill_score
        + W_QUAL * result.qual_score
        + W_LOC * result.loc_score
        + W_EXP * result.exp_score,
        1,
    )
    return result


# --------------------------------------------------------------------------
# TF-IDF cosine similarity (pure Python, used as a ranking tie-breaker)
# --------------------------------------------------------------------------
_STOPWORDS = set(
    "a an and are as at be by for from has have in is it of on or that the to with will you your we our "
    "this their they can must should shall using use work working team role company candidate candidates "
    "looking join strong good knowledge basic experience required skills ability".split()
)
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9+#.]*")


def tokenize(text):
    tokens = []
    for token in _TOKEN_RE.findall((text or "").lower()):
        token = token.rstrip(".")
        if not token or token in _STOPWORDS:
            continue
        if len(token) == 1 and token not in ("c", "r"):
            continue
        tokens.append(token)
    return tokens


def tfidf_scores(query_text, documents):
    """Return {doc_key: cosine similarity between query and document} using TF-IDF."""
    if not documents:
        return {}
    doc_tokens = {key: tokenize(text) for key, text in documents.items()}
    n_docs = len(documents)
    doc_freq = Counter()
    for tokens in doc_tokens.values():
        doc_freq.update(set(tokens))

    def vectorise(tokens):
        counts = Counter(tokens)
        return {
            term: (1.0 + math.log(count)) * (math.log((1.0 + n_docs) / (1.0 + doc_freq.get(term, 0))) + 1.0)
            for term, count in counts.items()
        }

    query_vec = vectorise(tokenize(query_text))
    query_norm = math.sqrt(sum(v * v for v in query_vec.values()))
    scores = {}
    for key, tokens in doc_tokens.items():
        doc_vec = vectorise(tokens)
        doc_norm = math.sqrt(sum(v * v for v in doc_vec.values()))
        if not query_norm or not doc_norm:
            scores[key] = 0.0
            continue
        dot = sum(weight * doc_vec[term] for term, weight in query_vec.items() if term in doc_vec)
        scores[key] = dot / (query_norm * doc_norm)
    return scores


def _profile_text(profile):
    skill_names = [skill.name for skill in profile.skills.all()]
    # Skills are repeated so they carry more weight than free text.
    return " ".join(skill_names * 3 + [profile.specialization or "", profile.interests or ""])


def _opportunity_text(opportunity):
    names = opportunity.skill_names
    return " ".join(
        [opportunity.title, opportunity.title, opportunity.get_category_display(), opportunity.description]
        + names * 3
    )


def rank_opportunities(profile, opportunities, student_slugs=None):
    """Return [(opportunity, MatchResult)] sorted best-first (eligible before ineligible)."""
    opportunities = list(opportunities)
    if student_slugs is None:
        student_slugs = student_skill_slugs(profile)
    similarity = tfidf_scores(
        _profile_text(profile), {opp.pk: _opportunity_text(opp) for opp in opportunities}
    )
    rows = []
    for opp in opportunities:
        match = evaluate(profile, opp, student_slugs)
        match.text_sim = round(similarity.get(opp.pk, 0.0), 4)
        rows.append((opp, match))
    rows.sort(
        key=lambda row: (
            not row[1].eligible,
            -row[1].total,
            -row[1].text_sim,
            -row[0].created_at.timestamp(),
        )
    )
    return rows


def skill_gap(ranked, top_n=30):
    """Which skills keep appearing in the best-fitting eligible opportunities but are missing?"""
    considered = [(opp, m) for opp, m in ranked if m.eligible][:top_n]
    counter = Counter()
    examples = {}
    for opp, match in considered:
        for name in match.missing:
            counter[name] += 1
            examples.setdefault(name, [])
            if len(examples[name]) < 3:
                examples[name].append(opp)
    total = len(considered)
    rows = [
        {
            "skill": name,
            "count": count,
            "share": int(round(100.0 * count / total)) if total else 0,
            "examples": examples[name],
        }
        for name, count in counter.most_common(15)
    ]
    return {
        "considered": total,
        "rows": rows,
        "perfect": sum(1 for _, m in considered if not m.missing),
    }
