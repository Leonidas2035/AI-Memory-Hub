from pathlib import Path
import asyncio
import multiprocessing
import shutil
from concurrent.futures import ThreadPoolExecutor

import pytest

from ai_memory_hub.config import Settings
from ai_memory_hub.lifecycle import LifecycleService
from ai_memory_hub.models.records import ValidationError
from ai_memory_hub.mcp.server import create_server
from ai_memory_hub.service import MemoryService


def services(tmp_path: Path):
    memory = MemoryService(Settings(tmp_path, tmp_path / ".runtime/index/db.sqlite3"))
    return memory, LifecycleService(memory)


def _allocate_in_process(vault: str, queue) -> None:
    memory = MemoryService(Settings(Path(vault), Path(vault) / ".runtime/index/process.sqlite3"))
    queue.put(LifecycleService(memory).session_start("TEST-PROJECT", "concurrent") ["session_id"])


def session(lifecycle, project="TEST-PROJECT"):
    return lifecycle.session_start(project, "Fix deterministic example bug")["session_id"]


def semantic_meta(project="TEST-PROJECT", **extra):
    return {"source_type": "test", "source_agent": "pytest", "source_reference": "test", "author": "pytest",
            "confidence": 1.0, "verification_status": "verified", "project": project, "tags": ["test"],
            "knowledge_type": "verified_fact", **extra}


def test_session_start_is_runtime_only_and_event_output_bounded_and_redacted(tmp_path):
    memory, lifecycle = services(tmp_path); ident = session(lifecycle)
    assert (tmp_path / ".runtime/short-term/sessions" / f"{ident}.json").exists()
    episode_dir = tmp_path / "memory/episodic"
    assert not episode_dir.exists() or not list(episode_dir.rglob("*.md"))
    item = lifecycle.session_record_event(ident, "command", {"command": "echo " + "ghp_" + "x" * 30, "exit_status": 0, "details": "x" * 3000})
    assert "ghp_" not in item["event"]["data"]["command"]
    assert len(item["event"]["data"]["details"]) <= 2_012
    assert lifecycle.session_get(ident)["commands_executed"][0]["exit_status"] == 0


def test_session_ids_are_unique_across_restart_completed_and_legacy_ids(tmp_path):
    memory, lifecycle = services(tmp_path)
    first = session(lifecycle)
    lifecycle.session_complete(first, force_episode=True)
    shutil.rmtree(tmp_path / ".runtime")  # Simulate disposable runtime loss/restart.
    _, restarted = services(tmp_path)
    second = session(restarted)
    assert first != second and second.endswith("-002")
    memory.create_typed("entity", "ENT-LEGACY-SESSION", "Legacy session", "Legacy provenance: SES-20990101-009", semantic_meta())
    assert session(restarted).startswith("SES-")


def test_session_id_allocation_is_thread_and_process_safe(tmp_path):
    _, lifecycle = services(tmp_path)
    with ThreadPoolExecutor(max_workers=8) as executor:
        thread_ids = list(executor.map(lambda _: session(lifecycle), range(8)))
    assert len(thread_ids) == len(set(thread_ids)) == 8
    queue = multiprocessing.Queue()
    processes = [multiprocessing.Process(target=_allocate_in_process, args=(str(tmp_path), queue)) for _ in range(4)]
    for process in processes: process.start()
    for process in processes: process.join(timeout=10); assert process.exitcode == 0
    process_ids = [queue.get(timeout=2) for _ in processes]
    assert len(process_ids) == len(set(process_ids)) == 4
    assert not set(thread_ids) & set(process_ids)


def test_session_allocator_reservation_is_visible_immediately(tmp_path):
    memory, lifecycle = services(tmp_path)
    ident = session(lifecycle)
    registry = memory.get("ENT-SESSION-ID-REGISTRY")
    assert registry and ident in registry["body"] and lifecycle.session_get(ident)["session_id"] == ident


def test_trivial_session_remains_transient(tmp_path):
    _, lifecycle = services(tmp_path); ident = session(lifecycle)
    lifecycle.session_record_event(ident, "file_read", {"path": "README.md"})
    result = lifecycle.session_complete(ident)
    assert result["episode"] is None and "transient" in result["reason"]


