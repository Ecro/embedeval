"""Firmware output is not guaranteed to be UTF-8.

On native_sim a printk with a non-ASCII character can leave a lone lead byte
(0xE2) in stdout. Decoding strictly raised UnicodeDecodeError inside
evaluate(), so every subprocess call that decodes text must use
errors="replace".
"""

import ast
import subprocess
import sys
from pathlib import Path

import embedeval.evaluator as evaluator

SRC = Path(evaluator.__file__)


def _text_mode_calls() -> list[ast.Call]:
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    calls = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            kw = {k.arg: k.value for k in node.keywords}
            text = kw.get("text")
            if isinstance(text, ast.Constant) and text.value is True:
                calls.append(node)
    return calls


def test_evaluator_has_text_mode_subprocess_calls() -> None:
    # Guard: the scan below must find something to check.
    assert len(_text_mode_calls()) >= 5


def test_every_text_mode_call_replaces_undecodable_bytes() -> None:
    missing = []
    for call in _text_mode_calls():
        kw = {k.arg: k.value for k in call.keywords}
        err = kw.get("errors")
        if not (isinstance(err, ast.Constant) and err.value == "replace"):
            missing.append(call.lineno)
    assert missing == [], f"text=True without errors='replace' at lines {missing}"


def test_lone_lead_byte_decodes_with_replace() -> None:
    # What the evaluator now does with a truncated UTF-8 sequence.
    out = subprocess.run(
        [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'OK \\xe2\\n')"],
        capture_output=True,
        text=True,
        errors="replace",
        check=True,
    ).stdout
    assert out.startswith("OK ")
    assert "�" in out
