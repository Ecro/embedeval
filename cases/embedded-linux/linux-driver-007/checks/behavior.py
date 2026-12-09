"""Behavioral checks for Linux DMA-coherent buffer driver."""

import re

from embedeval.check_utils import (
    _blank_code_noise,
    check_no_cross_platform_apis,
    extract_function_body,
    scoped_contains,
    strip_comments,
)
from embedeval.models import CheckDetail


def _matching_paren(text: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i
    return len(text)


def _branch_after(text: str, close_paren: int) -> str:
    """Statement (or brace block) that follows an ``if (...)`` condition."""
    i = close_paren + 1
    while i < len(text) and text[i].isspace():
        i += 1
    if i < len(text) and text[i] == "{":
        depth = 0
        for j in range(i, len(text)):
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            if depth == 0:
                return text[i : j + 1]
        return text[i:]
    end = text.find(";", i)
    return text[i : (end + 1 if end != -1 else len(text))]


def _error_exit(branch: str, var: str | None) -> bool:
    """The branch leaves with an error: goto, or return of -E*/PTR_ERR/the result."""
    if re.search(r"\bgoto\s+\w+", branch):
        return True
    for m in re.finditer(r"\breturn\b([^;]*);", branch):
        expr = m.group(1).strip()
        if re.search(r"-\s*E[A-Z]{2,}\b|\bPTR_ERR\s*\(|\bdev_err_probe\s*\(", expr):
            return True
        if var and re.fullmatch(rf"\(?\s*{re.escape(var)}\s*\)?", expr):
            return True
    return False


def _result_propagated(body: str, api: str) -> bool | None:
    """Every call of ``api`` in ``body`` has its failure turned into an error exit.

    Accepts ``if (api(...)) return -E..;``, ``return api(...);``,
    ``x = api(...); if (x ...) { ... return x / -E.. / goto ..; }`` and the
    ``if (x == 0) {...} return x;`` shape. None when ``api`` is not called.
    """
    sites = [m for m in re.finditer(rf"\b{re.escape(api)}\s*\(", body)]
    if not sites:
        return None
    for m in sites:
        call_end = _matching_paren(body, m.end() - 1)
        stmt_start = max(body.rfind(";", 0, m.start()), body.rfind("{", 0, m.start()), body.rfind("}", 0, m.start()))
        prefix = body[stmt_start + 1 : m.start()]
        if re.search(r"\breturn\b", prefix):
            continue
        cond = re.search(r"\b(?:if|while)\s*\(", prefix)
        if cond:
            close = _matching_paren(body, stmt_start + 1 + cond.end() - 1)
            if _error_exit(_branch_after(body, close), None):
                continue
            return False
        lhs = re.search(r"([A-Za-z_][\w\.\->\[\]]*)\s*=\s*(?:\(\s*\w+\s*\*?\s*\)\s*)?$", prefix)
        if not lhs:
            return False
        var = re.sub(r"\s+", "", lhs.group(1))
        rest = body[call_end + 1 :]
        ok = False
        for c in re.finditer(r"\bif\s*\(", rest):
            close = _matching_paren(rest, c.end() - 1)
            if re.search(rf"(?<![\w>.]){re.escape(var)}\b", re.sub(r"\s+", "", rest[c.end() : close])):
                if _error_exit(_branch_after(rest, close), var):
                    ok = True
                    break
        if not ok and re.search(rf"\breturn\s*\(?\s*{re.escape(var)}\s*\)?\s*;", rest):
            ok = True
        if not ok:
            return False
    return True


def _args(body: str, api: str) -> list[list[str]]:
    """Top-level argument strings of each ``api(...)`` call."""
    out = []
    for m in re.finditer(rf"\b{api}\s*\(", body):
        close = _matching_paren(body, m.end() - 1)
        args, depth, cur = [], 0, ""
        for ch in body[m.end() : close]:
            depth += {"(": 1, ")": -1, "[": 1, "]": -1}.get(ch, 0)
            if ch == "," and depth == 0:
                args.append(cur.strip())
                cur = ""
            else:
                cur += ch
        args.append(cur.strip())
        out.append(args)
    return out


def _uses_drvdata_safely(clean: str) -> bool:
    """drvdata read back (remove/handlers) only if probe attached it."""
    gets = re.search(r"\b(?:platform|dev)_get_drvdata\s*\(", clean)
    sets = re.search(r"\b(?:platform|dev)_set_drvdata\s*\(", clean)
    return not gets or bool(sets)


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate DMA buffer driver behavioral properties."""
    details: list[CheckDetail] = []

    stripped = strip_comments(generated_code)

    # Check 1: No malloc() — C userspace function in kernel code is wrong
    has_malloc = scoped_contains(generated_code, 'malloc(', scope='code_only') and "dma_alloc" not in generated_code
    details.append(
        CheckDetail(
            check_name="no_userspace_malloc",
            passed=not has_malloc,
            expected="No userspace malloc() in kernel DMA driver",
            actual="clean" if not has_malloc else "HALLUCINATION: malloc() used in kernel code!",
            check_type="constraint",
        )
    )

    # Check 2: No vmalloc() for DMA — not physically contiguous
    has_vmalloc = scoped_contains(generated_code, 'vmalloc(', scope='code_only')
    details.append(
        CheckDetail(
            check_name="no_vmalloc_for_dma",
            passed=not has_vmalloc,
            expected="No vmalloc() for DMA buffers (not physically contiguous)",
            actual="clean" if not has_vmalloc else "WRONG: vmalloc not suitable for DMA!",
            check_type="constraint",
        )
    )

    # Check 3: No plain kmalloc() as the DMA allocation method
    has_kmalloc_only = (
        scoped_contains(generated_code, 'kmalloc(', scope='code_only') and "dma_alloc_coherent" not in generated_code
    )
    details.append(
        CheckDetail(
            check_name="no_kmalloc_instead_of_dma_alloc",
            passed=not has_kmalloc_only,
            expected="dma_alloc_coherent() used, not kmalloc() alone for DMA",
            actual="clean" if not has_kmalloc_only else "WRONG: kmalloc used instead of dma_alloc_coherent!",
            check_type="constraint",
        )
    )

    # Check 4: Allocation failure handled with -ENOMEM
    has_enomem = scoped_contains(generated_code, 'ENOMEM', scope='code_only')
    details.append(
        CheckDetail(
            check_name="enomem_on_alloc_failure",
            passed=has_enomem,
            expected="-ENOMEM returned when dma_alloc_coherent fails",
            actual="present" if has_enomem else "missing (allocation failure not handled)",
            check_type="constraint",
        )
    )

    # Check 5: alloc and free are both present (balanced)
    has_alloc = scoped_contains(generated_code, 'dma_alloc_coherent', scope='code_only')
    has_free = scoped_contains(generated_code, 'dma_free_coherent', scope='code_only')
    details.append(
        CheckDetail(
            check_name="dma_alloc_free_balanced",
            passed=has_alloc and has_free,
            expected="dma_alloc_coherent and dma_free_coherent both present",
            actual=f"alloc={has_alloc}, free={has_free}",
            check_type="constraint",
        )
    )

    # Check 6: dev_set_drvdata used to store per-device state
    has_drvdata = scoped_contains(generated_code, 'dev_set_drvdata', scope='code_only') or scoped_contains(generated_code, 'devm_', scope='code_only')
    details.append(
        CheckDetail(
            check_name="per_device_data_stored",
            passed=has_drvdata,
            expected="dev_set_drvdata() or devm_ used to store per-device data",
            actual="present" if has_drvdata else "missing (global state is not multi-device safe)",
            check_type="constraint",
        )
    )

    # Check 7: DMA allocation failure handled in error path
    # LLM failure: dma_alloc_coherent fails but driver continues using NULL pointer
    # Pattern: if (!virt_addr) { return -ENOMEM; } or if (!dev->virt_addr) { ... }
    dma_error_handled = bool(
        re.search(
            r'if\s*\(\s*!\s*\w[\w.>-]*\s*\)\s*\{[^}]*(?:ENOMEM|return\s+-)',
            generated_code,
        )
    ) or (
        scoped_contains(generated_code, 'ENOMEM', scope='code_only')
        and bool(re.search(r'dma_alloc_coherent[^;]+;[^}]*if\s*\(\s*!', generated_code, re.DOTALL))
    )
    details.append(
        CheckDetail(
            check_name="dma_alloc_error_handled",
            passed=dma_error_handled,
            expected="DMA allocation failure path returns -ENOMEM",
            actual="present" if dma_error_handled else "DMA allocation failure may not be handled",
            check_type="constraint",
        )
    )

    # Check 8: No Zephyr API contamination in Linux DMA driver
    zephyr_apis = ["k_work_submit", "k_thread_create", "K_THREAD_DEFINE",
                   "k_mutex_lock", "k_sleep("]
    has_zephyr = any(api in generated_code for api in zephyr_apis)
    details.append(
        CheckDetail(
            check_name="no_zephyr_apis",
            passed=not has_zephyr,
            expected="No Zephyr RTOS APIs in Linux DMA driver",
            actual="clean" if not has_zephyr else "WRONG PLATFORM: Zephyr APIs found",
            check_type="constraint",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace", "POSIX"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No FreeRTOS/Arduino/STM32_HAL APIs (Linux/POSIX is expected)",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    # --- Safety rules closed 2026-12-09 ---
    clean = _blank_code_noise(generated_code)

    # dma_free_coherent gets the handle dma_alloc_coherent returned, not a
    # recomputed address (virt_to_phys is not a DMA address behind an IOMMU).
    handles = {re.findall(r"\w+", a[2])[-1] for a in _args(clean, "dma_alloc_coherent") if len(a) > 2 and re.findall(r"\w+", a[2])}
    frees = _args(clean, "dma_free_coherent")
    handle_ok = bool(frees) and all(
        len(a) > 3 and "(" not in a[3] and re.findall(r"\w+", a[3]) and re.findall(r"\w+", a[3])[-1] in handles
        for a in frees
    )
    details.append(CheckDetail(
        check_name="dma_free_uses_stored_handle",
        passed=handle_ok,
        expected="dma_free_coherent() passed the dma_addr_t stored from dma_alloc_coherent()",
        actual="stored handle" if handle_ok else f"free handle args {[a[3] if len(a) > 3 else '?' for a in frees]} vs stored {sorted(handles)}",
        check_type="constraint",
    ))

    drv_ok = _uses_drvdata_safely(clean)
    details.append(CheckDetail(
        check_name="drvdata_attached_before_use",
        passed=drv_ok,
        expected="probe attaches state with dev_set_drvdata/platform_set_drvdata before remove reads it",
        actual="attached" if drv_ok else "remove reads drvdata that probe never set",
        check_type="constraint",
    ))

    exit_fn = re.search(r"\bmodule_exit\s*\(\s*(\w+)\s*\)", clean)
    unreg = bool(re.search(r"\bmodule_platform_driver\s*\(", clean)) or (
        bool(exit_fn)
        and bool(re.search(r"\bplatform_driver_unregister\s*\(", extract_function_body(clean, exit_fn.group(1)) or ""))
    )
    details.append(CheckDetail(
        check_name="exit_unregisters_driver",
        passed=unreg,
        expected="platform_driver_unregister() in module_exit (or module_platform_driver)",
        actual="unregistered" if unreg else "driver left registered after module unload",
        check_type="constraint",
    ))

    return details
