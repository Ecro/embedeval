"""Behavioral checks for ota-rauc-002 (A/B rootfs bundle + install-check hook).

RAUC manifest semantics (RAUC reference, "Manifest"):
  - ``[image.<slot-class>]`` names the image RAUC installs into the inactive
    slot of that class; an A/B bundle carries ONE rootfs image.
  - ``[image.<slot-class>.<variant>]`` is a board-variant override, so
    ``[image.rootfs.0]`` / ``[image.rootfs.1]`` would be read as variants
    "0"/"1", not as slots (slot indices belong to system.conf).
  - ``[hooks] filename=`` only names the hook script; global hooks run only
    when listed in ``hooks=`` (``install-check``).
  - RAUC 1.7 bundle formats: ``plain`` and ``verity`` (``crypt`` is 1.8+).
"""

import re

from embedeval.check_utils import (
    rauc_image_slots,
    rauc_manifest_section_has,
)
from embedeval.models import CheckDetail

_ALLOWED_BUNDLE_FORMATS = {"plain", "verity"}
_SLOT_INDEX_RE = re.compile(r"^rootfs\.\d+$")


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    # 1. One default [image.rootfs] section.
    slots = rauc_image_slots(generated_code)
    rootfs_default = [s for s in slots if s == "rootfs"]
    details.append(
        CheckDetail(
            check_name="rootfs_image_section_declared",
            passed=len(rootfs_default) == 1,
            expected="exactly one [image.rootfs] section",
            actual=f"image sections={slots}",
            check_type="constraint",
        )
    )

    # 2. No per-slot-index image sections (they are variant names in a manifest).
    indexed = [s for s in slots if _SLOT_INDEX_RE.match(s)]
    details.append(
        CheckDetail(
            check_name="no_slot_index_image_sections",
            passed=not indexed,
            expected="no [image.rootfs.<N>] sections (slot indices live in system.conf)",
            actual="clean" if not indexed else f"slot-index sections read as variants: {indexed}",
            check_type="constraint",
        )
    )

    # 3. The rootfs image has filename / sha256 / size.
    for key in ("filename", "sha256", "size"):
        val = rauc_manifest_section_has(generated_code, "image.rootfs", key)
        details.append(
            CheckDetail(
                check_name=f"rootfs_image_has_{key}",
                passed=bool(val),
                expected=f"[image.rootfs] {key}=",
                actual=f"{val!r}" if val else "missing",
                check_type="constraint",
            )
        )

    # 4. [hooks] names the hook script ...
    hook_fn = rauc_manifest_section_has(generated_code, "hooks", "filename")
    details.append(
        CheckDetail(
            check_name="hooks_has_filename",
            passed=bool(hook_fn),
            expected="[hooks] filename=<hook-script>",
            actual=f"{hook_fn!r}" if hook_fn else "missing",
            check_type="constraint",
        )
    )

    # 5. ... and enables the global install-check hook.
    hooks_val = rauc_manifest_section_has(generated_code, "hooks", "hooks") or ""
    enabled = [h for h in re.split(r"[;\s]+", hooks_val) if h]
    details.append(
        CheckDetail(
            check_name="install_check_hook_enabled",
            passed="install-check" in enabled,
            expected="[hooks] hooks=install-check (filename= alone runs no hook)",
            actual=f"hooks={hooks_val!r}" if hooks_val else "hooks= missing",
            check_type="constraint",
        )
    )

    # 6. Update compatible set.
    compatible = rauc_manifest_section_has(generated_code, "update", "compatible")
    details.append(
        CheckDetail(
            check_name="update_has_compatible",
            passed=bool(compatible),
            expected="[update] compatible=<vendor,product>",
            actual=f"{compatible!r}" if compatible else "missing",
            check_type="constraint",
        )
    )

    # 7. [bundle] format valid for RAUC 1.7.
    fmt = rauc_manifest_section_has(generated_code, "bundle", "format")
    details.append(
        CheckDetail(
            check_name="bundle_format_valid",
            passed=bool(fmt) and fmt in _ALLOWED_BUNDLE_FORMATS,
            expected=f"format in {sorted(_ALLOWED_BUNDLE_FORMATS)} (RAUC 1.7)",
            actual=f"{fmt!r}",
            check_type="constraint",
        )
    )

    # 8. No hallucinated ``inplace=`` directive (RAUC has no such image key).
    has_inplace = bool(
        re.search(r"^\s*inplace\s*=", generated_code, re.MULTILINE | re.IGNORECASE)
    )
    details.append(
        CheckDetail(
            check_name="no_inplace_directive",
            passed=not has_inplace,
            expected="no inplace= directive",
            actual="detected" if has_inplace else "clean",
            check_type="constraint",
        )
    )

    return details
