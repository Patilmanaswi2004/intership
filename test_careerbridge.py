"""Automated tests. Run with:  python manage.py test"""
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from careers import matching
from careers.models import (
    Application, Company, Notification, Opportunity, Resume, StudentProfile, encode_qualifications,
)

User = get_user_model()
PASSWORD = "Str0ng-Passw0rd!x"
TMP_MEDIA = tempfile.mkdtemp()


def make_student(email="stud@example.com", qualification="MCA", skills="Python, SQL, HTML", exp=0, location="Bengaluru"):
    user = User.objects.create_user(email, email, PASSWORD, first_name="Stu Dent")
    profile = StudentProfile.objects.create(
        user=user, qualification=qualification, experience_years=exp, preferred_location=location
    )
    profile.skills.set(matching.resolve_skills(matching.parse_skills(skills)[0]))
    return user, profile


def make_company(email="hr@acme.com", status="verified", name="Acme Tech"):
    user = User.objects.create_user(email, email, PASSWORD, first_name="HR")
    return Company.objects.create(
        user=user, name=name, website="https://acme.com", description="We build software for banks." * 3,
        verification_status=status,
    )


def make_opp(company, title="Python Intern", skills="Python, Django, SQL, HTML", quals=("ANY",), exp=0,
             status="approved", mode="onsite", location="Bengaluru", days=30, kind="internship", **extra):
    opp = Opportunity.objects.create(
        company=company, title=title, kind=kind, description="Work on real projects with mentors " * 3,
        allowed_qualifications=encode_qualifications(list(quals)), min_experience_years=exp,
        work_mode=mode, location=location, deadline=timezone.localdate() + timedelta(days=days),
        status=status, duration_months=3 if kind == "internship" else None, **extra
    )
    opp.required_skills.set(matching.resolve_skills(matching.parse_skills(skills)[0]))
    return opp


PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"


@override_settings(MEDIA_ROOT=TMP_MEDIA)
class BaseTestCase(TestCase):
    def setUp(self):
        cache.clear()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP_MEDIA, ignore_errors=True)

    def login(self, user):
        self.client.logout()
        self.assertTrue(self.client.login(username=user.username, password=PASSWORD))

    def upload_resume(self, user):
        self.login(user)
        return self.client.post(
            reverse("student_resume"),
            {"file": SimpleUploadedFile("cv.pdf", PDF_BYTES, content_type="application/pdf")},
        )


class MatchingTests(BaseTestCase):
    def test_skill_normalisation_and_dedup(self):
        pairs, errors = matching.parse_skills("js, JavaScript, python ,  REST api; c++\nNode")
        self.assertEqual(errors, [])
        slugs = [slug for slug, _ in pairs]
        self.assertEqual(slugs, ["javascript", "python", "rest api", "c++", "node.js"])

    def test_invalid_skill_reported(self):
        pairs, errors = matching.parse_skills("python, <script>")
        self.assertEqual(len(pairs), 1)
        self.assertEqual(len(errors), 1)

    def test_match_percentage_three_of_four(self):
        company = make_company()
        opp = make_opp(company, skills="Python, Django, SQL, HTML")
        _, profile = make_student(skills="Python, Java, HTML, SQL")
        result = matching.evaluate(profile, opp)
        self.assertEqual(result.percent, 75)
        self.assertEqual(result.missing, ["Django"])
        self.assertTrue(result.eligible)
        self.assertEqual(result.total, round(0.6 * 75 + 0.2 * 100 + 0.1 * 100 + 0.1 * 100, 1))

    def test_qualification_blocks_even_with_perfect_skills(self):
        company = make_company()
        opp = make_opp(company, skills="Python", quals=("MBA",))
        _, profile = make_student(skills="Python", qualification="MCA")
        result = matching.evaluate(profile, opp)
        self.assertEqual(result.percent, 100)
        self.assertFalse(result.eligible)
        self.assertTrue(result.blockers)

    def test_experience_blocks_freshers(self):
        company = make_company()
        opp = make_opp(company, kind="job", exp=2)
        _, profile = make_student(exp=0)
        self.assertFalse(matching.evaluate(profile, opp).eligible)
        profile.experience_years = Decimal("2.5")
        profile.save()
        self.assertTrue(matching.evaluate(profile, opp).eligible)

    def test_remote_location_scores_full_and_onsite_mismatch_noted(self):
        company = make_company()
        remote = make_opp(company, title="Remote one", mode="remote", location="")
        onsite = make_opp(company, title="Delhi one", mode="onsite", location="Delhi")
        _, profile = make_student(location="Bengaluru")
        self.assertEqual(matching.evaluate(profile, remote).loc_score, 100)
        result = matching.evaluate(profile, onsite)
        self.assertEqual(result.loc_score, 0)
        self.assertTrue(result.eligible)  # location is a preference, not mandatory

    def test_ranking_puts_eligible_first(self):
        company = make_company()
        low = make_opp(company, title="Meh", skills="Cobol")
        high = make_opp(company, title="Great", skills="Python, SQL")
        blocked = make_opp(company, title="Blocked", skills="Python, SQL", quals=("MBA",))
        _, profile = make_student(skills="Python, SQL")
        ranked = matching.rank_opportunities(profile, [low, blocked, high])
        self.assertEqual([opp.title for opp, _ in ranked], ["Great", "Meh", "Blocked"])

    def test_tfidf_prefers_relevant_document(self):
        scores = matching.tfidf_scores(
            "python django sql", {1: "python django backend developer sql", 2: "graphic design poster illustrator"}
        )
        self.assertGreater(scores[1], scores[2])

    def test_skill_gap_counts_missing_skills(self):
        company = make_company()
        make_opp(company, title="A", skills="Python, Django")
        make_opp(company, title="B", skills="Python, Django, Docker")
        _, profile = make_student(skills="Python")
        ranked = matching.rank_opportunities(profile, list(Opportunity.objects.all()))
        gap = matching.skill_gap(ranked)
        self.assertEqual(gap["rows"][0]["skill"], "Django")
        self.assertEqual(gap["rows"][0]["count"], 2)


