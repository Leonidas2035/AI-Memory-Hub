from __future__ import annotations

import argparse
import json
from pathlib import Path

from ai_memory_hub.config import Settings
from ai_memory_hub.service import MemoryService
from ai_memory_hub.lifecycle import LifecycleService
from ai_memory_hub.market_research import MarketResearchService
from ai_memory_hub.market.structured import ParquetMarketStore


def _service(args: argparse.Namespace) -> MemoryService:
    return MemoryService(Settings.from_env(args.vault))

def main() -> None:
    parser = argparse.ArgumentParser(prog="aimemory")
    parser.add_argument("--vault", default=None, help="vault root (defaults to current directory)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("health")
    sub.add_parser("validate")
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
            try: service.store.parse(path.relative_to(service.store.vault)); count += 1
            except Exception as exc: failures.append({"path": str(path), "error": str(exc)})
        result={"valid": not failures, "records": count, "failures": failures}
        if failures: print(json.dumps(result, ensure_ascii=False, indent=2)); raise SystemExit(1)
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
