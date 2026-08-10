from __future__ import annotations

import argparse
import json
from pathlib import Path

from ai_memory_hub.config import Settings
from ai_memory_hub.service import MemoryService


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
    args = parser.parse_args(); service = _service(args)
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
    else: result = service.get(f"PRJ-{args.project.upper().replace('-', '')}")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))

if __name__ == "__main__": main()
