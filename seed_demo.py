"""Load clearly-labelled DEMO data (sample listings + two demo accounts).

    python seed_demo.py            # add demo data (skips if it already exists)
    python seed_demo.py --reset    # delete the demo listings and recreate them

Demo listings carry is_demo=True: the site shows a "DEMO - not a real vacancy" badge on them.
Do NOT leave demo accounts on a public production site.
"""
import os
import secrets
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "settings")

import django  # noqa: E402

django.setup()

from datetime import timedelta  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

from careers import matching  # noqa: E402
from careers.models import Company, Opportunity, StudentProfile, encode_qualifications  # noqa: E402

User = get_user_model()
COMPANY_EMAIL = "demo-company@careerbridge.invalid"
STUDENT_EMAIL = "demo-student@careerbridge.invalid"

# kind, title, category, skills, qualifications, min_exp, mode, location, pay_min, pay_max, period, months, days, description
DEMO = [
    ("internship", "Python Developer Intern", "software", "Python, SQL, Django, HTML", ["BCA", "MCA", "BTECH"], 0, "onsite", "Bengaluru", 15000, 20000, "MONTH", 6, 45,
     "Work with the backend team on small features in a Django application, write tests and fix bugs under mentorship. Sample listing for demonstration."),
    ("internship", "Frontend Developer Intern", "web", "HTML, CSS, JavaScript, React", ["ANY"], 0, "remote", "", 10000, 15000, "MONTH", 3, 30,
     "Build responsive pages with HTML, CSS and JavaScript and learn React in production. Sample listing for demonstration."),
    ("internship", "Java Developer Trainee", "software", "Java, SQL, Spring Boot, Git", ["BCA", "MCA", "BTECH", "MTECH"], 0, "onsite", "Bengaluru", 12000, 18000, "MONTH", 6, 60,
     "Learn enterprise Java: build REST endpoints, write SQL queries and use Git in a team. Sample listing for demonstration."),
    ("internship", "SQL Developer Intern", "data", "SQL, MySQL, Excel", ["BCA", "MCA", "BSC", "BCOM"], 0, "hybrid", "Mysuru", 8000, 12000, "MONTH", 3, 20,
     "Write reports and queries, clean data and help build dashboards for internal teams. Sample listing for demonstration."),
    ("internship", "Data Analyst Intern", "data", "Python, Pandas, SQL, Excel, Power BI", ["BCA", "MCA", "BSC", "MSC", "BTECH"], 0, "remote", "", 10000, 20000, "MONTH", 4, 40,
     "Analyse sales data, build charts and present findings to the team. Sample listing for demonstration."),
    ("internship", "Software Testing Intern", "testing", "Manual Testing, SQL, Selenium", ["ANY"], 0, "onsite", "Bengaluru", 8000, 10000, "MONTH", 3, 25,
     "Write test cases, report defects and learn test automation with Selenium. Sample listing for demonstration."),
    ("internship", "Cybersecurity Intern", "cyber", "Networking, Linux, Python", ["BCA", "MCA", "BTECH", "MTECH"], 0, "hybrid", "Bengaluru", 10000, 15000, "MONTH", 3, 50,
     "Assist the security team with vulnerability scanning reports and log analysis. Sample listing for demonstration."),
    ("internship", "UI/UX Design Intern", "design", "Figma, HTML, CSS", ["ANY"], 0, "remote", "", 0, 0, "MONTH", 2, 35,
     "Create wireframes and prototypes in Figma and test them with users. Unpaid, certificate provided. Sample listing for demonstration."),
    ("internship", "Digital Marketing Intern", "business", "SEO, Communication, Excel", ["MBA", "BCOM", "OTHER"], 0, "onsite", "Bengaluru", 6000, 9000, "MONTH", 3, 30,
     "Support SEO and social media campaigns and report weekly metrics. Sample listing for demonstration."),
    ("job", "Software Developer (Fresher)", "software", "Python, Django, SQL, Git, REST API", ["BCA", "MCA", "BTECH"], 0, "onsite", "Bengaluru", 360000, 480000, "YEAR", None, 55,
     "Join as a fresher developer: build and maintain web features, write tests and review code. Sample listing for demonstration."),
    ("job", "React Developer (Fresher)", "web", "JavaScript, React, HTML, CSS, Git", ["BCA", "MCA", "BTECH"], 0, "hybrid", "Bengaluru", 400000, 550000, "YEAR", None, 65,
     "Build user interfaces with React and collaborate with designers and backend engineers. Sample listing for demonstration."),
    ("job", "Technical Support Associate", "support", "Communication, Networking, Linux", ["ANY"], 0, "onsite", "Hyderabad", 20000, 28000, "MONTH", None, 45,
     "Help customers troubleshoot software and network issues. Sample listing for demonstration."),
    ("job", "Backend Engineer (2+ years)", "software", "Python, Django, PostgreSQL, Docker, AWS", ["BCA", "MCA", "BTECH"], 2, "hybrid", "Bengaluru", 900000, 1400000, "YEAR", None, 70,
     "Design and own backend services. Needs prior production experience, so freshers are NOT eligible. Sample listing for demonstration."),
    ("job", "DevOps Engineer (Fresher)", "devops", "Linux, Docker, Git, CI/CD, AWS", ["BTECH", "MTECH", "MCA"], 0, "onsite", "Pune", 420000, 600000, "YEAR", None, 60,
     "Learn to run build pipelines, containers and cloud infrastructure. Sample listing for demonstration."),
]


