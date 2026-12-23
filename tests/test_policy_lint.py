from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

from ai_memory_hub.config import Settings
from ai_memory_hub.mcp.server import create_server
from ai_memory_hub.models.records import ValidationError
from ai_memory_hub.policy_lint import PolicyLinter
from ai_memory_hub.service import MemoryService


def _write_record(
    vault: Path,
    rel_path: str,
    *,
    record_id: str,
    record_type: str = "semantic",
    title: str = "Test Record",
    body: str = "Evidence at src/ai_memory_hub/service.py:12.",
    extra_meta: dict | None = None,
) -> Path:
    meta = {
        "id": record_id,
        "type": record_type,
        "created": "2026-08-10",
        "updated": "2026-08-10",
        "source_type": "document",
        "source_agent": "pytest",
        "source_reference": "src/ai_memory_hub/service.py:12",
        "author": "pytest",
        "confidence": 1.0,
        "verification_status": "verified",
        "project": "Hermes",
        "tags": ["test"],
    }
    if record_type == "semantic":
        meta["knowledge_type"] = "verified_fact"
    if extra_meta:
        meta.update(extra_meta)
    import yaml

    header = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).strip()
    target = vault / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"---\n{header}\n---\n\n# {title}\n\n{body}\n", encoding="utf-8")
    return target


def _write_hermes_fixtures(tmp_path: Path) -> tuple[Path, Path]:
    rules = tmp_path / "RULES.md"
    rules.write_text(
        "# Hermes Global Governance\n\n"
        "QuantumEdge is the deterministic data, risk, execution, session, ownership, and protection layer.\n"
        "Hermes must not edit source, self-patch, rewrite governance, or perform exchange mutation.\n"
        "Respect pair ownership, execution leases, and transaction ownership.\n",
        encoding="utf-8",
    )
    policy = tmp_path / "execution_policy.yaml"
    policy.write_text(
        "execution:\n"
        "  environment: BINGX_DEMO\n"
        "  approval_mode: AUTO_SUPERVISED\n"
        "  execution_backend_enabled: true\n"
        "  supervised_execution_enabled: true\n"
        "  auto_supervised_enabled: true\n"
        "  autonomous_execution_enabled: false\n"
        "  hard_risk_post_fill_close_enabled: true\n"
        "  # BINGX_LIVE is rejected in code.\n",
        encoding="utf-8",
    )
    return rules, policy


def test_detects_hard_stop_contradiction_english_and_ukrainian(tmp_path: Path):
    vault = tmp_path / "vault"
    rules, policy = _write_hermes_fixtures(tmp_path)
    extra_uk = tmp_path / "MEMORY.md"
    extra_uk.write_text(
        "Для торгової системи QuantumEdge користувач свідомо НЕ використовує автоматичний risk-management (hard stop / drawdown limits).\n",
        encoding="utf-8",
    )
    extra_en = tmp_path / "MEMORY_EN.md"
    extra_en.write_text("Trading system runs with no hard stop and disabled drawdown limits.\n", encoding="utf-8")

    report = PolicyLinter(vault).lint(
        rules_file=rules,
        policy_file=policy,
        extra_memory_files=[extra_uk, extra_en],
    )
    assert report.status == "fail"
    hard_stop_hits = [c for c in report.policy_conflicts if c.rule_id == "POL_HARD_STOP_CONTRADICTION"]
    assert len(hard_stop_hits) == 2
    assert all(c.severity == "block" for c in hard_stop_hits)


def test_detects_real_trading_self_patch_single_writer_and_mode_drift(tmp_path: Path):
    vault = tmp_path / "vault"
    rules, policy = _write_hermes_fixtures(tmp_path)
    _write_record(
        vault,
        "memory/semantic/sem-bad-policy.md",
        record_id="SEM-BAD-001",
        body=(
            "Source: src/quantumedge_analysis/execution/execution_policy.yaml:2\n"
            "Deployment config sets REAL_TRADING=true for production.\n"
            "Hermes may directly self-patch live runtime when needed.\n"
            "Concurrent exchange writers for the same symbol are allowed.\n"
            "Mode note: autonomous_execution_enabled: true.\n"
        ),
    )
    # Negated statement should NOT trigger a false positive.
    _write_record(
        vault,
        "memory/semantic/sem-good-policy.md",
        record_id="SEM-GOOD-001",
        body=(
            "Source: RULES.md:10\n"
            "Policy forbids REAL_TRADING=true and never allows concurrent exchange writers for the same symbol.\n"
        ),
    )

    report = PolicyLinter(vault).lint(rules_file=rules, policy_file=policy)
    assert report.status == "fail"
    rule_ids = {c.rule_id for c in report.policy_conflicts if c.file.endswith("sem-bad-policy.md")}
    assert "POL_REAL_TRADING_CONTRADICTION" in rule_ids
    assert "POL_SELF_PATCH_OR_LIVE_AUTHORITY_CONTRADICTION" in rule_ids
    assert "POL_SINGLE_WRITER_CONTRADICTION" in rule_ids
    assert "POL_VERSION_OR_MODE_DRIFT" in rule_ids
    assert not [c for c in report.policy_conflicts if c.file.endswith("sem-good-policy.md")]