class PublicPageTests(BaseTestCase):
    def test_public_pages_render(self):
        for name in ("home", "about", "privacy", "contact", "explore", "internships", "jobs", "login",
                     "register_student", "register_company"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200, name)

    def test_pending_listing_hidden_from_public(self):
        company = make_company()
        opp = make_opp(company, title="Secret pending", status="pending")
        self.assertEqual(self.client.get(reverse("opportunity_detail", args=[opp.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("explore")), "Secret pending")

    def test_explore_filters(self):
        company = make_company()
        make_opp(company, title="Fresher Python role", kind="job", exp=0, skills="Python")
        make_opp(company, title="Senior Java role", kind="job", exp=3, skills="Java")
        response = self.client.get(reverse("explore"), {"fresher_only": "on"})
        self.assertContains(response, "Fresher Python role")
        self.assertNotContains(response, "Senior Java role")
        response = self.client.get(reverse("explore"), {"q": "java"})
        self.assertContains(response, "Senior Java role")
        self.assertNotContains(response, "Fresher Python role")
        response = self.client.get(reverse("explore"), {"skill": "py"})
        self.assertContains(response, "Fresher Python role")

    def test_expired_listing_not_listed(self):
        company = make_company()
        make_opp(company, title="Old one", days=-2)
        self.assertNotContains(self.client.get(reverse("explore")), "Old one")

    def test_contact_honeypot_and_save(self):
        data = {"name": "A", "email": "a@example.com", "subject": "Hi", "message": "Hello there"}
        self.client.post(reverse("contact"), data)
        from careers.models import ContactMessage
        self.assertEqual(ContactMessage.objects.count(), 1)
        self.client.post(reverse("contact"), dict(data, website_url="http://spam"))
        self.assertEqual(ContactMessage.objects.count(), 1)


class AccountTests(BaseTestCase):
    def test_student_registration_creates_profile_and_logs_in(self):
        response = self.client.post(reverse("register_student"), {
            "full_name": "Asha Rao", "email": "Asha@Example.com", "qualification": "MCA",
            "preferred_location": "Bengaluru", "password1": PASSWORD, "password2": PASSWORD, "accept_terms": "on",
        })
        self.assertRedirects(response, reverse("student_profile"))
        user = User.objects.get(email="asha@example.com")
        self.assertTrue(StudentProfile.objects.filter(user=user).exists())

    def test_duplicate_email_rejected_case_insensitive(self):
        make_student("dup@example.com")
        response = self.client.post(reverse("register_student"), {
            "full_name": "X", "email": "DUP@example.com", "qualification": "BCA",
            "password1": PASSWORD, "password2": PASSWORD, "accept_terms": "on",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.filter(email__iexact="dup@example.com").count(), 1)

    def test_weak_password_rejected(self):
        response = self.client.post(reverse("register_student"), {
            "full_name": "Weak", "email": "weak@example.com", "qualification": "BCA",
            "password1": "12345678", "password2": "12345678", "accept_terms": "on",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(email="weak@example.com").exists())

    def test_company_registration_starts_pending(self):
        self.client.post(reverse("register_company"), {
            "company_name": "NewCo", "website": "https://newco.example", "location": "Pune", "phone": "",
            "description": "We build logistics software for small shops across India.",
            "full_name": "Ravi", "email": "ravi@newco.example", "password1": PASSWORD, "password2": PASSWORD,
            "accept_terms": "on",
        })
        self.assertEqual(Company.objects.get(name="NewCo").verification_status, "pending")

    def test_login_by_email_and_throttle(self):
        make_student("lock@example.com")
        for _ in range(5):
            self.client.post(reverse("login"), {"username": "lock@example.com", "password": "wrong"})
        response = self.client.post(reverse("login"), {"username": "lock@example.com", "password": PASSWORD})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Too many failed attempts")

    def test_login_works_and_no_open_redirect(self):
        make_student("ok@example.com")
        response = self.client.post(
            reverse("login") + "?next=https://evil.example/", {"username": "ok@example.com", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(response["Location"].startswith("http"))

    def test_logout_requires_post(self):
        user, _ = make_student()
        self.login(user)
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertEqual(self.client.post(reverse("logout")).status_code, 302)

    def test_role_pages_forbidden_for_wrong_role(self):
        company = make_company()
        self.login(company.user)
        self.assertEqual(self.client.get(reverse("student_dashboard")).status_code, 403)
        user, _ = make_student()
        self.login(user)
        self.assertEqual(self.client.get(reverse("company_dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("manage_dashboard")).status_code, 403)

    def test_anonymous_redirected_to_login(self):
        response = self.client.get(reverse("student_dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])


class StudentFlowTests(BaseTestCase):
    def test_profile_update_sets_skills(self):
        user, profile = make_student(skills="Python")
        self.login(user)
        response = self.client.post(reverse("student_profile"), {
            "full_name": "Stu Dent", "qualification": "BCA", "specialization": "CS", "college": "XYZ",
            "graduation_status": "pursuing", "graduation_year": "2027", "skills_text": "Java, JS, SQL",
            "preferred_location": "Mysuru", "preferred_kind": "any", "experience_years": "0",
            "phone": "", "interests": "web",
        })
        self.assertRedirects(response, reverse("student_profile"))
        profile.refresh_from_db()
        self.assertEqual(sorted(s.slug for s in profile.skills.all()), ["java", "javascript", "sql"])
        self.assertEqual(profile.qualification, "BCA")

    def test_resume_validation(self):
        user, _ = make_student()
        self.login(user)
        url = reverse("student_resume")
        bad_ext = SimpleUploadedFile("evil.exe", b"MZ....", content_type="application/octet-stream")
        self.client.post(url, {"file": bad_ext})
        fake_pdf = SimpleUploadedFile("fake.pdf", b"not a pdf at all", content_type="application/pdf")
        self.client.post(url, {"file": fake_pdf})
        big = SimpleUploadedFile("big.pdf", b"%PDF-" + b"0" * (2 * 1024 * 1024 + 10), content_type="application/pdf")
        self.client.post(url, {"file": big})
        self.assertEqual(Resume.objects.count(), 0)
        self.upload_resume(user)
        self.assertEqual(Resume.objects.filter(user=user, is_active=True).count(), 1)

    def test_apply_requires_resume_then_succeeds_once(self):
        company = make_company()
        opp = make_opp(company)
        user, _ = make_student()
        self.login(user)
        url = reverse("apply", args=[opp.pk])
        self.client.post(url, {"cover_note": "hi"})
        self.assertEqual(Application.objects.count(), 0)  # no resume yet
        self.upload_resume(user)
        response = self.client.post(url, {"cover_note": "hi"})
        self.assertRedirects(response, reverse("applications"))
        self.assertEqual(Application.objects.count(), 1)
        self.client.post(url, {"cover_note": "again"})
        self.assertEqual(Application.objects.count(), 1)  # duplicate prevented
        self.assertTrue(Notification.objects.filter(user=company.user).exists())

    def test_ineligible_student_cannot_apply(self):
        company = make_company()
        opp = make_opp(company, quals=("MBA",))
        user, _ = make_student(qualification="MCA")
        self.upload_resume(user)
        self.client.post(reverse("apply", args=[opp.pk]), {"cover_note": ""})
        self.assertEqual(Application.objects.count(), 0)

    def test_save_toggle_and_pages_render(self):
        company = make_company()
        opp = make_opp(company)
        user, _ = make_student()
        self.login(user)
        self.client.post(reverse("toggle_save", args=[opp.pk]))
        self.assertContains(self.client.get(reverse("saved")), opp.title)
        for name in ("student_dashboard", "recommended", "skill_gap", "applications", "notifications",
                     "student_profile", "student_resume"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.assertEqual(self.client.get(reverse("opportunity_detail", args=[opp.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("explore"), {"sort": "match"}).status_code, 200)

    def test_external_listing_tracking(self):
        opp = Opportunity.objects.create(
            company=None, title="Official intern", kind="internship", description="x" * 60,
            source_type="external", external_url="https://careers.example.com/job/1",
            external_company_name="BigCorp", deadline=timezone.localdate() + timedelta(days=10),
            status="approved", duration_months=2,
        )
        user, _ = make_student()
        self.login(user)
        response = self.client.get(reverse("opportunity_detail", args=[opp.pk]))
        self.assertContains(response, "https://careers.example.com/job/1")
        self.client.post(reverse("track_external", args=[opp.pk]))
        app = Application.objects.get(student=user)
        self.assertTrue(app.is_tracking_only)
        self.client.post(reverse("update_tracking_status", args=[app.pk]), {"status": "shortlisted"})
        app.refresh_from_db()
        self.assertEqual(app.status, "shortlisted")

    def test_withdraw(self):
        company = make_company()
        opp = make_opp(company)
        user, _ = make_student()
        self.upload_resume(user)
        self.client.post(reverse("apply", args=[opp.pk]), {"cover_note": ""})
        app = Application.objects.get()
        self.client.post(reverse("withdraw_application", args=[app.pk]))
        app.refresh_from_db()
        self.assertEqual(app.status, "withdrawn")


class CompanyFlowTests(BaseTestCase):
    def post_form_data(self, **extra):
        data = {
            "kind": "internship", "title": "Backend Intern", "category": "software",
            "description": "Build APIs with Django and write unit tests alongside senior engineers daily.",
            "responsibilities": "", "skills_text": "Python, Django", "qualifications": ["BCA", "MCA"],
            "min_experience_years": "0", "work_mode": "onsite", "location": "Bengaluru", "pay_min": "10000",
            "pay_max": "", "pay_period": "MONTH", "duration_months": "3", "openings": "2",
            "deadline": (timezone.localdate() + timedelta(days=20)).isoformat(),
        }
        data.update(extra)
        return data

    def test_post_listing_goes_to_pending(self):
        company = make_company()
        self.login(company.user)
        response = self.client.post(reverse("post_opportunity"), self.post_form_data())
        self.assertRedirects(response, reverse("company_dashboard"))
        opp = Opportunity.objects.get(title="Backend Intern")
        self.assertEqual(opp.status, "pending")
        self.assertEqual(opp.pay_max, 10000)
        self.assertEqual(opp.allowed_list, ["BCA", "MCA"])
        self.assertEqual(sorted(opp.skill_names), ["Django", "Python"])

    def test_scam_text_rejected(self):
        company = make_company()
        self.login(company.user)
        self.client.post(
            reverse("post_opportunity"),
            self.post_form_data(description="Pay a registration fee of 500 rupees to confirm your seat today."),
        )
        self.assertFalse(Opportunity.objects.filter(title="Backend Intern").exists())

    def test_edit_sends_back_to_review(self):
        company = make_company()
        opp = make_opp(company)
        self.login(company.user)
        self.client.post(reverse("edit_opportunity", args=[opp.pk]), self.post_form_data(title="Renamed Intern"))
        opp.refresh_from_db()
        self.assertEqual(opp.title, "Renamed Intern")
        self.assertEqual(opp.status, "pending")

    def test_company_cannot_touch_other_company_data(self):
        mine = make_company("a@one.com", name="One")
        other = make_company("b@two.com", name="Two")
        theirs = make_opp(other, title="Theirs")
        self.login(mine.user)
        self.assertEqual(self.client.get(reverse("applicants", args=[theirs.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("edit_opportunity", args=[theirs.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("close_opportunity", args=[theirs.pk])).status_code, 404)

    def test_status_update_notifies_student_and_logs_event(self):
        company = make_company()
        opp = make_opp(company)
        student, _ = make_student()
        self.upload_resume(student)
        self.client.post(reverse("apply", args=[opp.pk]), {"cover_note": ""})
        app = Application.objects.get()
        self.login(company.user)
        self.assertEqual(self.client.get(reverse("applicants", args=[opp.pk])).status_code, 200)
        self.client.post(reverse("company_application_status", args=[app.pk]), {"status": "shortlisted"})
        app.refresh_from_db()
        self.assertEqual(app.status, "shortlisted")
        self.assertEqual(app.events.count(), 2)
        self.assertTrue(Notification.objects.filter(user=student, message__contains="Shortlisted").exists())

    def test_other_company_cannot_change_status(self):
        company = make_company()
        other = make_company("x@other.com", name="Other")
        opp = make_opp(company)
        student, _ = make_student()
        self.upload_resume(student)
        self.client.post(reverse("apply", args=[opp.pk]), {"cover_note": ""})
        app = Application.objects.get()
        self.login(other.user)
        response = self.client.post(reverse("company_application_status", args=[app.pk]), {"status": "selected"})
        self.assertEqual(response.status_code, 404)

    def test_resume_download_permissions(self):
        company = make_company()
        other = make_company("x@other.com", name="Other")
        opp = make_opp(company)
        student, _ = make_student()
        self.upload_resume(student)
        self.client.post(reverse("apply", args=[opp.pk]), {"cover_note": ""})
        resume = Resume.objects.get()
        url = reverse("resume_download", args=[resume.pk])
        self.assertEqual(self.client.get(url).status_code, 200)  # owner
        self.login(company.user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)  # company that received the application
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.login(other.user)
        self.assertEqual(self.client.get(url).status_code, 404)
        stranger, _ = make_student("stranger@example.com")
        self.login(stranger)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)


class StaffFlowTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.staff = User.objects.create_user("boss@example.com", "boss@example.com", PASSWORD, is_staff=True)

    def test_cannot_approve_listing_of_unverified_company(self):
        company = make_company(status="pending")
        opp = make_opp(company, status="pending")
        self.login(self.staff)
        self.client.post(reverse("manage_opportunity_action", args=[opp.pk]), {"action": "approve"})
        opp.refresh_from_db()
        self.assertEqual(opp.status, "pending")

    def test_verify_then_approve_makes_listing_public(self):
        company = make_company(status="pending")
        opp = make_opp(company, status="pending", title="Goes live")
        self.login(self.staff)
        self.client.post(reverse("manage_company_action", args=[company.pk]), {"action": "verify"})
        self.client.post(reverse("manage_opportunity_action", args=[opp.pk]), {"action": "approve"})
        opp.refresh_from_db()
        self.assertEqual(opp.status, "approved")
        self.client.logout()
        self.assertContains(self.client.get(reverse("explore")), "Goes live")
        self.assertTrue(Notification.objects.filter(user=company.user).exists())

    def test_reject_requires_reason(self):
        company = make_company()
        opp = make_opp(company, status="pending")
        self.login(self.staff)
        self.client.post(reverse("manage_opportunity_action", args=[opp.pk]), {"action": "reject", "reason": ""})
        opp.refresh_from_db()
        self.assertEqual(opp.status, "pending")
        self.client.post(reverse("manage_opportunity_action", args=[opp.pk]), {"action": "reject", "reason": "Vague"})
        opp.refresh_from_db()
        self.assertEqual(opp.status, "rejected")

    def test_suspend_closes_live_listings(self):
        company = make_company()
        opp = make_opp(company)
        self.login(self.staff)
        self.client.post(reverse("manage_company_action", args=[company.pk]), {"action": "suspend", "note": "Fraud"})
        opp.refresh_from_db()
        self.assertEqual(opp.status, "closed")

    def test_report_takedown(self):
        company = make_company()
        opp = make_opp(company)
        student, _ = make_student()
        self.login(student)
        self.client.post(reverse("report_opportunity", args=[opp.pk]), {"reason": "fake", "details": "scam"})
        from careers.models import Report
        report = Report.objects.get()
        self.login(self.staff)
        self.client.post(reverse("manage_report_action", args=[report.pk]), {"action": "takedown"})
        opp.refresh_from_db()
        report.refresh_from_db()
        self.assertEqual(opp.status, "closed")
        self.assertEqual(report.status, "resolved")

    def test_staff_pages_render_and_expire(self):
        company = make_company()
        make_opp(company, status="approved", days=-1)
        self.login(self.staff)
        for name in ("manage_dashboard", "manage_companies", "manage_opportunities", "manage_reports", "manage_users"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.client.post(reverse("manage_expire"))
        self.assertEqual(Opportunity.objects.filter(status="expired").count(), 1)

    def test_cannot_deactivate_self(self):
        self.login(self.staff)
        self.client.post(reverse("manage_user_toggle", args=[self.staff.pk]))
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.is_active)

    def test_security_headers_present(self):
        response = self.client.get(reverse("home"))
        self.assertIn("default-src 'self'", response["Content-Security-Policy"])
