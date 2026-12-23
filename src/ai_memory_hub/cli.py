from __future__ import annotations

import argparse
import json
from pathlib import Path

from ai_memory_hub.config import Settings
from ai_memory_hub.service import MemoryService
from ai_memory_hub.lifecycle import LifecycleService
from ai_memory_hub.market_research import MarketResearchService
from ai_memory_hub.market.structured import ParquetMarketStore
from ai_memory_hub.policy_lint import PolicyLinter
from ai_memory_hub.dream import DreamEngine
from ai_memory_hub.handoff import HandoffManager
from ai_memory_hub.snapshots import SnapshotManager
from ai_memory_hub.inbox_gateway import StrictInboxDispatcher
from ai_memory_hub.watchdog import HealthWatchdog, JobCircuitBreaker


def _service(args: argparse.Namespace) -> MemoryService:
    return MemoryService(Settings.from_env(args.vault))

def main() -> None:
    parser = argparse.ArgumentParser(prog="aimemory")
    parser.add_argument("--vault", default=None, help="vault root (defaults to current directory)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("health")
    sub.add_parser("validate")
    lint_parser = sub.add_parser("lint")
    lint_parser.add_argument("--rules-file", type=Path, default=None, help="optional read-only rules markdown file")
    lint_parser.add_argument("--policy-file", type=Path, default=None, help="optional read-only execution policy YAML file")
    lint_parser.add_argument("--extra-memory-file", type=Path, action="append", default=[], help="optional read-only external memory file (repeatable)")
    lint_parser.add_argument("--strict-citations", action="store_true", help="treat missing primary source citations as blocking errors")
    lint_parser.add_argument("--json", action="store_true", dest="as_json", help="emit structured JSON output")
    dream_parser = sub.add_parser("dream")
    dream_parser.add_argument("--min-evidence", type=int, default=3)
    dream_parser.add_argument("--stale-days", type=int, default=90)
    dream_parser.add_argument("--dry-run", action="store_true")
    dream_parser.add_argument("--json", action="store_true", dest="as_json")
    mem_parser = sub.add_parser("mem")
    mem_sub = mem_parser.add_subparsers(dest="mem_command", required=True)
    mem_list = mem_sub.add_parser("list")
    mem_list.add_argument("--status", choices=["proposed", "active", "rejected", "pinned"], default=None)
    mem_list.add_argument("--json", action="store_true", dest="as_json")
    mem_approve = mem_sub.add_parser("approve")
    mem_approve.add_argument("candidate_id")
    mem_approve.add_argument("--target-governance-patch", action="store_true")
    mem_approve.add_argument("--json", action="store_true", dest="as_json")
    mem_reject = mem_sub.add_parser("reject")
    mem_reject.add_argument("candidate_id")
    mem_reject.add_argument("--reason", required=True)
    mem_reject.add_argument("--json", action="store_true", dest="as_json")
    mem_pin = mem_sub.add_parser("pin")
    mem_pin.add_argument("record_id")
    mem_pin.add_argument("--json", action="store_true", dest="as_json")
    mem_unpin = mem_sub.add_parser("unpin")
    mem_unpin.add_argument("record_id")
    mem_unpin.add_argument("--json", action="store_true", dest="as_json")
    mem_rollback = mem_sub.add_parser("rollback")
    mem_rollback.add_argument("snapshot_id")
    mem_rollback.add_argument("--json", action="store_true", dest="as_json")
    mem_verify = mem_sub.add_parser("verify-integrity")
    mem_verify.add_argument("--json", action="store_true", dest="as_json")
    handoff_parser = sub.add_parser("handoff")
    handoff_sub = handoff_parser.add_subparsers(dest="handoff_command", required=True)
    ho_create = handoff_sub.add_parser("create")
    ho_create.add_argument("--owner", required=True)
    ho_create.add_argument("--repo", required=True, dest="repo_name")
    ho_create.add_argument("--branch", required=True, dest="active_branch")
    ho_create.add_argument("--head-sha", required=True)
    ho_create.add_argument("--next-slice", required=True)
    ho_create.add_argument("--passing-tests", action="append", default=[])
    ho_create.add_argument("--blocker", action="append", default=[], dest="open_blockers")
    ho_create.add_argument("--do-not-touch", action="append", default=[])
    ho_create.add_argument("--citation", action="append", default=[], dest="citations")
    ho_create.add_argument("--json", action="store_true", dest="as_json")
    ho_latest = handoff_sub.add_parser("latest")
    ho_latest.add_argument("--repo", default=None, dest="repo_name")
    ho_latest.add_argument("--json", action="store_true", dest="as_json")
    ho_validate = handoff_sub.add_parser("validate")
    ho_validate.add_argument("file_or_id")
    ho_validate.add_argument("--json", action="store_true", dest="as_json")
    inbox_parser = sub.add_parser("inbox")
    inbox_sub = inbox_parser.add_subparsers(dest="inbox_command", required=True)
    in_ingest = inbox_sub.add_parser("ingest")
    in_ingest.add_argument("--user-id", type=int, required=True)
    in_ingest.add_argument("--allowed-user-id", type=int, action="append", required=True, dest="allowed_user_ids")
    in_ingest.add_argument("--text", required=True)
    in_ingest.add_argument("--forwarded", action="store_true")
    in_ingest.add_argument("--source-kind", choices=["text", "voice", "forward", "file"], default="text")
    in_ingest.add_argument("--chat-type", default="private")
    in_ingest.add_argument("--json", action="store_true", dest="as_json")
    in_list = inbox_sub.add_parser("list-quarantine")
    in_list.add_argument("--json", action="store_true", dest="as_json")
    wd_parser = sub.add_parser("watchdog")
    wd_sub = wd_parser.add_subparsers(dest="watchdog_command", required=True)
    wd_check = wd_sub.add_parser("check")
    wd_check.add_argument("--heartbeat", action="append", default=[], help="name=path (repeatable)")
    wd_check.add_argument("--release-json", type=Path, default=None)
    wd_check.add_argument("--max-failures", type=int, default=3)
    wd_check.add_argument("--heartbeat-max-age-seconds", type=int, default=3600)
    wd_check.add_argument("--json", action="store_true", dest="as_json")
    wd_reset = wd_sub.add_parser("reset-job")
    wd_reset.add_argument("job_id")
    wd_reset.add_argument("--json", action="store_true", dest="as_json")
    index = sub.add_parser("index"); index_sub = index.add_subparsers(dest="index_command", required=True); index_sub.add_parser("rebuild")
    search = sub.add_parser("search"); search.add_argument("query"); search.add_argument("--project"); search.add_argument("--type", action="append", dest="types"); search.add_argument("--tag", action="append", dest="tags")
    memory = sub.add_parser("memory"); memory_sub = memory.add_subparsers(dest="memory_command", required=True); show = memory_sub.add_parser("show"); show.add_argument("id")
    project = sub.add_parser("project"); ps = project.add_subparsers(dest="project_command", required=True); state = ps.add_parser("state"); state.add_argument("project")
    session = sub.add_parser("session"); ss = session.add_subparsers(dest="session_command", required=True)
    start = ss.add_parser("start"); start.add_argument("project"); start.add_argument("objective"); start.add_argument("--external-session-reference"); start.add_argument("--model"); start.add_argument("--agent", default="codex")
    show = ss.add_parser("show"); show.add_argument("session_id")
    complete = ss.add_parser("complete"); complete.add_argument("session_id"); complete.add_argument("--force-episode", action="store_true")
    event = ss.add_parser("event"); event.add_argument("session_id"); event.add_argument("event_type"); event.add_argument("data", help="JSON object")
    promotion = sub.add_parser("promotion"); pp = promotion.add_subparsers(dest="promotion_command", required=True)
    listing = pp.add_parser("list"); listing.add_argument("--project")
    pshow = pp.add_parser("show"); pshow.add_argument("candidate_id")
    approve = pp.add_parser("approve"); approve.add_argument("candidate_id"); approve.add_argument("--semantic-id")
    context = sub.add_parser("context"); cp = context.add_subparsers(dest="context_command", required=True); build = cp.add_parser("build"); build.add_argument("project"); build.add_argument("query"); build.add_argument("--max-total-chars", type=int)
    market = sub.add_parser("market"); mp = market.add_subparsers(dest="market_command", required=True); status = mp.add_parser("status"); status.add_argument("--provider", default="TickerSage"); observations = mp.add_parser("observations"); observations.add_argument("query", nargs="?", default="market"); observations.add_argument("--project", default="TradingResearch"); datasets=mp.add_parser("datasets"); datasets.add_argument("query",nargs="?",default="dataset"); datasets.add_argument("--project",default="TradingResearch"); validate=mp.add_parser("validate"); validate.add_argument("provider"); validate.add_argument("market_type"); validate.add_argument("symbol"); validate.add_argument("interval")
    research = sub.add_parser("research"); rp = research.add_subparsers(dest="research_command", required=True); rlist = rp.add_parser("list"); rlist.add_argument("query", nargs="?", default="market"); rlist.add_argument("--project", default="TradingResearch"); rshow = rp.add_parser("show"); rshow.add_argument("id")
    hypothesis = sub.add_parser("hypothesis"); hp = hypothesis.add_subparsers(dest="hypothesis_command", required=True); hlist = hp.add_parser("list"); hlist.add_argument("query", nargs="?", default="hypothesis"); hlist.add_argument("--project", default="TradingResearch")
    args = parser.parse_args(); service = _service(args); lifecycle = LifecycleService(service); market_service = MarketResearchService(service)
    if args.command == "health": result = service.health()
    elif args.command == "validate":
        failures=[]; count=0
        for path in service.store.iter_markdown_files():
            rel = path.relative_to(service.store.vault)
            try:
                record = service.store.parse(rel)
                report = service.store.check_record_privacy(record, location=rel.as_posix())
                if not report.allowed:
                    failures.append({"path": str(path), "error": service.store.boundary.format_rejection_message(report), "violations": [v.to_dict() for v in report.violations]})
                else:
                    count += 1
            except Exception as exc: failures.append({"path": str(path), "error": str(exc)})
        result={"valid": not failures, "records": count, "failures": failures}
        if failures: print(json.dumps(result, ensure_ascii=False, indent=2)); raise SystemExit(1)
    elif args.command == "lint":
        linter = PolicyLinter(service.settings.vault_path)
        report = linter.lint(
            rules_file=args.rules_file,
            policy_file=args.policy_file,
            extra_memory_files=args.extra_memory_file,
            strict_citations=args.strict_citations,
        )
        result = report.to_dict()
        if args.as_json:
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        else:
            s = result["summary"]
            print(
                f"status={result['status']} files_scanned={s['files_scanned']} "
                f"privacy_violations={s['privacy_violations']} "
                f"policy_conflicts={s['policy_conflicts']} "
                f"citation_warnings={s['citation_warnings']}"
            )
            for conflict in result["policy_conflicts"]:
                print(f"[{conflict['severity'].upper()}] {conflict['rule_id']} {conflict['file']}:{conflict['line']} - {conflict['message']}")
            for violation in result["privacy_violations"]:
                print(f"[{violation['severity'].upper()}] {violation['rule_id']} {violation['location']} - {violation['message']}")
        if report.status != "pass":
            raise SystemExit(1)
        return
    elif args.command == "dream":
        result = DreamEngine(service.settings.vault_path).run(
            min_evidence=args.min_evidence,
            stale_days=args.stale_days,
            dry_run=args.dry_run,
        )
    elif args.command == "mem":
        mgr = SnapshotManager(service.settings.vault_path)
        if args.mem_command == "list":
            result = mgr.list_records(status=args.status)
        elif args.mem_command == "approve":
            result = mgr.approve_candidate(args.candidate_id, target_governance_patch=args.target_governance_patch)
        elif args.mem_command == "reject":
            result = mgr.reject_candidate(args.candidate_id, reason=args.reason)
        elif args.mem_command == "pin":
            result = mgr.set_pinned(args.record_id, pinned=True)
        elif args.mem_command == "unpin":
            result = mgr.set_pinned(args.record_id, pinned=False)
        elif args.mem_command == "rollback":
            result = mgr.rollback(args.snapshot_id)
        else:
            report = mgr.verify_integrity()
            result = report.to_dict()
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
            if not report.valid:
                raise SystemExit(1)
            return
    elif args.command == "handoff":
        hm = HandoffManager(service.settings.vault_path)
        if args.handoff_command == "create":
            result = hm.create(
                owner=args.owner,
                repo_name=args.repo_name,
                active_branch=args.active_branch,
                head_sha=args.head_sha,
                next_slice=args.next_slice,
                passing_tests=args.passing_tests,
                open_blockers=args.open_blockers,
                do_not_touch=args.do_not_touch,
                citations=args.citations,
            )
        elif args.handoff_command == "latest":
            result = hm.latest(repo_name=args.repo_name)
        else:
            result = hm.validate(args.file_or_id)
    elif args.command == "inbox":
        if args.inbox_command == "ingest":
            dispatcher = StrictInboxDispatcher(service.settings.vault_path, frozenset(args.allowed_user_ids))
            dispatch_result = dispatcher.ingest(
                user_id=args.user_id,
                text=args.text,
                chat_type=args.chat_type,
                forwarded=args.forwarded,
                source_kind=args.source_kind,
            )
            result = dispatch_result.to_dict()
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
            if not dispatch_result.accepted:
                raise SystemExit(1)
            return
        else:
            quarantine_dir = service.settings.vault_path / "inbox" / "quarantine"
            items = []
            if quarantine_dir.exists():
                import yaml

                for path in sorted(quarantine_dir.glob("*.md")):
                    raw = path.read_text(encoding="utf-8")
                    meta = {}
                    if raw.startswith("---\n"):
                        parts = raw.split("---\n", 2)
                        if len(parts) == 3:
                            loaded = yaml.safe_load(parts[1]) or {}
                            if isinstance(loaded, dict):
                                meta = loaded
                    items.append({"path": path.relative_to(service.settings.vault_path).as_posix(), **meta})
            result = items
    elif args.command == "watchdog":
        if args.watchdog_command == "check":
            heartbeats = {}
            for spec in args.heartbeat:
                if "=" in spec:
                    name, raw_path = spec.split("=", 1)
                    heartbeats[name.strip()] = Path(raw_path.strip())
            wd = HealthWatchdog(
                service.settings.vault_path,
                max_consecutive_failures=args.max_failures,
                heartbeat_max_age_seconds=args.heartbeat_max_age_seconds,
            )
            report = wd.check(heartbeats=heartbeats, release_json=args.release_json)
            result = report.to_dict()
            if args.as_json:
                print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
            else:
                print(report.telegram_summary)
            if report.status != "GREEN":
                raise SystemExit(1)
            return
        else:
            result = JobCircuitBreaker(service.settings.vault_path).reset(args.job_id)
    elif args.command == "index": result = service.reindex()
    elif args.command == "search": result = service.search_memory(args.query, args.project, args.types, args.tags)
    elif args.command == "memory": result = service.get(args.id)
    elif args.command == "session":
        if args.session_command == "start": result = lifecycle.session_start(args.project, args.objective, agent=args.agent, external_session_reference=args.external_session_reference, model=args.model)
        elif args.session_command == "show": result = lifecycle.session_get(args.session_id)
        elif args.session_command == "event": result = lifecycle.session_record_event(args.session_id, args.event_type, json.loads(args.data))
        else: result = lifecycle.session_complete(args.session_id, force_episode=args.force_episode)
    elif args.command == "promotion":
        if args.promotion_command == "list": result = lifecycle.list_candidates(args.project)
        elif args.promotion_command == "show": result = lifecycle.promotion_review(args.candidate_id)
        else: result = lifecycle.promotion_apply(args.candidate_id, semantic_id=args.semantic_id, approve=True)
    elif args.command == "context": result = lifecycle.build_context_bundle(args.project, args.query, {"max_total_chars": args.max_total_chars} if args.max_total_chars else None)
    elif args.command == "market":
        if args.market_command == "status": result = market_service.market_provider_status(args.provider)
        elif args.market_command == "validate": result = ParquetMarketStore(service.settings.vault_path / "data/market").validate_dataset(args.provider,args.market_type,args.symbol,args.interval)
        else: result = service.search_memory(args.query, args.project, ["research"])
    elif args.command == "research": result = service.get(args.id) if args.research_command == "show" else service.search_memory(args.query, args.project, ["research"])
    elif args.command == "hypothesis": result = [item for item in service.search_memory(args.query, args.project, ["research"]) if "hypothesis" in item["title"].casefold()]
    else: result = service.get(f"PRJ-{args.project.upper().replace('-', '')}")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))

if __name__ == "__main__": main()
