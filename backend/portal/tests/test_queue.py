"""API tests for the queue features: tickets, appointments, planner, what-if, feedback, insights.
Run with:  python manage.py test portal"""
from datetime import timedelta

from django.utils import timezone

from portal.models import AdviserLog, Appointment, Ticket
from portal.tests.test_api import Base


class FeedbackAndTicketTests(Base):
    def test_ask_is_logged_and_can_be_rated(self):
        self.login("amina")
        r = self.client.post("/api/student/ask/", {"question": "Do I owe any fees?"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data["intent"], "fees")
        log = AdviserLog.objects.get(pk=r.data["log_id"])
        self.assertFalse(log.escalated)
        fb = self.client.post(f"/api/student/ask/{log.id}/feedback/", {"helpful": False, "comment": "unclear"}, format="json")
        self.assertEqual(fb.status_code, 200)
        log.refresh_from_db()
        self.assertIs(log.helpful, False)

    def test_feedback_needs_a_boolean_and_own_answer(self):
        self.login("amina")
        r = self.client.post("/api/student/ask/", {"question": "Do I owe any fees?"}, format="json")
        self.assertEqual(self.client.post(f"/api/student/ask/{r.data['log_id']}/feedback/", {"helpful": "yes"}, format="json").status_code, 400)
        self.login("brian")
        self.assertEqual(self.client.post(f"/api/student/ask/{r.data['log_id']}/feedback/", {"helpful": True}, format="json").status_code, 404)

    def test_unknown_question_escalates_and_can_become_a_ticket(self):
        self.login("brian")
        r = self.client.post("/api/student/ask/", {"question": "Can I defer my studies for a year?"}, format="json")
        self.assertTrue(r.data["escalate"])
        t = self.client.post("/api/student/tickets/", {"log_id": r.data["log_id"]}, format="json")
        self.assertEqual(t.status_code, 201, t.content)
        ticket = Ticket.objects.get(pk=t.data["id"])
        self.assertEqual(ticket.context["reg_no"], "CIT/0001/2024")  # context attached
        again = self.client.post("/api/student/tickets/", {"log_id": r.data["log_id"]}, format="json")
        self.assertEqual(again.status_code, 409)

    def test_at_most_three_open_tickets(self):
        self.login("brian")
        for i in range(3):
            self.assertEqual(self.client.post("/api/student/tickets/", {"question": f"Question number {i}"}, format="json").status_code, 201)
        self.assertEqual(self.client.post("/api/student/tickets/", {"question": "One too many"}, format="json").status_code, 409)

    def test_staff_answers_and_student_is_alerted_once(self):
        self.login("brian")
        tid = self.client.post("/api/student/tickets/", {"question": "How do I apply for deferment?"}, format="json").data["id"]
        self.login("staff1")
        queue = self.client.get("/api/tickets/?status=open")
        self.assertEqual([t["id"] for t in queue.data], [tid])
        self.assertIn("context", queue.data[0])
        short = self.client.post(f"/api/tickets/{tid}/respond/", {"response": "no"}, format="json")
        self.assertEqual(short.status_code, 400)
        ok = self.client.post(f"/api/tickets/{tid}/respond/", {"response": "Fill the deferment form at the registry."}, format="json")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.client.post(f"/api/tickets/{tid}/respond/", {"response": "Second answer"}, format="json").status_code, 409)
        self.login("brian")
        codes = [a["code"] for a in self.client.get("/api/student/dashboard/").data["attention"]]
        self.assertIn("TICKET_ANSWERED", codes)
        mine = self.client.get("/api/student/tickets/")
        self.assertEqual(mine.data[0]["response"], "Fill the deferment form at the registry.")
        codes = [a["code"] for a in self.client.get("/api/student/dashboard/").data["attention"]]
        self.assertNotIn("TICKET_ANSWERED", codes)

    def test_students_and_lecturers_cannot_use_the_queue(self):
        self.login("brian")
        self.assertEqual(self.client.get("/api/tickets/").status_code, 403)
        self.assertEqual(self.client.get("/api/insights/").status_code, 403)
        self.login("lec1")
        self.assertEqual(self.client.get("/api/tickets/").status_code, 403)


