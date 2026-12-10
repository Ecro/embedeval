"""Behavioral checks for Yocto recipe with DEPENDS and RDEPENDS."""

import re

from embedeval.models import CheckDetail
from embedeval.check_utils import scoped_contains

_ASSIGN_OPS = r"(?:\?\?=|\?=|\+=|=\+|\.=|=\.|:=|=)"


def _depends_values(code: str) -> list[str]:
    """Values assigned to DEPENDS (incl. :append/:prepend), continuations folded."""
    text = re.sub(r"\\\n", " ", code)
    return re.findall(
        rf'^\s*DEPENDS(?::append|:prepend|:remove)?\s*{_ASSIGN_OPS}\s*"([^"]*)"',
        text,
        re.MULTILINE,
    )


def _libs_after_sources(code: str) -> bool:
    """In each ${CC} line of do_compile, -lssl/-lcrypto follow the C sources.

    Poky's TARGET_LDFLAGS carry -Wl,--as-needed, so a library named before the
    object that needs it is dropped and the link fails with undefined
    references. Lines without -l flags (Makefile, pkg-config) are not judged.
    """
    text = re.sub(r"\\\n", " ", code)
    m = re.search(r"^\s*do_compile\s*\(\s*\)\s*\{(.*?)^\}", text, re.MULTILINE | re.DOTALL)
    if not m:
        return True
    for line in m.group(1).splitlines():
        if "${CC}" not in line:
            continue
        libs = [x.start() for x in re.finditer(r"(?<!\S)-l(?:ssl|crypto)\b", line)]
        srcs = [x.end() for x in re.finditer(r"\S+\.c\b", line)]
        if libs and srcs and min(libs) < max(srcs):
            return False
    return True


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate dependency BitBake recipe behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: RDEPENDS uses :${PN} suffix (new Yocto override syntax)
    # (LLM failure: writing RDEPENDS = "..." without :${PN} — silently ignored)
    has_rdepends_pn = scoped_contains(generated_code, 'RDEPENDS:${PN}', scope='raw')
    details.append(
        CheckDetail(
            check_name="rdepends_has_pn_suffix",
            passed=has_rdepends_pn,
            expected="RDEPENDS:${PN} with package name override suffix",
            actual="present" if has_rdepends_pn else "MISSING :${PN} (RDEPENDS ignored!)",
            check_type="constraint",
        )
    )

    # Check 2: DEPENDS is separate from RDEPENDS (not confused)
    # (LLM failure: putting runtime deps in DEPENDS and vice versa)
    has_depends = scoped_contains(generated_code, 'DEPENDS', scope='raw')
    has_rdepends = scoped_contains(generated_code, 'RDEPENDS', scope='raw')
    details.append(
        CheckDetail(
            check_name="both_depends_and_rdepends_present",
            passed=has_depends and has_rdepends,
            expected="Both DEPENDS (build-time) and RDEPENDS (runtime) defined",
            actual=f"DEPENDS={has_depends}, RDEPENDS={has_rdepends}",
            check_type="constraint",
        )
    )

    # Check 2b: DEPENDS names recipes. libssl/libcrypto are packages split out
    # of the openssl recipe (PACKAGES =+ "libcrypto libssl ..."); nothing
    # PROVIDES them, so bitbake stops with "Nothing PROVIDES 'libssl'".
    bad = sorted({
        tok for val in _depends_values(generated_code) for tok in val.split()
        if re.fullmatch(r"lib(?:ssl|crypto)\d*", tok)
    })
    details.append(
        CheckDetail(
            check_name="depends_names_recipes_not_packages",
            passed=not bad,
            expected="DEPENDS lists recipes (openssl), not the packages it produces (libssl/libcrypto)",
            actual="ok" if not bad else f"package name(s) in DEPENDS: {bad} (Nothing PROVIDES)",
            check_type="constraint",
        )
    )

    # Check 2c: link order — libraries after the sources (--as-needed)
    order_ok = _libs_after_sources(generated_code)
    details.append(
        CheckDetail(
            check_name="libs_linked_after_sources",
            passed=order_ok,
            expected="-lssl -lcrypto after the source file in the ${CC} line (LDFLAGS has --as-needed)",
            actual="ok" if order_ok else "libraries precede the source; --as-needed drops them (undefined references)",
            check_type="constraint",
        )
    )

    # Check 3: LIC_FILES_CHKSUM has md5 or sha256 hash
    has_hash = scoped_contains(generated_code, 'md5=', scope='raw') or scoped_contains(generated_code, 'sha256=', scope='raw')
    details.append(
        CheckDetail(
            check_name="lic_chksum_has_hash",
            passed=has_hash,
            expected="LIC_FILES_CHKSUM contains md5= or sha256=",
            actual="present" if has_hash else "missing (will fail parse)",
            check_type="constraint",
        )
    )

    # Check 4: do_compile uses ${CC} for cross-compilation
    # (LLM failure: hardcoding gcc instead of ${CC})
    has_cc_var = scoped_contains(generated_code, '${CC}', scope='raw')
    details.append(
        CheckDetail(
            check_name="uses_cc_variable",
            passed=has_cc_var,
            expected="${CC} used for cross-compilation",
            actual="present" if has_cc_var else "missing (native gcc?)",
            check_type="constraint",
        )
    )

    # Check 5: do_install uses ${D} prefix
    has_d_prefix = scoped_contains(generated_code, '${D}', scope='raw')
    details.append(
        CheckDetail(
            check_name="install_uses_d_prefix",
            passed=has_d_prefix,
            expected="${D} used in do_install (staging directory)",
            actual="present" if has_d_prefix else "MISSING (wrong install path!)",
            check_type="constraint",
        )
    )

    # Check 6: Uses ${bindir} not hardcoded /usr/bin
    has_bindir = scoped_contains(generated_code, '${bindir}', scope='raw')
    has_hardcoded = scoped_contains(generated_code, '/usr/bin', scope='raw')
    details.append(
        CheckDetail(
            check_name="uses_bindir_variable",
            passed=has_bindir and not has_hardcoded,
            expected="${bindir} used (not hardcoded /usr/bin)",
            actual=f"bindir={has_bindir}, hardcoded={has_hardcoded}",
            check_type="constraint",
        )
    )

    # Check 7: SPDX license format — no non-SPDX names
    # (LLM failure: "GPLv2" instead of "GPL-2.0-only")
    non_spdx_patterns = [
        r'\bGPLv2\b', r'\bGPLv3\b', r'\bLGPLv2\b', r'\bLGPLv2\.1\b',
        r'\bLGPLv3\b', r'"GPL-2\.0"[^-]', r'"GPL-3\.0"[^-]',
    ]
    has_non_spdx = any(re.search(p, generated_code) for p in non_spdx_patterns)
    details.append(
        CheckDetail(
            check_name="spdx_license_format",
            passed=not has_non_spdx,
            expected="SPDX license identifiers used (e.g. GPL-2.0-only, not GPLv2)",
            actual="correct SPDX format" if not has_non_spdx else "NON-SPDX license name found",
            check_type="constraint",
        )
    )

    # Check 8: Override syntax uses ':' not '_' (Yocto 4.0+ requirement)
    # (LLM failure: RDEPENDS_${PN} — deprecated since Yocto Honister)
    deprecated_override = re.search(
        r'\b(RDEPENDS|SYSTEMD_SERVICE|SYSTEMD_AUTO_ENABLE|FILES|PACKAGES)_\$\{PN\}',
        generated_code,
    )
    details.append(
        CheckDetail(
            check_name="colon_override_syntax",
            passed=deprecated_override is None,
            expected="Override syntax uses ':' operator (e.g. RDEPENDS:${PN}, not RDEPENDS_${PN})",
            actual="correct" if deprecated_override is None else f"DEPRECATED '_' override: {deprecated_override.group(0)}",
            check_type="constraint",
        )
    )

    # Check 9: No hardcoded /usr/lib (use ${libdir})
    has_hardcoded_lib = bool(re.search(r'(?<!\$\{D\})/usr/lib\b', generated_code))
    details.append(
        CheckDetail(
            check_name="no_hardcoded_libdir",
            passed=not has_hardcoded_lib,
            expected="${libdir} used (not hardcoded /usr/lib)",
            actual="correct" if not has_hardcoded_lib else "hardcoded /usr/lib found (use ${libdir})",
            check_type="constraint",
        )
    )

    # Check 10: SRC_URI git:// entries have SRCREV
    has_git = scoped_contains(generated_code, 'git://', scope='raw')
    has_srcrev = scoped_contains(generated_code, 'SRCREV', scope='raw')
    srcrev_ok = (not has_git) or has_srcrev
    details.append(
        CheckDetail(
            check_name="git_src_uri_has_srcrev",
            passed=srcrev_ok,
            expected="SRCREV defined when SRC_URI uses git://",
            actual="ok" if srcrev_ok else "MISSING SRCREV for git://",
            check_type="constraint",
        )
    )

    return details
