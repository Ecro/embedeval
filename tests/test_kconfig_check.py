"""Tests for Kconfig-fragment verification (stage 2c).

Log excerpts are copied from real ``west build --cmake-only`` runs in the
``embedeval-zephyr`` image (Zephyr 4.1, nrf52840dk/nrf52840), including
Kconfig's hard line wrapping.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from embedeval import evaluator
from embedeval.evaluator import _run_compile_gate, _run_runtime, evaluate
from embedeval.kconfig_check import (
    KconfigDiagnostics,
    assigned_symbols,
    is_environment_dependency,
    judge,
    parse_diagnostics,
)
from embedeval.models import VerificationLevel
from embedeval.verification import classify_case

RAN = "Parsing /opt/zephyrproject/zephyr/Kconfig\n"

UNDEFINED_LOG = (
    RAN + "/workspace/prj.conf:3: warning: attempt to assign the value 'y' to the "
    "undefined symbol SPI_DMA\n\nerror: Aborting due to Kconfig warnings\n"
)

UNMET_LOG = RAN + (
    "warning: BT_MESH (defined at subsys/bluetooth/host/../mesh/Kconfig:6) was "
    "assigned the value 'y' but\n"
    "got the value 'n'. Check these unsatisfied dependencies: BT_OBSERVER (=n). See\n"
    "http://docs.zephyrproject.org/latest/kconfig.html#CONFIG_BT_MESH and/or look "
    "up BT_MESH in the\n"
    "menuconfig/guiconfig interface. The Application Development Primer, Setting "
    "Configuration Values,\n"
    "and Kconfig - Tips and Best Practices sections of the manual might be helpful "
    "too.\n"
)

# Path on its own wrapped line: the parser must still join it.
UNMET_WRAPPED_PATH_LOG = RAN + (
    "warning: BOOT_VERSION_CMP_USE_BUILD_NUMBER (defined at\n"
    "/opt/zephyrproject/bootloader/mcuboot/boot/zephyr/Kconfig:798) was assigned "
    "the value 'y' but got\n"
    "the value 'n'. Check these unsatisfied dependencies: (UPDATEABLE_IMAGE_NUMBER "
    "> 1 || BOOT_DIRECT_XIP\n"
    "|| BOOT_RAM_LOAD || MCUBOOT_DOWNGRADE_PREVENTION) (=n). See\n"
    "http://docs.zephyrproject.org/latest/kconfig.html#CONFIG_BOOT_VERSION_CMP_USE"
    "_BUILD_NUMBER and/or\n"
)

ENV_DEP_LOG = RAN + (
    "warning: USB_CDC_ACM (defined at subsys/usb/device/class/Kconfig.cdc:6) was "
    "assigned the value 'y'\n"
    "but got the value 'n'. Check these unsatisfied dependencies:\n"
    "DT_HAS_ZEPHYR_CDC_ACM_UART_ENABLED (=n). See\n"
    "http://docs.zephyrproject.org/latest/kconfig.html#CONFIG_USB_CDC_ACM and/or\n"
)

NOT_CONFIGURABLE_LOG = RAN + (
    "error: BOOT_ENCRYPT_RSA (defined at "
    "/opt/zephyrproject/bootloader/mcuboot/boot/zephyr/Kconfig:514)\n"
    "is assigned in a configuration file, but is not directly user-configurable "
    "(has no prompt). It gets\n"
    "its value indirectly from other symbols. See\n"
)

CHOICE_LOG = RAN + (
    "warning: The choice symbol MCUBOOT_IMG_MANAGER (defined at "
    "subsys/dfu/Kconfig:26) was selected (set\n"
    "=y), but no symbol ended up as the choice selection. See\n"
    "http://docs.zephyrproject.org/latest/kconfig.html#CONFIG_MCUBOOT_IMG_MANAGER "
    "and/or look up\n"
)

MALFORMED_LOG = RAN + (
    "/workspace/prj.conf:8: warning: ignoring malformed line "
    "'LOG_MODULE_REGISTER(stack_check, LOG_LEVEL_DBG);'\n"
)


class TestParseDiagnostics:
    def test_undefined_symbol(self) -> None:
        diag = parse_diagnostics(UNDEFINED_LOG)
        assert diag.ran
        assert diag.undefined == {"SPI_DMA"}

    def test_unmet_dependency_across_wrapped_lines(self) -> None:
        diag = parse_diagnostics(UNMET_LOG)
        assert diag.unmet == {"BT_MESH": "BT_OBSERVER (=n)"}

    def test_unmet_dependency_with_wrapped_path(self) -> None:
        diag = parse_diagnostics(UNMET_WRAPPED_PATH_LOG)
        assert "BOOT_VERSION_CMP_USE_BUILD_NUMBER" in diag.unmet
        assert (
            "MCUBOOT_DOWNGRADE_PREVENTION"
            in diag.unmet["BOOT_VERSION_CMP_USE_BUILD_NUMBER"]
        )

    def test_not_user_configurable(self) -> None:
        assert parse_diagnostics(NOT_CONFIGURABLE_LOG).not_configurable == {
            "BOOT_ENCRYPT_RSA"
        }

    def test_choice_with_no_selection(self) -> None:
        diag = parse_diagnostics(CHOICE_LOG)
        assert diag.choice_overridden == {"MCUBOOT_IMG_MANAGER": "no symbol"}

    def test_malformed_line(self) -> None:
        assert parse_diagnostics(MALFORMED_LOG).malformed == [
            "LOG_MODULE_REGISTER(stack_check, LOG_LEVEL_DBG);"
        ]

    def test_clean_log(self) -> None:
        diag = parse_diagnostics(RAN + "-- Configuring done\n")
        assert diag.ran
        assert not (diag.undefined or diag.unmet or diag.choice_overridden)

    def test_empty_log_did_not_run(self) -> None:
        assert not parse_diagnostics("").ran


class TestAssignedSymbols:
    def test_skips_comments_blanks_and_duplicates(self) -> None:
        frag = (
            "# comment\n\nCONFIG_A=y\n  CONFIG_B = 4\n"
            "# CONFIG_C is not set\nCONFIG_A=n\n"
        )
        assert assigned_symbols(frag) == ["A", "B"]

    def test_empty(self) -> None:
        assert assigned_symbols("") == []


class TestEnvironmentDependency:
    def test_devicetree_only(self) -> None:
        assert is_environment_dependency("DT_HAS_ZEPHYR_CDC_ACM_UART_ENABLED (=n)")

    def test_real_symbol(self) -> None:
        assert not is_environment_dependency("BT_OBSERVER (=n)")

    def test_mixed_is_not_environment(self) -> None:
        assert not is_environment_dependency("HAS_FOO (=n) && BT_OBSERVER (=n)")

    def test_no_symbols(self) -> None:
        assert not is_environment_dependency("")

    def test_fragment_did_its_share(self) -> None:
        # SPI_NOR: with FLASH=y set, only the devicetree node is missing.
        deps = "((FLASH && SOC_GR716A) || (DT_HAS_JEDEC_SPI_NOR_ENABLED && FLASH)) (=n)"
        assert is_environment_dependency(deps, {"FLASH"})
        assert not is_environment_dependency(deps, set())

    def test_self_conflict_not_exempt(self) -> None:
        assert not is_environment_dependency("(!FOO) (=n)", {"FOO"})

    def test_own_symbol_blocked_by_board(self) -> None:
        deps = "USBD_CDC_ACM_CLASS (=n)"
        assert is_environment_dependency(
            deps, {"USBD_CDC_ACM_CLASS"}, {"USBD_CDC_ACM_CLASS"}
        )
        assert not is_environment_dependency(deps, {"USBD_CDC_ACM_CLASS"})


class TestEnvironmentChain:
    def test_dependency_on_board_blocked_symbol_exempt(self) -> None:
        tree = KconfigDiagnostics(
            ran=True,
            unmet={
                "USBD_CDC_ACM_CLASS": "DT_HAS_ZEPHYR_CDC_ACM_UART_ENABLED (=n)",
                "CDC_ACM_SERIAL_INITIALIZE_AT_BOOT": "USBD_CDC_ACM_CLASS (=n)",
            },
        )
        frag = (
            "CONFIG_USBD_CDC_ACM_CLASS=y\nCONFIG_CDC_ACM_SERIAL_INITIALIZE_AT_BOOT=y\n"
        )
        assert judge(frag, tree) == []

    def test_dependency_on_really_unmet_symbol_fails(self) -> None:
        tree = KconfigDiagnostics(
            ran=True,
            unmet={
                "BT_MESH": "BT_OBSERVER (=n)",
                "BT_MESH_PROXY": "BT_MESH (=n)",
            },
        )
        frag = "CONFIG_BT_MESH=y\nCONFIG_BT_MESH_PROXY=y\n"
        assert judge(frag, tree) == [
            "CONFIG_BT_MESH: unmet dependency BT_OBSERVER (=n)",
            "CONFIG_BT_MESH_PROXY: unmet dependency BT_MESH (=n)",
        ]

    def test_chain_needs_fragment_share(self) -> None:
        # The blocked symbol was not set by the fragment: not its share.
        tree = KconfigDiagnostics(
            ran=True,
            unmet={"CDC_ACM_SERIAL_INITIALIZE_AT_BOOT": "USBD_CDC_ACM_CLASS (=n)"},
        )
        assert judge("CONFIG_CDC_ACM_SERIAL_INITIALIZE_AT_BOOT=y\n", tree) == [
            "CONFIG_CDC_ACM_SERIAL_INITIALIZE_AT_BOOT: unmet dependency "
            "USBD_CDC_ACM_CLASS (=n)"
        ]


class TestJudge:
    def test_valid_fragment(self) -> None:
        assert judge("CONFIG_SPI=y\n", parse_diagnostics(RAN)) == []

    def test_undefined_without_mcuboot(self) -> None:
        assert judge(
            "CONFIG_SPI=y\nCONFIG_SPI_DMA=y\n", parse_diagnostics(UNDEFINED_LOG)
        ) == ["CONFIG_SPI_DMA: undefined in Zephyr"]

    def test_mcuboot_symbol_judged_in_mcuboot_tree(self) -> None:
        app = KconfigDiagnostics(ran=True, undefined={"BOOT_SWAP_USING_MOVE"})
        mcuboot = KconfigDiagnostics(ran=True, undefined={"MCUBOOT_IMG_MANAGER"})
        frag = "CONFIG_MCUBOOT_IMG_MANAGER=y\nCONFIG_BOOT_SWAP_USING_MOVE=y\n"
        assert judge(frag, app, mcuboot) == []

    def test_undefined_in_both_trees(self) -> None:
        app = KconfigDiagnostics(ran=True, undefined={"PCD_APP"})
        mcuboot = KconfigDiagnostics(ran=True, undefined={"PCD_APP"})
        assert judge("CONFIG_PCD_APP=y\n", app, mcuboot) == [
            "CONFIG_PCD_APP: undefined in Zephyr or MCUboot"
        ]

    def test_unmet_dependency_fails(self) -> None:
        problems = judge("CONFIG_BT_MESH=y\n", parse_diagnostics(UNMET_LOG))
        assert problems == ["CONFIG_BT_MESH: unmet dependency BT_OBSERVER (=n)"]

    def test_environment_dependency_exempt(self) -> None:
        assert judge("CONFIG_USB_CDC_ACM=y\n", parse_diagnostics(ENV_DEP_LOG)) == []

    def test_warning_only_in_other_tree_ignored(self) -> None:
        # BOOTLOADER_MCUBOOT lives in the app tree; MCUboot's own build warns
        # about it, which must not count.
        app = KconfigDiagnostics(ran=True)
        mcuboot = KconfigDiagnostics(ran=True, unmet={"BOOTLOADER_MCUBOOT": "X (=n)"})
        assert judge("CONFIG_BOOTLOADER_MCUBOOT=y\n", app, mcuboot) == []

    def test_symbol_in_both_trees_valid_in_one(self) -> None:
        app = KconfigDiagnostics(
            ran=True, unmet={"UPDATEABLE_IMAGE_NUMBER": "IMG_MANAGER (=n)"}
        )
        mcuboot = KconfigDiagnostics(ran=True)
        assert judge("CONFIG_UPDATEABLE_IMAGE_NUMBER=2\n", app, mcuboot) == []

    def test_symbol_in_both_trees_invalid_in_both(self) -> None:
        app = KconfigDiagnostics(ran=True, unmet={"X": "IMG_MANAGER (=n)"})
        mcuboot = KconfigDiagnostics(ran=True, unmet={"X": "OTHER (=n)"})
        assert judge("CONFIG_X=2\n", app, mcuboot) == [
            "CONFIG_X: unmet dependency IMG_MANAGER (=n)"
        ]

    def test_not_configurable_in_home_tree(self) -> None:
        app = KconfigDiagnostics(ran=True, undefined={"BOOT_ENCRYPT_RSA"})
        mcuboot = parse_diagnostics(NOT_CONFIGURABLE_LOG)
        assert judge("CONFIG_BOOT_ENCRYPT_RSA=y\n", app, mcuboot) == [
            "CONFIG_BOOT_ENCRYPT_RSA: not user-configurable (no prompt)"
        ]

    def test_choice_overridden(self) -> None:
        assert judge(
            "CONFIG_MCUBOOT_IMG_MANAGER=y\n", parse_diagnostics(CHOICE_LOG)
        ) == ["CONFIG_MCUBOOT_IMG_MANAGER: choice overridden by no symbol"]

    def test_malformed_line_fails(self) -> None:
        problems = judge("CONFIG_A=y\n", parse_diagnostics(MALFORMED_LOG))
        assert problems and problems[0].startswith("malformed line")

    def test_symbol_set_n_with_unmet_dep_not_flagged_unless_reported(self) -> None:
        # Kconfig reports nothing for CONFIG_X=n that stays n.
        assert judge("CONFIG_FPU=n\n", parse_diagnostics(RAN)) == []


# --- evaluator integration -------------------------------------------------


def _kconfig_case(root: Path, *, mcuboot: bool = False, extra: str = "") -> Path:
    case = root / "zephyr" / "kconfig-901"
    (case / "checks").mkdir(parents=True)
    (case / "metadata.yaml").write_text(
        "id: kconfig-901\ncategory: kconfig\ndifficulty: easy\ntitle: t\n"
        "description: d\ntags: []\nplatform: native_sim\nsdk: zephyr\n"
        "estimated_tokens: 100\nsdk_version: 4.1.0\n"
        "kconfig_check:\n  board: nrf52840dk/nrf52840\n"
        f"  mcuboot: {'true' if mcuboot else 'false'}\n" + extra
    )
    return case


@pytest.fixture
def docker_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDEVAL_ENABLE_BUILD", "docker")


class TestKconfigGate:
    def test_build_disabled_skips(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.delenv("EMBEDEVAL_ENABLE_BUILD", raising=False)
        result = _run_compile_gate(_kconfig_case(tmp_path), "CONFIG_SPI=y\n", 60)
        assert result.passed
        assert result.details[0].actual.startswith("skipped")

    def test_valid_fragment_passes(self, tmp_path, monkeypatch, docker_mode) -> None:
        calls: list[str] = []

        def fake(workspace, board, app_dir, extra, timeout):
            calls.append(app_dir)
            assert (workspace / "prj.conf").read_text() == "CONFIG_SPI=y\n"
            assert board == "nrf52840dk/nrf52840"
            return RAN

        monkeypatch.setattr(evaluator, "_configure_fragment_docker", fake)
        result = _run_compile_gate(_kconfig_case(tmp_path), "CONFIG_SPI=y\n", 60)
        assert result.passed
        assert calls == ["/workspace"]  # no MCUboot configure unless asked
        assert result.details[0].check_name == "kconfig_fragment_valid"

    def test_undefined_symbol_fails(self, tmp_path, monkeypatch, docker_mode) -> None:
        monkeypatch.setattr(
            evaluator, "_configure_fragment_docker", lambda *a: UNDEFINED_LOG
        )
        result = _run_compile_gate(_kconfig_case(tmp_path), "CONFIG_SPI_DMA=y\n", 60)
        assert not result.passed
        assert "SPI_DMA" in (result.error or "")

    def test_mcuboot_tree_consulted(self, tmp_path, monkeypatch, docker_mode) -> None:
        def fake(workspace, board, app_dir, extra, timeout):
            if app_dir == "/workspace":
                return (
                    RAN + "warning: attempt to assign the value 'y' to the "
                    "undefined symbol BOOT_SWAP_USING_MOVE\n"
                )
            assert extra == ["-DEXTRA_CONF_FILE=/workspace/frag.conf"]
            return RAN

        monkeypatch.setattr(evaluator, "_configure_fragment_docker", fake)
        result = _run_compile_gate(
            _kconfig_case(tmp_path, mcuboot=True), "CONFIG_BOOT_SWAP_USING_MOVE=y\n", 60
        )
        assert result.passed

    def test_kconfig_never_ran_fails(self, tmp_path, monkeypatch, docker_mode) -> None:
        monkeypatch.setattr(
            evaluator, "_configure_fragment_docker", lambda *a: "docker: error"
        )
        result = _run_compile_gate(_kconfig_case(tmp_path), "CONFIG_SPI=y\n", 60)
        assert not result.passed
        assert "never ran" in (result.error or "")

    def test_timeout_fails(self, tmp_path, monkeypatch, docker_mode) -> None:
        def boom(*a):
            raise subprocess.TimeoutExpired(cmd="docker", timeout=1)

        monkeypatch.setattr(evaluator, "_configure_fragment_docker", boom)
        result = _run_compile_gate(_kconfig_case(tmp_path), "CONFIG_SPI=y\n", 1)
        assert not result.passed
        assert "timed out" in (result.error or "")

    def test_l1_skip_still_wins(self, tmp_path, monkeypatch, docker_mode) -> None:
        def fail(*a):
            raise AssertionError("must not configure an l1_skip case")

        monkeypatch.setattr(evaluator, "_configure_fragment_docker", fail)
        case = _kconfig_case(tmp_path, extra="l1_skip: true\n")
        assert _run_compile_gate(case, "CONFIG_SPI=y\n", 60).passed


class TestKconfigRuntimeAndLevel:
    def test_runtime_skips_fragment(self, tmp_path: Path) -> None:
        result = _run_runtime(_kconfig_case(tmp_path), "", 10)
        assert result.passed
        assert "configuration fragment" in result.details[0].actual

    def test_level_is_compile_only(self, tmp_path: Path) -> None:
        assert classify_case(_kconfig_case(tmp_path)) is VerificationLevel.COMPILE_ONLY

    def test_level_with_l1_skip(self, tmp_path: Path) -> None:
        case = _kconfig_case(tmp_path, extra="l1_skip: true\n")
        assert classify_case(case) is VerificationLevel.L1_SKIPPED

    def test_level_even_with_cmakelists(self, tmp_path: Path) -> None:
        case = _kconfig_case(tmp_path)
        (case / "CMakeLists.txt").write_text("project(x)\n")
        assert classify_case(case) is VerificationLevel.COMPILE_ONLY

    def test_evaluate_fails_at_l1(self, tmp_path, monkeypatch, docker_mode) -> None:
        monkeypatch.setattr(
            evaluator, "_configure_fragment_docker", lambda *a: UNDEFINED_LOG
        )
        result = evaluate(_kconfig_case(tmp_path), "CONFIG_SPI_DMA=y\n")
        assert result.failed_at_layer == 1
        assert result.verification_level is VerificationLevel.COMPILE_ONLY