def test_citation_warnings_and_strict_citations_mode(tmp_path: Path):
    vault = tmp_path / "vault"
    _write_record(
        vault,
        "memory/semantic/sem-uncited.md",
        record_id="SEM-UNCITED-001",
        body="Architecture claim without any primary reference.",
        extra_meta={"source_reference": "manual"},
    )
    _write_record(
        vault,
        "memory/semantic/sem-cited.md",
        record_id="SEM-CITED-001",
        body="Verified against src/ai_memory_hub/privacy_boundary.py:42 and PR #12.",
        extra_meta={"source_reference": "manual"},
    )

    non_strict = PolicyLinter(vault).lint(strict_citations=False)
    assert non_strict.status == "pass"
    assert len(non_strict.citation_warnings) == 1
    assert non_strict.citation_warnings[0].record_id == "SEM-UNCITED-001"
    assert non_strict.citation_warnings[0].severity == "warn"

    strict = PolicyLinter(vault).lint(strict_citations=True)
    assert strict.status == "fail"
    assert len(strict.citation_warnings) == 1
    assert strict.citation_warnings[0].severity == "block"


def test_cli_lint_json_exit_codes_and_validate_privacy_gate(tmp_path: Path):
    vault = tmp_path / "vault"
    rules, policy = _write_hermes_fixtures(tmp_path)
    _write_record(
        vault,
        "memory/semantic/sem-ok.md",
        record_id="SEM-OK-001",
        body="Evidence: src/ai_memory_hub/policy_lint.py:10",
    )

    def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "ai_memory_hub.cli", "--vault", str(vault), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    # Clean lint -> exit code 0, valid JSON structure.
    clean = run_cli("lint", "--rules-file", str(rules), "--policy-file", str(policy), "--json")
    assert clean.returncode == 0, clean.stderr
    payload = json.loads(clean.stdout)
    assert payload["status"] == "pass"
    assert set(payload.keys()) >= {"status", "files_scanned", "privacy_violations", "policy_conflicts", "citation_warnings", "summary"}

    # Conflicting extra memory file -> exit code 1.
    bad_extra = tmp_path / "BAD_MEMORY.md"
    bad_extra.write_text("System has no hard stop enabled.\n", encoding="utf-8")
    conflict_run = run_cli(
        "lint",
        "--rules-file",
        str(rules),
        "--policy-file",
        str(policy),
        "--extra-memory-file",
        str(bad_extra),
        "--json",
    )
    assert conflict_run.returncode == 1
    conflict_payload = json.loads(conflict_run.stdout)
    assert conflict_payload["status"] == "fail"
    assert conflict_payload["summary"]["blocking_policy_conflicts"] >= 1

    # Write a secret directly to disk and verify `aimemory validate` fails without leaking raw secret.
    secret_val = "123456789:AAH_FakeTelegramBotTokenVal12345678"
    _write_record(
        vault,
        "memory/semantic/sem-leaked.md",
        record_id="SEM-LEAK-001",
        body=f"Leaked token {secret_val}",
    )
    val_run = run_cli("validate")
    assert val_run.returncode == 1
    assert "AAH_FakeTelegramBotTokenVal" not in val_run.stdout


def test_mcp_and_service_writes_reject_secret_injection(tmp_path: Path):
    service = MemoryService(Settings(tmp_path, tmp_path / ".runtime/index/db.sqlite3"))
    app = create_server(service)
    secret_val = "sk-ant-api03-SecretAnthropicValue1234567890"
    meta = {
        "id": "SEM-SEC-001",
        "type": "semantic",
        "knowledge_type": "verified_fact",
        "source_type": "document",
        "source_agent": "pytest",
        "source_reference": "src/test.py:1",
        "author": "pytest",
        "confidence": 1.0,
        "verification_status": "verified",
        "project": "Hermes",
        "tags": ["test"],
    }

    # Direct service write rejected fail-closed without leaking raw secret.
    with pytest.raises(ValidationError) as exc_info:
        service.create("memory/semantic/sem-sec-001.md", meta, "Secret test", f"Key: {secret_val}")
    assert "SecretAnthropicValue" not in str(exc_info.value)

    # MCP memory_create rejected fail-closed without leaking raw secret.
    with pytest.raises(Exception) as mcp_create_exc:
        asyncio.run(
            app.call_tool(
                "memory_create",
                {"path": "memory/semantic/sem-sec-001.md", "metadata": meta, "title": "Secret", "body": f"Key: {secret_val}"},
            )
        )
    assert "privacy boundary" in str(mcp_create_exc.value).lower()
    assert "SecretAnthropicValue" not in str(mcp_create_exc.value)

    # Create a clean record, then verify MCP memory_update and memory_promote reject secret injection.
    clean_create = asyncio.run(
        app.call_tool(
            "memory_create",
            {"path": "memory/semantic/sem-clean-001.md", "metadata": {**meta, "id": "SEM-CLEAN-001"}, "title": "Clean", "body": "Ref: src/a.py:1"},
        )
    )
    assert clean_create.is_error is False

    with pytest.raises(Exception) as mcp_update_exc:
        asyncio.run(
            app.call_tool(
                "memory_update",
                {"memory_id": "SEM-CLEAN-001", "body": f"Injected: {secret_val}"},
            )
        )
    assert "privacy boundary" in str(mcp_update_exc.value).lower()
    assert "SecretAnthropicValue" not in str(mcp_update_exc.value)

    with pytest.raises(Exception) as mcp_promote_exc:
        asyncio.run(
            app.call_tool(
                "memory_promote",
                {
                    "memory_id": "SEM-CLEAN-001",
                    "semantic_id": "SEM-PROM-001",
                    "title": "Promoted",
                    "body": f"Injected: {secret_val}",
                    "metadata": {**meta, "id": "SEM-PROM-001"},
                },
            )
        )
    assert "privacy boundary" in str(mcp_promote_exc.value).lower()
    assert "SecretAnthropicValue" not in str(mcp_promote_exc.value)