class AppointmentTests(Base):
    def slot_id(self):
        self.login("brian")
        slots = self.client.get("/api/student/appointments/").data["slots"]
        self.assertTrue(slots, "demo data should offer slots")
        return slots[0]["id"]

    def test_book_then_second_booking_refused_then_cancel(self):
        sid = self.slot_id()
        r = self.client.post("/api/student/appointments/", {"slot_id": sid, "note": "Waiver question"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        other = self.client.get("/api/student/appointments/").data["slots"][0]["id"]
        self.assertEqual(self.client.post("/api/student/appointments/", {"slot_id": other}, format="json").status_code, 409)
        self.assertEqual(self.client.delete(f"/api/student/appointments/{sid}/").status_code, 204)
        self.assertEqual(Appointment.objects.get(pk=sid).status, "open")

    def test_slot_cannot_be_double_booked(self):
        sid = self.slot_id()
        self.client.post("/api/student/appointments/", {"slot_id": sid}, format="json")
        self.login("amina")
        self.assertEqual(self.client.post("/api/student/appointments/", {"slot_id": sid}, format="json").status_code, 409)

    def test_host_adds_slots_and_overlap_is_refused(self):
        self.login("staff1")
        start = (timezone.now() + timedelta(days=5)).replace(microsecond=0).isoformat()
        r = self.client.post("/api/appointments/", {"starts_at": start, "minutes": 20, "count": 3, "topic": "Fees"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(len(r.data), 3)
        again = self.client.post("/api/appointments/", {"starts_at": start, "minutes": 20}, format="json")
        self.assertEqual(again.status_code, 409)

    def test_host_cannot_add_past_slots_or_bad_lengths(self):
        self.login("staff1")
        past = (timezone.now() - timedelta(days=1)).isoformat()
        self.assertEqual(self.client.post("/api/appointments/", {"starts_at": past}, format="json").status_code, 400)
        future = (timezone.now() + timedelta(days=9)).isoformat()
        self.assertEqual(self.client.post("/api/appointments/", {"starts_at": future, "minutes": 5}, format="json").status_code, 400)

    def test_booked_slot_cannot_be_deleted_by_host(self):
        sid = self.slot_id()
        self.client.post("/api/student/appointments/", {"slot_id": sid}, format="json")
        host_username = Appointment.objects.get(pk=sid).host.username
        self.login(host_username)
        self.assertEqual(self.client.delete(f"/api/appointments/{sid}/").status_code, 409)
        done = self.client.post(f"/api/appointments/{sid}/done/")
        self.assertEqual(done.status_code, 200)
        self.assertEqual(done.data["status"], "done")


class PlannerTests(Base):
    def ids(self, *codes):
        return [self.d["units"][c].id for c in codes]

    def test_clash_is_reported(self):
        self.login("peter")
        r = self.client.post("/api/student/planner/", {"unit_ids": self.ids("CIT 220", "CIT 240")}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.data["ok"])
        self.assertIn("TIMETABLE_CLASH", [i["code"] for i in r.data["plan_issues"]])

    def test_missing_prerequisite_reported(self):
        self.login("brian")
        r = self.client.post("/api/student/planner/", {"unit_ids": self.ids("CIT 305")}, format="json")
        self.assertFalse(r.data["ok"])
        self.assertEqual(r.data["units"][0]["issues"][0]["code"], "PREREQ_MISSING")

    def test_apply_registers_a_clean_plan(self):
        self.login("peter")
        r = self.client.post("/api/student/planner/", {"unit_ids": self.ids("CIT 240", "CIT 260"), "apply": True}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        # CIT 240 and CIT 260 were already registered in the demo, so nothing new is created
        self.assertEqual(r.data["registered"], [])

    def test_apply_refuses_a_blocked_plan(self):
        self.login("brian")
        self.client.patch("/api/student/profile/", {"next_of_kin_phone": "0711223344"}, format="json")
        r = self.client.post("/api/student/planner/", {"unit_ids": self.ids("CIT 305"), "apply": True}, format="json")
        self.assertEqual(r.status_code, 422)

    def test_apply_refuses_when_profile_incomplete(self):
        self.login("brian")  # no next of kin phone in the demo data
        r = self.client.post("/api/student/planner/", {"unit_ids": self.ids("CIT 240"), "apply": True}, format="json")
        self.assertEqual(r.status_code, 422)
        self.assertTrue(r.data["profile_issues"])

    def test_apply_registers_when_everything_is_clear(self):
        self.login("brian")
        self.client.patch("/api/student/profile/", {"next_of_kin_phone": "0711223344"}, format="json")
        r = self.client.post("/api/student/planner/", {"unit_ids": self.ids("CIT 240"), "apply": True}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.data["registered"], ["CIT 240"])

    def test_bad_input_and_foreign_units(self):
        self.login("brian")
        self.assertEqual(self.client.post("/api/student/planner/", {"unit_ids": "x"}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/student/planner/", {"unit_ids": [999999]}, format="json").status_code, 404)


class WhatIfAndAlertTests(Base):
    def test_whatif_projection_and_assumptions(self):
        self.login("brian")
        base = self.client.get("/api/student/whatif/")
        self.assertEqual(base.status_code, 200, base.content)
        self.assertIn("projection", base.data)
        self.assertTrue(base.data["assumptions"])
        better = self.client.get("/api/student/whatif/", {"assume": "CIT 240,CIT 260", "load": 12})
        self.assertEqual(better.status_code, 200)
        self.assertIn("CIT 240", better.data["assumed"])
        self.assertEqual(self.client.get("/api/student/whatif/", {"assume": "NOPE 999"}).status_code, 400)

    def test_failed_prerequisite_raises_a_chain_alert(self):
        self.login("brian")  # failed CIT 201, which CIT 305 needs
        alerts = self.client.get("/api/student/dashboard/").data["attention"]
        chain = [a for a in alerts if a["code"] == "PREREQ_CHAIN"]
        self.assertTrue(chain)
        self.assertIn("CIT 305", chain[0]["text"])


class InsightsTests(Base):
    def test_insights_count_questions_and_escalations(self):
        self.login("brian")
        self.client.post("/api/student/ask/", {"question": "Do I owe any fees?"}, format="json")
        self.client.post("/api/student/ask/", {"question": "Can I register for CIT 305?"}, format="json")
        self.client.post("/api/student/ask/", {"question": "Tell me a joke"}, format="json")
        self.login("hod1")
        r = self.client.get("/api/insights/?days=7")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data["questions"], 3)
        self.assertEqual(r.data["escalated"], 1)
        self.assertEqual(r.data["ai_resolution_percent"], 67)
        self.assertIn("CIT 305", [u["code"] for u in r.data["top_units"]])
        self.assertTrue(r.data["unclear"])
        self.assertNotIn("student", r.data["unclear"][0])  # no names in the unclear list
