# -*- coding: utf-8 -*-
"""verify_gates.py — per-AC verification gates (pytest-subset mode).

每条 AC 跑一个聚焦 pytest 子集，报告真实 pytest summary 行；exit 0 仅当全过。
GATES 按本单验收标准逐字填。
AC1 的覆盖率 ≥80% 由 --cov 单独复核（见 verification_log.md）。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

REPO_ROOT = str(Path(__file__).resolve().parent)
PY = sys.executable
GATES = [
    ("AC1a six endpoints, success and failure test cases each",
     ["tests/test_contacts_crud.py", "tests/test_wechat_binding.py"]),
    ("AC2 same unionid to a second contact returns 409, first binding "
     "unchanged (test assertion)",
     ["tests/test_wechat_binding.py::test_duplicate_bind_409_and_first_binding_unchanged"]),
    ("AC3 after unbinding wechat_bind_status=revoked and unionid cleared, "
     "same unionid re-bindable (test assertion)",
     ["tests/test_wechat_binding.py::test_unbind_revokes_clears_and_unionid_rebindable",
      "tests/test_wechat_binding.py::test_unbind_originals_survive_only_in_change_history"]),
    ("AC4 PATCH with wechat_unionid returns 422 (test assertion)",
     ["tests/test_contacts_crud.py::test_patch_wechat_unionid_422_crm_immutable_field",
      "tests/test_contacts_crud.py::test_patch_wechat_openid_and_bind_status_422_individually_and_combined"]),
]


def main() -> None:
    ok_all = True
    for name, targets in GATES:
        nodeids = [t if "::" in t else f"{t}" for t in targets]
        r = subprocess.run([PY, "-m", "pytest", "-q", "--tb=short", *nodeids],
                           capture_output=True, text=True, cwd=REPO_ROOT)
        lines = (r.stdout or "").strip().splitlines()
        summary = lines[-1] if lines else "(no output)"
        ok = r.returncode == 0
        ok_all = ok_all and ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name}\n       {summary}")
    print("=" * 60)
    print("ALL GATES:", "PASS" if ok_all else "FAIL")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