def test_end_to_end_session_episode_state_candidate_and_context(tmp_path):
    memory, lifecycle = services(tmp_path); ident = session(lifecycle)
    lifecycle.session_record_event(ident, "file_modified", {"path": "src/example.py", "summary": "Fixed deterministic example bug"})
    lifecycle.session_record_event(ident, "test", {"command": "pytest", "exit_status": 1, "summary": "failed before fix", "changed": True})
    lifecycle.session_record_event(ident, "test", {"command": "pytest", "exit_status": 0, "summary": "passed after fix", "changed": True})
    lifecycle.session_record_event(ident, "decision", {"statement": "Keep deterministic example tests", "verification_status": "accepted"})
    lifecycle.session_record_event(ident, "commit", {"commit": "abc1234", "branch": "main"})
    result = lifecycle.session_complete(ident)
    assert result["session"]["files_modified"] == ["src/example.py"]
    assert result["session"]["resulting_commits"] == ["abc1234"]
    assert result["episode"]["metadata"]["source_reference"] == ident
    assert "# Provenance" in result["episode"]["body"]
    assert result["project_state"] and memory.get("PRJ-TESTPROJECT")
    assert result["project_state_delta"]["latest_verification"] == ["pytest: passed after fix"]
    candidate = result["candidates"][0]
    with pytest.raises(ValidationError, match="explicit approval"):
        lifecycle.promotion_apply(candidate["candidate_id"])
    promoted = lifecycle.promotion_apply(candidate["candidate_id"], approve=True)
    assert promoted["promoted"] is True
    bundle = lifecycle.build_context_bundle("TEST-PROJECT", "deterministic example")
    assert {"MARKET_RESEARCH","DATASETS","FEATURE_SETS","BACKTEST_EVIDENCE","TRADING_HYPOTHESES"}.issubset(bundle["sections"])


def test_hypothesis_never_becomes_verified_and_duplicates_conflicts_are_controlled(tmp_path):
    memory, lifecycle = services(tmp_path); ident = session(lifecycle)
    lifecycle.session_record_event(ident, "decision", {"statement": "Feature cache may be enabled", "knowledge_type": "hypothesis", "verification_status": "verified"})
    candidate = lifecycle.session_complete(ident)["candidates"][0]
    result = lifecycle.promotion_apply(candidate["candidate_id"], approve=True)
    assert memory.get(result["semantic"]["id"])["metadata"]["verification_status"] == "pending"
    memory.create_typed("semantic", "SEM-EXISTING", "Caching is enabled", "Caching is enabled", semantic_meta())
    ident = session(lifecycle); lifecycle.session_record_event(ident, "decision", {"statement": "Caching is not enabled", "knowledge_type": "verified_fact"})
    conflict = lifecycle.promotion_review(lifecycle.session_complete(ident)["candidates"][0]["candidate_id"])
    assert conflict["action"] == "CONFLICT"


def test_context_budget_stale_labels_and_accepted_decision_authority(tmp_path):
    memory, lifecycle = services(tmp_path)
    memory.create_typed("decision", "DEC-TEST", "Accepted architecture", "architecture contract", {"source_type":"test","source_agent":"pytest","source_reference":"test","author":"pytest","confidence":1,"verification_status":"accepted","project":"TEST-PROJECT","tags":[]})
    memory.create_typed("semantic", "SEM-STALE", "Architecture note", "architecture detail " * 100, semantic_meta(stale_after="2000-01-01"))
    bundle = lifecycle.build_context_bundle("TEST-PROJECT", "architecture", {"max_total_chars": 2000})
    assert bundle["total_chars"] <= 2000
    assert bundle["sections"]["DECISIONS"][0]["id"] == "DEC-TEST"
    assert bundle["sections"]["SEMANTIC_MEMORY"][0]["status"] == "stale"


def test_mcp_lifecycle_tools(tmp_path):
    memory, _ = services(tmp_path); app = create_server(memory)
    started = asyncio.run(app.call_tool("session_start", {"project":"TEST-PROJECT", "objective":"MCP lifecycle"}))
    ident = started.structured_content["session_id"]
    event = asyncio.run(app.call_tool("session_record_event", {"session_id":ident,"event_type":"file_modified","data":{"path":"a.py"}}))
    assert event.is_error is False
    completed = asyncio.run(app.call_tool("session_complete", {"session_id":ident}))
    assert completed.structured_content["episode"]["id"].startswith("EP-")
    listed = asyncio.run(app.call_tool("promotion_candidates", {"project":"TEST-PROJECT"}))
    assert listed.is_error is False
