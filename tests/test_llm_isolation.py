"""Benchmark calls see the prompt and nothing else.

`claude -p` started inside the repository loaded CLAUDE.md and auto-memory
and could read cases/ (references, checks) with its tools; 2026-12 Sonnet
5.5 and Haiku 5.5 sessions did read reference solutions. The retry for
"prose" answers also told every Kconfig/overlay/udev case to answer in C.
"""

import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

from embedeval.llm_client import (
    _PROSE_RETRY_SUFFIX,
    CLAUDE_CODE_ISOLATION_ARGS,
    _call_claude_code,
    _looks_like_prose,
    call_model,
)
from embedeval.models import LLMResponse, TokenUsage

REPO = Path(__file__).resolve().parents[1]


def _ok(result: str) -> MagicMock:
    proc = MagicMock()
    proc.returncode = 0
    proc.stderr = ""
    proc.stdout = json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": result,
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }
    )
    return proc


def _response(code: str, raw: str) -> LLMResponse:
    return LLMResponse(
        model="m",
        generated_code=code,
        token_usage=TokenUsage(input_tokens=1, output_tokens=1, total_tokens=2),
        cost_usd=0.0,
        duration_seconds=0.0,
        raw_text=raw,
    )


class TestClaudeCodeIsolation:
    @patch("embedeval.llm_client.subprocess.run")
    def test_no_tools_mcp_settings_or_system_prompt(self, mock_run: MagicMock) -> None:
        mock_run.return_value = _ok("```c\nint x;\n```")
        _call_claude_code("claude-code://claude-haiku-5-5", "p", timeout=5.0)
        cmd = mock_run.call_args.args[0]
        for flag in ("--tools", "--setting-sources", "--system-prompt"):
            assert cmd[cmd.index(flag) + 1] == ""
        assert "--strict-mcp-config" in cmd
        assert "--no-session-persistence" in cmd
        assert tuple(cmd[4 : 4 + len(CLAUDE_CODE_ISOLATION_ARGS)]) == (
            CLAUDE_CODE_ISOLATION_ARGS
        )

    @patch("embedeval.llm_client.subprocess.run")
    def test_runs_in_empty_directory_outside_repo(self, mock_run: MagicMock) -> None:
        seen: dict[str, object] = {}

        def fake_run(cmd: list[str], **kwargs: object) -> MagicMock:
            cwd = Path(str(kwargs["cwd"]))
            seen["cwd"] = cwd
            seen["entries"] = os.listdir(cwd)
            return _ok("```c\nint x;\n```")

        mock_run.side_effect = fake_run
        _call_claude_code("claude-code://sonnet", "p", timeout=5.0)
        cwd = seen["cwd"]
        assert isinstance(cwd, Path)
        assert seen["entries"] == []
        assert REPO not in cwd.parents and cwd != REPO
        assert not cwd.exists()  # removed after the call

    @patch("embedeval.llm_client.subprocess.run")
    def test_raw_reply_kept(self, mock_run: MagicMock) -> None:
        reply = "Here it is:\n```kconfig\nCONFIG_GPIO=y\n```\nDone."
        mock_run.return_value = _ok(reply)
        r = _call_claude_code("claude-code://sonnet", "p", timeout=5.0)
        assert r.generated_code == "CONFIG_GPIO=y"
        assert r.raw_text == reply


class TestFormatNeutralRetry:
    def test_fenced_fragment_is_not_prose(self) -> None:
        raw = "```kconfig\nCONFIG_BT=y\nCONFIG_BT_PERIPHERAL=y\n```"
        assert _looks_like_prose("CONFIG_BT=y\nCONFIG_BT_PERIPHERAL=y", raw) is False

    def test_unfenced_prose_still_prose(self) -> None:
        text = "You should enable Bluetooth in your configuration."
        assert _looks_like_prose(text, text) is True

    def test_empty_reply_is_prose_even_with_fence(self) -> None:
        assert _looks_like_prose("", "```\n```") is True

    def test_suffix_does_not_demand_c(self) -> None:
        assert "C source" not in _PROSE_RETRY_SUFFIX
        assert "```c" not in _PROSE_RETRY_SUFFIX

    @patch("embedeval.llm_client._call_claude_code")
    def test_fenced_kconfig_answer_not_retried(self, mock_cc: MagicMock) -> None:
        mock_cc.return_value = _response(
            "CONFIG_MCUMGR=y", "```kconfig\nCONFIG_MCUMGR=y\n```"
        )
        r = call_model("claude-code://sonnet", "Write a Kconfig fragment")
        assert mock_cc.call_count == 1
        assert r.generated_code == "CONFIG_MCUMGR=y"

    @patch("embedeval.llm_client._call_claude_code")
    def test_prose_retried_with_neutral_suffix(self, mock_cc: MagicMock) -> None:
        mock_cc.side_effect = [
            _response("I would enable MCUmgr.", "I would enable MCUmgr."),
            _response("CONFIG_MCUMGR=y", "```\nCONFIG_MCUMGR=y\n```"),
        ]
        r = call_model("claude-code://sonnet", "Write a Kconfig fragment")
        assert mock_cc.call_count == 2
        assert mock_cc.call_args_list[1].args[1].endswith(_PROSE_RETRY_SUFFIX)
        assert r.generated_code == "CONFIG_MCUMGR=y"


def test_runner_records_raw_response(tmp_path: Path) -> None:
    from embedeval.models import (
        CaseCategory,
        CaseMetadata,
        CaseTier,
        DifficultyTier,
        EvalPlatform,
        Sdk,
        Visibility,
    )
    from embedeval.runner import _run_single_case

    case_dir = tmp_path / "c1"
    case_dir.mkdir()
    meta = CaseMetadata(
        id="c1",
        category=CaseCategory.GPIO_BASIC,
        difficulty=DifficultyTier.EASY,
        title="t",
        description="d",
        tags=[],
        platform=EvalPlatform.NATIVE_SIM,
        sdk=Sdk.ZEPHYR,
        estimated_tokens=100,
        sdk_version="4.1.0",
        visibility=Visibility.PUBLIC,
        tier=CaseTier.CORE,
    )
    raw = "```c\nint main(void) { return 0; }\n```"
    with (
        patch("embedeval.runner.call_model") as mock_call,
        patch("embedeval.runner.evaluate") as mock_eval,
    ):
        mock_call.return_value = _response("int main(void) { return 0; }", raw)
        mock_eval.return_value = MagicMock(passed=True)
        result = _run_single_case(
            meta=meta,
            case_dir=case_dir,
            prompt="p",
            context_files=[],
            model="m",
            attempt=1,
            feedback_rounds=0,
        )
    assert result.raw_response == raw


def test_default_timeout_allows_long_answers() -> None:
    # 300 s timed out twice on one Haiku 5.5 control-dsp-038 answer (n2, n3),
    # recording FAIL@L0 with no answer; 1500 s produced a normal 4 kB file.
    import inspect

    assert inspect.signature(call_model).parameters["timeout"].default >= 900.0
