"""Negative tests for ota-rauc-002 (A/B slot + hook)."""

import re


def _drop_hooks_section(code: str) -> str:
    return re.sub(
        r"\[hooks\][\s\S]*?(?=\n\s*\[|\Z)",
        "",
        code,
        count=1,
    )


def _drop_hooks_filename(code: str) -> str:
    """Keep [hooks] header but drop its filename."""
    return re.sub(
        r"(\[hooks\]\s*\n)filename=.*\n",
        r"\1",
        code,
    )


def _strip_key_from_section(code: str, section: str, key: str) -> str:
    """Drop a given ``key=...`` line from the bounded section body.

    Order-independent: finds the section header, walks to the next
    ``\\n[`` or end-of-string, removes the key line from within that
    window. Needed so mutations work when an LLM reorders directives
    within a section (CLAUDE.md 2026-04-19).
    """
    m = re.search(rf"\[{re.escape(section)}\]", code)
    if not m:
        return code
    # Next header boundary OR end-of-string.
    tail = code[m.end() :]
    nh = re.search(r"\n\s*\[", tail)
    rel_end = nh.start() if nh else len(tail)
    body = tail[:rel_end]
    # Allow missing trailing newline when the key is the last line in the
    # section body (which happens when we bound at ``\n[nextheader]`` —
    # the preceding ``\n`` is absorbed into the bound).
    stripped = re.sub(
        rf"^\s*{re.escape(key)}=[^\n]*(?:\n|$)",
        "",
        body,
        flags=re.MULTILINE,
    )
    return code[: m.end()] + stripped + tail[rel_end:]


def _drop_sha256(code: str) -> str:
    return _strip_key_from_section(code, "image.rootfs", "sha256")


def _drop_size(code: str) -> str:
    return _strip_key_from_section(code, "image.rootfs", "size")


def _per_slot_index_sections(code: str) -> str:
    """Split the image into [image.rootfs.0] / [image.rootfs.1] — the old
    (wrong) model: in a manifest those suffixes are variant names."""
    m = re.search(r"\[image\.rootfs\]([\s\S]*?)(?=\n\s*\[|\Z)", code)
    if not m:
        return code
    body = m.group(1)
    return code.replace(
        m.group(0), "[image.rootfs.0]" + body + "\n[image.rootfs.1]" + body, 1
    )


def _drop_hooks_enable(code: str) -> str:
    """Keep [hooks] filename= but drop hooks=install-check: no hook runs."""
    return _strip_key_from_section(code, "hooks", "hooks")


def _add_inplace_directive(code: str) -> str:
    """Inject ``inplace=true`` into the image section — hallucinated option."""
    return code.replace("[image.rootfs]", "[image.rootfs]\ninplace=true")


def _crypt_format(code: str) -> str:
    return code.replace("format=plain", "format=crypt")


def _drop_bundle_format(code: str) -> str:
    return re.sub(r"^\s*format=.*\n", "", code, count=1, flags=re.MULTILINE)


def _drop_update_compatible(code: str) -> str:
    return re.sub(r"^\s*compatible=.*\n", "", code, count=1, flags=re.MULTILINE)


NEGATIVES = [
    {
        "name": "per_slot_index_sections",
        "description": "Declare [image.rootfs.0] and [image.rootfs.1] instead of one [image.rootfs]. In a manifest the suffix is a variant name; no default image exists for the rootfs class.",
        "mutation": _per_slot_index_sections,
        "must_fail": ["rootfs_image_section_declared", "no_slot_index_image_sections"],
        "factor_id": "F6.1",
    },
    {
        "name": "drop_hooks_section",
        "description": "Remove [hooks] section. Install-check script never runs.",
        "mutation": _drop_hooks_section,
        "must_fail": ["hooks_has_filename", "install_check_hook_enabled", "hooks_section_header"],
        "factor_id": "E7.1",
    },
    {
        "name": "drop_hooks_filename",
        "description": "Keep [hooks] header but remove its filename=. RAUC has no hook script.",
        "mutation": _drop_hooks_filename,
        "must_fail": ["hooks_has_filename"],
        "factor_id": "F6.2",
    },
    {
        "name": "hooks_not_enabled",
        "description": "[hooks] names the script but omits hooks=install-check — the install-check hook never runs.",
        "mutation": _drop_hooks_enable,
        "must_fail": ["install_check_hook_enabled"],
        "factor_id": "E7.1",
    },
    {
        "name": "drop_sha256",
        "description": "Remove sha256 from the rootfs image. Writing the slot skips integrity verification.",
        "mutation": _drop_sha256,
        "must_fail": ["rootfs_image_has_sha256"],
        "factor_id": "E7.1",
    },
    {
        "name": "drop_size",
        "description": "Remove size= from the rootfs image.",
        "mutation": _drop_size,
        "must_fail": ["rootfs_image_has_size"],
        "factor_id": "F6.2",
    },
    {
        "name": "flatten_image_prefix",
        "description": "Rename [image.rootfs] → [rootfs] (drops image. prefix). RAUC no longer sees an image.",
        "mutation": lambda code: code.replace("[image.rootfs]", "[rootfs]"),
        "must_fail": ["rootfs_image_section_declared"],
        "factor_id": "F6.1",
    },
    {
        "name": "add_inplace_directive",
        "description": "Inject ``inplace=true`` into the image section. Hallucinated option.",
        "mutation": _add_inplace_directive,
        "must_fail": ["no_inplace_directive"],
        "factor_id": "F1.1",
    },
    {
        "name": "crypt_format_on_rauc_1_7",
        "description": "format=crypt — encrypted bundles arrived in RAUC 1.8; the 1.7 target rejects the bundle.",
        "mutation": _crypt_format,
        "must_fail": ["bundle_format_valid"],
        "factor_id": "F6.1",
    },
    {
        "name": "drop_bundle_format",
        "description": "Remove format= from [bundle].",
        "mutation": _drop_bundle_format,
        "must_fail": ["bundle_format_valid", "format_directive_present"],
        "factor_id": "F6.1",
    },
    {
        "name": "drop_update_compatible",
        "description": "Remove compatible= from [update]. RAUC refuses to install with no device pin.",
        "mutation": _drop_update_compatible,
        "must_fail": ["update_has_compatible", "compatible_directive_present"],
        "factor_id": "E6.1",
    },
]
