"""Tests for scripts/generate_expected_output.py keyword selection."""

import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).parent.parent / "scripts" / "generate_expected_output.py"
_spec = importlib.util.spec_from_file_location("generate_expected_output", _SCRIPT)
assert _spec and _spec.loader
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


REFERENCE = """
int main(void)
{
    printk("HMAC OK %02x%02x\\n", mac[0], mac[1]);
    printk("Derived key[0..3]: %02x\\n", key[0]);
    if (ret) {
        printk("HMAC FAILED\\n");
    }
}
"""


class TestExtractKeywords:
    def test_keeps_prompt_quoted_text_the_reference_prints(self) -> None:
        """security-008 (2026-12-06): the prompt says print "HMAC OK" followed
        by bytes — the keyword is exactly "HMAC OK", not the reference's
        wording."""
        prompt = 'Print "HMAC OK" followed by the first 4 bytes, or "HMAC FAILED".'
        assert gen.extract_keywords(prompt, REFERENCE) == ["HMAC OK"]

    def test_reference_only_wording_is_never_a_keyword(self) -> None:
        prompt = "Print the first 4 bytes of the derived key as hex."
        assert gen.extract_keywords(prompt, REFERENCE) == []

    def test_error_path_message_excluded(self) -> None:
        prompt = 'On failure print "HMAC FAILED".'
        assert gen.extract_keywords(prompt, REFERENCE) == []

    def test_quoted_but_never_printed_excluded(self) -> None:
        prompt = 'Use the compatible string "vendor,example-sensor".'
        assert gen.extract_keywords(prompt, REFERENCE) == []

    def test_format_specifier_reduced_to_literal_prefix(self) -> None:
        code = 'int main(void) { printk("Final counter: %d\\n", c); }'
        prompt = 'Print "Final counter: %d" when both threads finish.'
        assert gen.extract_keywords(prompt, code) == ["Final counter:"]

    def test_backtick_quotes_count(self) -> None:
        code = 'int main(void) { printk("RNG OK\\n"); }'
        assert gen.extract_keywords("Print `RNG OK` on success.", code) == ["RNG OK"]

    def test_substring_of_longer_keyword_dropped(self) -> None:
        code = 'int main(void) { printk("Done\\n"); printk("Work Done fast\\n"); }'
        prompt = 'Print "Work Done fast" and then "Done".'
        assert gen.extract_keywords(prompt, code) == ["Work Done fast"]

    def test_empty_inputs(self) -> None:
        assert gen.extract_keywords("", "") == []


class TestParseMissing:
    def test_parses_evaluator_detail(self) -> None:
        assert gen.parse_missing("Missing: ['KEY EXPOSED', 'x']") == [
            "KEY EXPOSED",
            "x",
        ]

    def test_all_found(self) -> None:
        assert gen.parse_missing("all found") == []

    def test_malformed_detail_raises(self) -> None:
        with pytest.raises((ValueError, SyntaxError)):
            gen.parse_missing("Missing: [unterminated")


class TestMainGuards:
    def test_writing_without_runtime_verification_is_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(SystemExit) as exc:
            gen.main(["--cases", str(tmp_path), "--overwrite"])
        assert exc.value.code == 2

    def test_dry_run_needs_no_runtime_verification(self, tmp_path: Path) -> None:
        assert gen.main(["--cases", str(tmp_path), "--overwrite", "--dry-run"]) == 0

    def test_existing_files_untouched_without_overwrite(self, tmp_path: Path) -> None:
        case = tmp_path / "zephyr" / "demo-001"
        (case / "checks").mkdir(parents=True)
        (case / "reference").mkdir()
        (case / "metadata.yaml").write_text("sdk: zephyr\nplatform: native_sim\n")
        (case / "prompt.md").write_text("Print the value.")
        (case / "reference" / "main.c").write_text(
            '#include <zephyr/kernel.h>\nint main(void) { printk("Value: 1\\n"); }\n'
        )
        eo = case / "checks" / "expected_output.txt"
        eo.write_text("Value:\n")
        assert gen.main(["--cases", str(tmp_path)]) == 0
        assert eo.read_text() == "Value:\n"
