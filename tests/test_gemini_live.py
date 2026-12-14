"""Live Gemini tool-config checks. Needs GEMINI_API_KEY. Not run in unittest discover by default."""
from __future__ import annotations

import os
import unittest

from google import genai
from google.genai import types

MODEL = "gemini-3.8-flash"
BROWSER = types.FunctionDeclaration(
    name="browser",
    description="Control Chromium",
    parameters=types.Schema(
        type=types.Type.OBJECT,
        properties={
            "action": types.Schema(type=types.Type.STRING),
            "url": types.Schema(type=types.Type.STRING),
        },
        required=["action"],
    ),
)
FN_TOOLS = [types.Tool(function_declarations=[BROWSER])]


@unittest.skipUnless(os.environ.get("GEMINI_API_KEY"), "GEMINI_API_KEY not set")
class GeminiToolConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    def test_hi_with_function_tools_only(self):
        resp = self.client.models.generate_content(
            model=MODEL,
            contents="hi how are you",
            config=types.GenerateContentConfig(tools=FN_TOOLS),
        )
        self.assertTrue((resp.text or "").strip())

    def test_browser_navigate_function_call(self):
        chat = self.client.chats.create(
            model=MODEL,
            config=types.GenerateContentConfig(
                system_instruction="Call browser navigate for any URL.",
                tools=FN_TOOLS,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
        resp = chat.send_message("open https://example.com")
        names = []
        cand = (resp.candidates or [None])[0]
        if cand and cand.content:
            for part in cand.content.parts or []:
                fc = getattr(part, "function_call", None)
                if fc and getattr(fc, "name", None):
                    names.append(fc.name)
        self.assertIn("browser", names)
