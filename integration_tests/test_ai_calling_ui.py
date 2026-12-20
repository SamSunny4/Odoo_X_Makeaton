"""Tests for the website Call button, API fallback to tel: dialer, and /call/ endpoint."""
import json
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from ai_calling import receptionist
from core.models import Learner
from office.models import Callback


class WebsiteAiCallingTests(TestCase):
    @override_settings(
        AI_CALLING_ENABLED=False,
        GEMINI_API_KEY="",
        SCHOOL_PHONE="+91 98765 00001",
    )
    def test_no_api_key_falls_back_to_default_caller_tel_link(self):
        resp = self.client.get(reverse("office:landing"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'href="tel:+919876500001"')
        self.assertContains(resp, 'data-enabled="false"')
        self.assertNotContains(resp, 'id="fg-call-panel"')

        call_resp = self.client.post(
            reverse("office:ai_call"),
            data=json.dumps({"message": "Hi"}),
            content_type="application/json",
        )
        self.assertEqual(call_resp.status_code, 503)
        self.assertEqual(call_resp.json()["fallback_phone"], "+91 98765 00001")

    @override_settings(
        AI_CALLING_ENABLED=True,
        GEMINI_API_KEY="secret-test-key-should-never-leak",
        GEMINI_MODEL="gemini-2.5-flash-lite",
        SCHOOL_PHONE="+910000000000",
    )
    def test_api_key_enables_call_ui_without_leaking_secret(self):
        resp = self.client.get(reverse("office:landing"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="fg-call-panel"')
        self.assertContains(resp, 'data-enabled="true"')
        self.assertContains(resp, "ai_call.js")
        self.assertContains(resp, "ai_call.css")
        self.assertContains(resp, "voice_call.js")
        self.assertContains(resp, 'id="fg-call-orb"')
        self.assertContains(resp, 'id="fg-call-timer"')
        self.assertContains(resp, 'id="fg-call-pause-fill"')
        self.assertNotContains(resp, "secret-test-key-should-never-leak")

    @override_settings(
        AI_CALLING_ENABLED=True,
        GEMINI_API_KEY="secret-test-key",
        GEMINI_MODEL="gemini-2.5-flash-lite",
        SCHOOL_PHONE="+910000000000",
    )
    def test_call_endpoint_faq_gemini_fallback_privacy_and_lead_dedup(self):
        url = reverse("office:ai_call")

        # 1. Local FAQ skips Gemini.
        with patch("office.views._call_gemini") as mocked:
            r = self.client.post(
                url,
                data=json.dumps({"message": "How much is Car Learner?", "history": []}),
                content_type="application/json",
            )
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertEqual(data["reply"], receptionist.FAQ["car"])
            self.assertEqual(data["engine"], "Local guide")
            mocked.assert_not_called()

        # 2. Sensitive input is blocked and omitted from history.
        r = self.client.post(
            url,
            data=json.dumps({"message": "My phone is 9876543210", "history": []}),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data["blocked"])
        self.assertEqual(data["reply"], receptionist.PRIVATE)
        self.assertEqual(data["history"], [])

        # 3. Open-ended question calls Gemini; never leaks key.
        with patch("office.views._call_gemini", return_value="We train in calm Pune lanes.") as mocked:
            r = self.client.post(
                url,
                data=json.dumps({"message": "Is training calm for beginners?", "history": []}),
                content_type="application/json",
            )
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertEqual(data["reply"], "We train in calm Pune lanes.")
            self.assertEqual(data["engine"], "Gemini AI")
            self.assertNotIn("secret-test-key", r.content.decode("utf-8"))
            mocked.assert_called_once()

        # 4. Gemini network error gracefully hands off.
        with patch("office.views._call_gemini", side_effect=TimeoutError("timeout")):
            r = self.client.post(
                url,
                data=json.dumps({"message": "Can you verify my RTO slot?", "history": []}),
                content_type="application/json",
            )
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["reply"], receptionist.HANDOFF)

        # 5. Save callback creates Learner(source='call') + Callback and deduplicates.
        lead_payload = {
            "action": "save_lead",
            "name": "Voice Caller",
            "phone": "0001234567",
            "course_code": "plus",
            "preferred_time": "Evening",
            "has_ll": True,
        }
        r1 = self.client.post(url, data=json.dumps(lead_payload), content_type="application/json")
        r2 = self.client.post(url, data=json.dumps(lead_payload), content_type="application/json")
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(Learner.objects.filter(phone="0001234567", source=Learner.Source.CALL).count(), 1)
        self.assertEqual(Callback.objects.filter(learner__phone="0001234567").count(), 1)

    @override_settings(
        AI_CALLING_ENABLED=True,
        GEMINI_API_KEY="secret-chat-key",
        GEMINI_MODEL="gemini-2.5-flash-lite",
    )
    def test_chat_uses_gemini_on_unmatched_and_falls_back_to_python(self):
        from chatbox.assistant import FALLBACK_REPLY

        url = reverse("office:chat")

        # Exact FAQ stays on fast Python engine without hitting Gemini.
        with patch("office.views._call_gemini") as mocked:
            r = self.client.post(
                url,
                data=json.dumps({"message": "How much is Car Learner?", "state": {}}),
                content_type="application/json",
            )
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["engine"], "Python guide")
            self.assertIn("₹7,500", r.json()["reply"])
            mocked.assert_not_called()

        # Unmatched open-ended question uses Gemini AI and keeps secret server-side.
        with patch("office.views._call_gemini", return_value="We start beginners on quiet lanes before city traffic.") as mocked:
            r = self.client.post(
                url,
                data=json.dumps({
                    "message": "I am nervous about driving in traffic",
                    "state": {},
                    "history": [{"role": "user", "content": "Looking for lessons"}],
                }),
                content_type="application/json",
            )
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertEqual(data["engine"], "Gemini AI")
            self.assertEqual(data["reply"], "We start beginners on quiet lanes before city traffic.")
            self.assertNotIn("secret-chat-key", r.content.decode("utf-8"))
            mocked.assert_called_once()

        # Gemini timeout falls back cleanly to the Python engine reply.
        with patch("office.views._call_gemini", side_effect=TimeoutError("timeout")):
            r = self.client.post(
                url,
                data=json.dumps({"message": "I am nervous about driving in traffic", "state": {}}),
                content_type="application/json",
            )
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertEqual(data["engine"], "Python fallback")
            self.assertEqual(data["reply"], FALLBACK_REPLY)

        # Real 10-digit phone numbers are never sent to Gemini.
        with patch("office.views._call_gemini") as mocked:
            r = self.client.post(
                url,
                data=json.dumps({"message": "Reach me at 9876543210 please", "state": {}}),
                content_type="application/json",
            )
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["reply"], FALLBACK_REPLY)
            mocked.assert_not_called()

    @override_settings(AI_CALLING_ENABLED=False, GEMINI_API_KEY="")
    def test_chat_uses_python_only_when_no_api_key(self):
        from chatbox.assistant import FALLBACK_REPLY

        with patch("office.views._call_gemini") as mocked:
            r = self.client.post(
                reverse("office:chat"),
                data=json.dumps({"message": "Tell me something unusual about slopes", "state": {}}),
                content_type="application/json",
            )
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["engine"], "Python guide")
            self.assertEqual(r.json()["reply"], FALLBACK_REPLY)
            mocked.assert_not_called()

    @override_settings(
        AI_CALLING_ENABLED=True,
        GEMINI_API_KEY="secret-smart-key",
        GEMINI_MODEL="gemini-2.5-flash-lite",
    )
    def test_smart_router_nuanced_query_structured_json_and_live_context(self):
        from office import ai_brain

        # Nuanced question mentioning "car" should route to Gemini instead of a canned fee line.
        gemini_payload = json.dumps({
            "reply": "Start with Car Learner in the Evening shift — dual-control cars help beginners build confidence.",
            "extracted_lead": {
                "name": "Priya Verma",
                "phone": "0005551234",
                "course_code": "car",
                "preferred_time": "Evening",
                "has_ll": False,
            },
            "suggestions": ["50/50 installments", "Woman instructor option?", "Request a callback"],
            "ready_to_save": True,
        })
        with patch("office.views._call_gemini", return_value=gemini_payload) as mocked:
            r = self.client.post(
                reverse("office:ai_call"),
                data=json.dumps({
                    "message": "I am nervous about Pune traffic and work until 6 PM, which car course fits me?",
                    "history": [],
                }),
                content_type="application/json",
            )
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertEqual(data["engine"], "Gemini AI")
            self.assertIn("Evening shift", data["reply"])
            self.assertEqual(data["fields"]["name"], "Priya Verma")
            self.assertEqual(data["fields"]["phone"], "0005551234")
            self.assertEqual(data["fields"]["preferred_time"], "Evening")
            self.assertFalse(data["fields"]["has_ll"])
            self.assertTrue(data["ready_to_save"])
            self.assertEqual(data["suggestions"][0], "50/50 installments")
            mocked.assert_called_once()

        # Chatbot also routes nuanced queries containing "car" to Gemini and surfaces smart chips.
        with patch("office.views._call_gemini", return_value=gemini_payload) as mocked:
            r = self.client.post(
                reverse("office:chat"),
                data=json.dumps({
                    "message": "I work until 6 PM and feel nervous about traffic, which car course should I pick?",
                    "state": {},
                }),
                content_type="application/json",
            )
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertEqual(data["engine"], "Gemini AI")
            self.assertEqual(data["suggestions"][0], "50/50 installments")
            mocked.assert_called_once()

        # Live system prompt carries aggregate non-PII facts and mentions new features.
        prompt = ai_brain.build_system_prompt(mode="call")
        self.assertIn("Live fleet summary (counts only)", prompt)
        self.assertIn("50/50 installment plan", prompt)
        self.assertIn("Digital Lesson Card", prompt)
        self.assertIn("Evening 16:00–20:00", prompt)

        # Malformed JSON from Gemini falls back safely to plain text without crashing.
        parsed = ai_brain.parse_gemini_response("```json\n{not valid json")
        self.assertIn("not valid json", parsed["reply"])
        self.assertEqual(parsed["extracted_lead"], {})

    @override_settings(
        AI_CALLING_ENABLED=True,
        GEMINI_API_KEY="secret-test-key",
        GEMINI_MODEL="gemini-2.5-flash-lite",
    )
    def test_callback_prompt_does_not_trap_pricing_question(self):
        url = reverse("office:ai_call")
        history = [
            {"role": "user", "content": "I want to book a trial callback"},
            {"role": "assistant", "content": "What fictional name should I use for the callback?"},
        ]
        r = self.client.post(
            url,
            data=json.dumps({"message": "Uh, can I know the pricing?", "history": history}),
            content_type="application/json",
        )
        self.assertEqual(r.status_code, 200)
        reply = r.json()["reply"]
        self.assertNotIn("fictional name", reply.lower())
        self.assertIn("₹3,500", reply)
        self.assertIn("₹7,500", reply)
        self.assertIn("₹10,500", reply)
        self.assertIn("₹700", reply)
