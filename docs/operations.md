# Operations

Run `python scripts/bootstrap.py` after cloning or structural changes. Use `aimemory validate`, then `aimemory index rebuild`; deletion of `.runtime/` is safe because it is derived. Inspect changes with `git status`, `git diff --stat`, and `git diff`; commits and pushes remain explicit.

To process an inbox item: preserve it under the matching inbox source directory, classify and extract candidates, create an episode, validate/deduplicate candidates, and explicitly promote verified facts. Never automatically promote model-generated claims.

MVP ranking uses configurable defaults: lexical `1.0`, recency `0.10`, exact project `0.20`, and type boosts semantic `0.15`, decision `0.12`, project-state `0.10`, episodic/task `0.05`. These values are deliberately visible in `Settings` and can be overridden by an embedding/hybrid implementation; they are not evidence weights.
