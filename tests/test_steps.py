"""
tests/test_steps.py - "Så tänker Bengan": stegen som orkestreraren rapporterar
och att servern skickar dem rad för rad innan svaret.
"""

import json
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock

from google.genai import types

from core import orchestrator
from interfaces import server


def fake_response(calls=None, text=None):
    """Ser ut som ett svar från Gemini: antingen verktygsanrop eller text."""
    content = types.Content(role="model", parts=[types.Part.from_text(text="...")])
    return SimpleNamespace(function_calls=calls, text=text,
                           candidates=[SimpleNamespace(content=content)])


def make_orchestrator(*responses):
    """En orkestrerare utan riktig Gemini, minne eller logg."""
    bengan = orchestrator.JarvisOrchestrator.__new__(orchestrator.JarvisOrchestrator)
    bengan.model_name = "test"
    bengan.history = []
    bengan.pending = {}
    bengan.memory = SimpleNamespace(get_context_prompt=lambda: "")
    bengan.client = SimpleNamespace(models=SimpleNamespace(generate_content=mock.Mock(side_effect=list(responses))))
    bengan._execute_tool = mock.Mock(return_value="1 640 kcal")
    return bengan


class TestSteps(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(orchestrator, "log_event")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_read_tool_gives_three_steps(self):
        call = SimpleNamespace(name="vad_har_jag_atit", args={})
        bengan = make_orchestrator(fake_response(calls=[call]), fake_response(text="Du har ätit 1 640 kcal."))
        seen = []
        result = bengan.chat(text="Hur mycket har jag ätit?", on_step=seen.append)

        self.assertEqual([s["kind"] for s in result["steps"]], ["cloud", "read", "cloud"])
        self.assertEqual(result["steps"][1]["agent"], "Matcoach")
        self.assertEqual(result["steps"][1]["text"], "Läser matdagboken")
        self.assertEqual(seen, result["steps"])   # samma steg, i samma ordning, medan det händer

    def test_change_tool_waits_and_is_not_run(self):
        call = SimpleNamespace(name="skapa_kalenderhandelse", args={"titel": "Labb 3", "timme": 9})
        bengan = make_orchestrator(fake_response(calls=[call]), fake_response(text="Väntar på ditt godkännande."))
        result = bengan.chat(text="Boka labb 3 kl 9")

        change = result["steps"][1]
        self.assertEqual(change["kind"], "change")
        self.assertIn("Labb 3", change["text"])
        bengan._execute_tool.assert_not_called()

    def test_direct_answer_has_one_cloud_step(self):
        bengan = make_orchestrator(fake_response(text="Till er tjänst, sir."))
        result = bengan.chat(text="Hej")
        self.assertEqual([s["kind"] for s in result["steps"]], ["cloud"])


class FakeBengan:
    def chat(self, text=None, audio=None, on_step=None, allow_finance=True):
        on_step({"agent": "Bengan", "kind": "cloud", "text": "Skickar frågan till Gemini"})
        return {"reply": "Hej, sir.", "agents": ["Bengan"], "pending": [], "open_view": None,
                "steps": [{"agent": "Bengan", "kind": "cloud", "text": "Skickar frågan till Gemini"}]}


class TestStreamingChat(unittest.TestCase):
    def setUp(self):
        self.patches = [mock.patch.object(server, "get_orchestrator", return_value=FakeBengan()),
                        mock.patch.object(server, "log_event")]
        for p in self.patches:
            p.start()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.JarvisRequestHandler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        for p in self.patches:
            p.stop()

    def test_steps_come_before_the_answer(self):
        port = self.httpd.server_address[1]
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/chat", data=json.dumps({"text": "Hej"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}",
                     "X-Jarvis-Token": server.SESSION_TOKEN})
        with urllib.request.urlopen(req) as resp:
            lines = [json.loads(line) for line in resp.read().decode("utf-8").splitlines() if line.strip()]

        self.assertEqual(lines[0]["step"]["kind"], "cloud")
        self.assertEqual(lines[-1]["result"]["reply"], "Hej, sir.")


if __name__ == "__main__":
    unittest.main()
