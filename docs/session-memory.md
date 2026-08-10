# Session memory

`session_start` creates a disposable JSON record in `.runtime/short-term/sessions`; its AI-Memory-Hub session ID is canonical and an external session reference is optional. Sessions capture only observable work: selected file reads/modifications, concise command and test results, decisions, errors, blockers, tasks, commits, pushes, and notes. Command details are bounded to 2,000 characters and common secret forms are redacted on capture.

Completion creates a Markdown episode only when material work occurred (modification, decision, diagnostic error, blocker/task, changed test result, commit, or push), unless explicitly forced. A one-read or one-search session remains transient. Episodes hold chronology; project state holds a compact current snapshot.

Project state is updated only from the completion delta after its episode exists. The delta has explicit implemented, in-progress, issue, blocker, decision, next-action, and last-verified fields; it updates matching sections rather than appending an unbounded log.

Redaction is best-effort, not a substitute for avoiding credentials in commands or notes.