def main():
    reset = "--reset" in sys.argv
    if reset:
        deleted, _ = Opportunity.objects.filter(is_demo=True).delete()
        print("Deleted %d demo record(s)." % deleted)
    elif Opportunity.objects.filter(is_demo=True).exists():
        print("Demo listings already exist. Use --reset to recreate them.")
        return

    created_users = []
    company_user = User.objects.filter(email__iexact=COMPANY_EMAIL).first()
    if company_user is None:
        password = secrets.token_urlsafe(12)
        company_user = User.objects.create_user(COMPANY_EMAIL, COMPANY_EMAIL, password, first_name="Demo Recruiter")
        created_users.append((COMPANY_EMAIL, password))
    company, _ = Company.objects.get_or_create(
        user=company_user,
        defaults={
            "name": "Demo Tech Labs (sample)",
            "website": "https://example.com",
            "description": "A fictional company used only to demonstrate CareerBridge. It does not exist.",
            "location": "Bengaluru",
            "verification_status": "verified",
        },
    )

    student_user = User.objects.filter(email__iexact=STUDENT_EMAIL).first()
    if student_user is None:
        password = secrets.token_urlsafe(12)
        student_user = User.objects.create_user(STUDENT_EMAIL, STUDENT_EMAIL, password, first_name="Demo Student")
        created_users.append((STUDENT_EMAIL, password))
        profile = StudentProfile.objects.create(
            user=student_user, qualification="MCA", college="Demo College", graduation_status="pursuing",
            graduation_year=2027, preferred_location="Bengaluru", preferred_kind="any",
            interests="Backend development and data analysis.",
        )
        profile.skills.set(matching.resolve_skills(matching.parse_skills("Python, Java, HTML, CSS, SQL")[0]))

    today = timezone.localdate()
    for kind, title, category, skills, quals, min_exp, mode, location, pmin, pmax, period, months, days, desc in DEMO:
        opp = Opportunity.objects.create(
            company=company, kind=kind, title=title, category=category, description=desc,
            allowed_qualifications=encode_qualifications(quals), min_experience_years=min_exp,
            work_mode=mode, location=location, pay_min=pmin, pay_max=pmax, pay_period=period,
            duration_months=months, openings=2, deadline=today + timedelta(days=days),
            status="approved", source_type="internal", is_demo=True, approved_at=timezone.now(),
        )
        opp.required_skills.set(matching.resolve_skills(matching.parse_skills(skills)[0]))
    print("Created %d demo listings." % len(DEMO))
    for email, password in created_users:
        print("Demo login -> %s / %s" % (email, password))
    if created_users:
        print("(passwords are shown only now - note them down)")


main()
