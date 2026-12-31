"""Secure `sam memory` CLI subcommands (SAM V3 M7b).

Privacy & safety invariants:
- Memory text is accepted ONLY via interactive prompt or `--text-stdin` (never
  ordinary CLI argv, preventing shell-history and process-list leaks).
- Backup passphrases are accepted ONLY via `getpass()` or `--passphrase-stdin`
  (never CLI argv).
- Capability flags (`memory.allow_short_term_persistence`) are NOT consent.
  Every persistent write requires explicit user approval/consent.
- Destructive commands (`restore`, `wipe`) preserve exact confirmation phrases
  with zero boolean bypasses.
- Never prints keys, envelopes, nonces, HMAC secrets, or passphrases.
"""

from __future__ import annotations

import argparse
import codecs
import getpass
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from sam.core.app import SamApp
from sam.memory.backup import (
    DEFAULT_BACKUP_RETENTION,
    RESTORE_CONFIRMATION_PHRASE,
    ROLLBACK_RESTORE_CONFIRMATION_PHRASE,
)
from sam.memory.errors import (
    MemoryConsentError,
    MemoryKeyError,
    MemoryValidationError,
)
from sam.memory.manager import MemoryManager
from sam.memory.models import MemoryPayload
from sam.memory.wipe import (
    WIPE_ALL_CONFIRMATION_PHRASE,
    WIPE_LIVE_CONFIRMATION_PHRASE,
    remove_update_copies,
)

EmitFn = Callable[..., None]


def add_memory_subparser(sub: argparse._SubParsersAction[Any]) -> None:
    """Attach `sam memory <command>` subcommands to the main CLI parser."""
    mem = sub.add_parser("memory", help="Manage encrypted local SAM memory (V3).")
    msub = mem.add_subparsers(dest="memory_command", required=True)

    st = msub.add_parser("status", help="Inspect read-only memory status.")
    st.add_argument(
        "--verify",
        action="store_true",
        help="Run read-only cryptographic integrity and decryption verification.",
    )

    msub.add_parser("init", help="Initialize a new encrypted memory store (never overwrites).")

    cr = msub.add_parser("create", help="Store a memory record (text via prompt or --text-stdin).")
    cr.add_argument("--tier", choices=("short_term", "long_term"), default="short_term")
    cr.add_argument("--text-stdin", action="store_true", help="Read memory text from stdin.")
    cr.add_argument("--consent", action="store_true", help="Explicit consent for short-term write.")
    cr.add_argument("--approve", action="store_true", help="Explicit approval for long-term write.")
    cr.add_argument("--category", default="general")
    cr.add_argument("--summary", default="")
    cr.add_argument("--tags", default="", help="Comma-separated tags.")
    cr.add_argument("--importance", type=float, default=0.5)
    cr.add_argument("--privacy", choices=("private", "sensitive"), default="private")

    gt = msub.add_parser("get", help="Fetch and decrypt a single memory record.")
    gt.add_argument("memory_id", help="Memory record identifier.")

    ls = msub.add_parser("list", help="List active memories (metadata-only by default).")
    ls.add_argument("--tier", choices=("short_term", "long_term"), default=None)
    ls.add_argument("--limit", type=int, default=50)
    ls.add_argument(
        "--show-text",
        action="store_true",
        help="Include decrypted text in stdout output (never logged).",
    )

    sr = msub.add_parser("search", help="Search active memories (lexical/subword + vector).")
    sr.add_argument("query", help="Search query text.")
    sr.add_argument("--top-k", type=int, default=10)
    sr.add_argument("--min-score", type=float, default=0.0)
    sr.add_argument("--tier", choices=("short_term", "long_term"), default=None)
    sr.add_argument(
        "--no-fallback",
        action="store_true",
        help="Disable in-memory lexical fallback if vector index fails.",
    )

    up = msub.add_parser("update", help="Update a memory record (text via prompt or stdin).")
    up.add_argument("memory_id", help="Memory record identifier.")
    up.add_argument("--text-stdin", action="store_true", help="Read new memory text from stdin.")
    up.add_argument("--category", default=None)
    up.add_argument("--summary", default=None)
    up.add_argument("--tags", default=None, help="Comma-separated tags.")
    up.add_argument("--importance", type=float, default=None)
    up.add_argument("--privacy", choices=("private", "sensitive"), default=None)

    dl = msub.add_parser("delete", help="Two-phase delete of a memory record.")
    dl.add_argument("memory_id", help="Memory record identifier.")

    msub.add_parser("reconcile", help="Finish pending deletes and repair vector index drift.")
    msub.add_parser("rotate", help="Execute crash-safe coordinated DEK rotation.")

    ex = msub.add_parser("export", help="Export active memories as unencrypted plaintext JSON.")
    ex.add_argument("--out", type=Path, required=True, help="Destination JSON file path.")
    ex.add_argument(
        "--confirm-plaintext",
        action="store_true",
        help="Acknowledge export writes unencrypted plaintext.",
    )
    ex.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow overwriting an existing non-symlink destination file.",
    )

    bk = msub.add_parser("backup", help="Create an independently encrypted backup snapshot.")
    bk.add_argument("--retain", type=int, default=DEFAULT_BACKUP_RETENTION)
    bk.add_argument("--passphrase-stdin", action="store_true")

    vr = msub.add_parser("verify", help="Verify an encrypted backup snapshot read-only.")
    vr.add_argument("backup_dir", type=Path)
    vr.add_argument("--passphrase-stdin", action="store_true")

    rs = msub.add_parser("restore", help="Restore an encrypted backup over live memory.")
    rs.add_argument("backup_dir", type=Path)
    rs.add_argument("--confirm", required=True, help=f'Must be "{RESTORE_CONFIRMATION_PHRASE}".')
    rs.add_argument("--passphrase-stdin", action="store_true")

    rb = msub.add_parser("restore-rollback", help="Undo a restore that was interrupted midway.")
    rb.add_argument(
        "--confirm", required=True, help=f'Must be "{ROLLBACK_RESTORE_CONFIRMATION_PHRASE}".'
    )

    wp = msub.add_parser("wipe", help="Consent-gated wipe of live memory (and optional backups).")
    wp.add_argument("--include-backups", action="store_true")
    wp.add_argument(
        "--confirm",
        required=True,
        help=(
            f'Must be "{WIPE_LIVE_CONFIRMATION_PHRASE}" or '
            f'"{WIPE_ALL_CONFIRMATION_PHRASE}".'
        ),
    )


def _read_stdin_utf8() -> str:
    """Read all piped input as UTF-8 (or BOM-marked UTF-16), never the ANSI codepage."""
    buffer = getattr(sys.stdin, "buffer", None)
    if buffer is None:
        return sys.stdin.read()
    raw = buffer.read()
    is_utf16 = raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    try:
        text = raw.decode("utf-16" if is_utf16 else "utf-8-sig")
    except UnicodeDecodeError as exc:
        # `from None`: the decode error object holds the private input bytes.
        raise MemoryValidationError(
            f"Piped input is not valid UTF-8 (byte {exc.start}); nothing was saved."
        ) from None
    return text.replace("\r\n", "\n")


def _read_memory_text(*, from_stdin: bool, prompt: str) -> str:
    if from_stdin:
        text = _read_stdin_utf8().strip()
        if "?" in text and not any(ch.isalnum() or ord(ch) > 127 for ch in text):
            raise MemoryValidationError(
                "Piped text arrived as '?' characters; the shell lost the original letters. "
                "In Windows PowerShell, first set "
                "$OutputEncoding = [System.Text.UTF8Encoding]::new($false)."
            )
    elif sys.stdin.isatty():
        text = input(prompt).strip()
    else:
        raise MemoryValidationError(
            "Non-interactive mode requires --text-stdin (memory text is not accepted via argv)."
        )
    if not text:
        raise MemoryValidationError("Memory text must be non-empty.")
    return text


def _read_passphrase(*, from_stdin: bool, confirm: bool = False) -> str:
    """Read a passphrase; `confirm` asks twice, since a typo would make a backup useless."""
    if from_stdin:
        pw = _read_stdin_utf8().rstrip("\r\n")
    elif sys.stdin.isatty():
        pw = getpass.getpass("Backup passphrase: ")
        if confirm and getpass.getpass("Repeat backup passphrase: ") != pw:
            raise MemoryValidationError("Passphrases do not match; no backup was created.")
    else:
        raise MemoryValidationError(
            "Non-interactive mode requires --passphrase-stdin (passphrases never allowed in argv)."
        )
    if not pw:
        raise MemoryValidationError("Backup passphrase must be non-empty.")
    return pw


def _prompt_yes_no(prompt: str) -> bool:
    if not sys.stdin.isatty():
        return False
    reply = input(f"{prompt} [y/N]: ").strip().lower()
    return reply in ("y", "yes")


def _parse_tags(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def _warn_unreadable(memory_ids: Sequence[str]) -> list[str]:
    if memory_ids:
        print(
            f"Warning: {len(memory_ids)} damaged memory record(s) were left out. An older "
            "backup may still hold them; 'sam memory delete <ID>' removes them.",
            file=sys.stderr,
        )
    return list(memory_ids)


def _require_manager(app: SamApp) -> MemoryManager:
    if app.memory_manager is None:
        raise MemoryValidationError("Memory module is not available.")
    return app.memory_manager


def handle_memory_command(app: SamApp, args: argparse.Namespace, *, emit: EmitFn) -> int:
    """Execute a `sam memory <command>` action using existing MemoryManager APIs."""
    app.start()
    try:
        for warning in app.startup_warnings:
            print(f"Warning: {warning}", file=sys.stderr)
        mgr = _require_manager(app)
        mcmd = str(args.memory_command)
        as_json = bool(args.as_json)

        if mcmd == "status":
            report = mgr.inspect_status(verify=bool(args.verify))
            emit(report, as_json=as_json, title="SAM Memory Status")
            return 0 if report["ok"] else 1

        if mcmd == "init":
            if mgr.incognito:
                raise MemoryConsentError("Cannot initialize memory store in incognito mode.")
            if (
                mgr.envelope_path.exists()
                or mgr.primary_db_path.exists()
                or mgr.vector_db_path.exists()
            ):
                raise MemoryKeyError(
                    "Memory store already initialized or existing database files detected; "
                    "refusing to overwrite."
                )
            init_mgr = MemoryManager(
                mgr.base_dir,
                allow_init=True,
                allow_short_term_persistence=mgr.allow_short_term_persistence,
                vector_dim=mgr._vectors.dim,
            )
            init_mgr.open()
            init_mgr.close()
            emit(
                {"ok": True, "action": "init", "initialized": True},
                as_json=as_json,
                title="SAM Memory Initialized",
            )
            return 0

        if mcmd == "create":
            if mgr.incognito:
                raise MemoryConsentError("Persistent writes are blocked in incognito mode.")
            if args.tier == "long_term":
                approved = bool(args.approve) or _prompt_yes_no(
                    "Save this as long-term persistent memory?"
                )
                if not approved:
                    raise MemoryConsentError(
                        "Long-term memory requires explicit --approve or interactive confirmation."
                    )
            else:
                if not mgr.allow_short_term_persistence:
                    raise MemoryConsentError(
                        "Short-term persistence capability is disabled in config."
                    )
                approved = bool(args.consent) or _prompt_yes_no(
                    "Save this as short-term persistent memory?"
                )
                if not approved:
                    raise MemoryConsentError(
                        "Short-term memory requires explicit --consent or interactive confirmation."
                    )

            text = _read_memory_text(from_stdin=bool(args.text_stdin), prompt="Memory text: ")
            res = mgr.create(
                MemoryPayload(
                    text=text,
                    category=str(args.category),
                    summary=str(args.summary),
                    tags=_parse_tags(str(args.tags)),
                ),
                tier=str(args.tier),
                importance=float(args.importance),
                privacy_level=str(args.privacy),
                user_approved=True,
            )
            emit(
                {
                    "ok": True,
                    "memory_id": res.record.memory_id,
                    "tier": res.record.tier,
                    "expires_at": res.record.expires_at,
                    "index_status": res.index_status,
                    "recovery_hint": res.recovery_hint,
                },
                as_json=as_json,
                title="Memory Created",
            )
            return 0

        if mcmd == "get":
            rec = mgr.get(str(args.memory_id))
            emit(
                {
                    "ok": True,
                    "memory_id": rec.memory_id,
                    "tier": rec.tier,
                    "text": rec.payload.text,
                    "category": rec.payload.category,
                    "summary": rec.payload.summary,
                    "tags": list(rec.payload.tags),
                    "importance": rec.importance,
                    "privacy_level": rec.privacy_level,
                    "created_at": rec.created_at,
                    "updated_at": rec.updated_at,
                    "expires_at": rec.expires_at,
                },
                as_json=as_json,
                title="Memory Record",
            )
            return 0

        if mcmd == "list":
            recs = mgr.list_active(tier=args.tier, limit=int(args.limit))
            items: list[dict[str, Any]] = []
            for r in recs:
                entry: dict[str, Any] = {
                    "memory_id": r.memory_id,
                    "tier": r.tier,
                    "importance": r.importance,
                    "privacy_level": r.privacy_level,
                    "created_at": r.created_at,
                    "expires_at": r.expires_at,
                }
                if args.show_text:
                    entry["text"] = r.payload.text
                items.append(entry)
            emit(
                {
                    "ok": True,
                    "count": len(items),
                    "unreadable_memory_ids": _warn_unreadable(mgr.last_unreadable_ids),
                    "memories": items,
                },
                as_json=as_json,
                title="Active Memories",
            )
            return 0

        if mcmd == "search":
            hits = mgr.search(
                str(args.query),
                top_k=int(args.top_k),
                min_score=float(args.min_score),
                tier=args.tier,
                allow_lexical_fallback=not bool(args.no_fallback),
            )
            results = [
                {
                    "memory_id": h.record.memory_id,
                    "tier": h.record.tier,
                    "score": round(h.score, 4),
                    "lexical_score": round(h.lexical_score, 4),
                    "vector_score": round(h.vector_score, 4),
                    "source": h.source,
                }
                for h in hits
            ]
            emit(
                {
                    "ok": True,
                    "embedding_provider": "hashed_ngram_v1 (lexical/subword, not neural)",
                    "count": len(results),
                    "unreadable_memory_ids": _warn_unreadable(mgr.last_unreadable_ids),
                    "results": results,
                },
                as_json=as_json,
                title="Memory Search Results",
            )
            return 0

        if mcmd == "update":
            existing = mgr.get(str(args.memory_id))
            new_text = _read_memory_text(
                from_stdin=bool(args.text_stdin),
                prompt="Updated memory text: ",
            )
            new_cat = existing.payload.category if args.category is None else str(args.category)
            new_sum = existing.payload.summary if args.summary is None else str(args.summary)
            new_tags = (
                existing.payload.tags if args.tags is None else _parse_tags(str(args.tags))
            )
            res = mgr.update(
                existing.memory_id,
                MemoryPayload(
                    text=new_text,
                    category=new_cat,
                    summary=new_sum,
                    tags=new_tags,
                    source=existing.payload.source,
                ),
                importance=args.importance,
                privacy_level=args.privacy,
            )
            emit(
                {
                    "ok": True,
                    "memory_id": res.record.memory_id,
                    "index_status": res.index_status,
                    "recovery_hint": res.recovery_hint,
                },
                as_json=as_json,
                title="Memory Updated",
            )
            return 0

        if mcmd == "delete":
            res = mgr.delete(str(args.memory_id))
            emit(
                {
                    "ok": res.status in ("deleted", "not_found"),
                    "memory_id": res.memory_id,
                    "status": res.status,
                    "vector_deleted": res.vector_deleted,
                    "primary_deleted": res.primary_deleted,
                },
                as_json=as_json,
                title="Memory Delete",
            )
            return 0 if res.status in ("deleted", "not_found") else 1

        if mcmd == "reconcile":
            rep = mgr.reconcile()
            _warn_unreadable(mgr.last_unreadable_ids)
            healthy = rep.pending_deletes_failed == 0 and rep.unreadable_records == 0
            emit(
                {
                    "ok": healthy,
                    "pending_deletes_finished": rep.pending_deletes_finished,
                    "pending_deletes_failed": rep.pending_deletes_failed,
                    "expired_purged": rep.expired_purged,
                    "orphans_removed": rep.orphans_removed,
                    "stale_reindexed": rep.stale_reindexed,
                    "missing_reindexed": rep.missing_reindexed,
                    "corrupt_vectors_reindexed": rep.corrupt_vectors_reindexed,
                    "unreadable_records": rep.unreadable_records,
                },
                as_json=as_json,
                title="Memory Reconcile",
            )
            return 0 if healthy else 1

        if mcmd == "rotate":
            rot = mgr.rotate_keys()
            emit(
                {
                    "ok": True,
                    "from_key_version": rot.from_key_version,
                    "to_key_version": rot.to_key_version,
                    "primary_reencrypted": rot.primary_reencrypted,
                    "vector_reencrypted": rot.vector_reencrypted,
                    "dropped_key_versions": list(rot.dropped_key_versions),
                },
                as_json=as_json,
                title="Memory Key Rotation",
            )
            return 0

        if mcmd == "export":
            confirmed = bool(args.confirm_plaintext)
            if not confirmed and sys.stdin.isatty():
                reply = input('Type "EXPORT PLAINTEXT" to confirm unencrypted export: ').strip()
                confirmed = reply == "EXPORT PLAINTEXT"
            out = mgr.export_memories(
                Path(args.out),
                confirm_plaintext=confirmed,
                overwrite=bool(args.overwrite),
            )
            _warn_unreadable(out["unreadable_memory_ids"])
            emit(out, as_json=as_json, title="Memory Plaintext Export")
            return 0

        if mcmd == "backup":
            pw = _read_passphrase(from_stdin=bool(args.passphrase_stdin), confirm=True)
            bk_res = mgr.create_backup(
                app.paths.backups_dir / "memory",
                pw,
                retain=int(args.retain),
            )
            emit(
                {
                    "ok": True,
                    "backup_id": bk_res.backup_id,
                    "backup_dir": str(bk_res.backup_dir),
                    "primary_record_count": bk_res.primary_record_count,
                    "vector_record_count": bk_res.vector_record_count,
                    "pruned_backup_ids": list(bk_res.pruned_backup_ids),
                    "skipped_unreadable_ids": _warn_unreadable(bk_res.skipped_unreadable_ids),
                },
                as_json=as_json,
                title="Memory Backup Created",
            )
            return 0

        if mcmd == "verify":
            pw = _read_passphrase(from_stdin=bool(args.passphrase_stdin))
            ver = mgr.verify_backup(Path(args.backup_dir), pw)
            emit(
                {
                    "ok": ver.ok,
                    "backup_id": ver.backup_id,
                    "primary_record_count": ver.primary_record_count,
                    "vector_record_count": ver.vector_record_count,
                    "primary_generation_id": ver.primary_generation_id,
                    "vector_generation_id": ver.vector_generation_id,
                },
                as_json=as_json,
                title="Memory Backup Verification",
            )
            return 0 if ver.ok else 1

        if mcmd == "restore":
            pw = _read_passphrase(from_stdin=bool(args.passphrase_stdin))
            rs_res = mgr.restore_backup(
                Path(args.backup_dir),
                pw,
                confirmation=str(args.confirm),
            )
            emit(
                {
                    "ok": True,
                    "backup_id": rs_res.backup_id,
                    "restored_primary_count": rs_res.restored_primary_count,
                    "restored_vector_count": rs_res.restored_vector_count,
                    "active_key_version": rs_res.active_key_version,
                },
                as_json=as_json,
                title="Memory Backup Restored",
            )
            return 0

        if mcmd == "restore-rollback":
            rolled_back = mgr.rollback_interrupted_restore(confirmation=str(args.confirm))
            emit(
                {"ok": True, "action": "restore-rollback", "files_rolled_back": rolled_back},
                as_json=as_json,
                title="Interrupted Restore Rollback",
            )
            return 0

        if mcmd == "wipe":
            w_res = mgr.wipe(
                confirmation=str(args.confirm),
                include_backups=bool(args.include_backups),
                backups_dir=(app.paths.backups_dir / "memory") if args.include_backups else None,
            )
            update_copies_removed = remove_update_copies(app.paths.backups_dir)
            emit(
                {
                    "ok": True,
                    "mode": w_res.mode,
                    "removed_live_count": len(w_res.removed_live_files),
                    "removed_backup_count": len(w_res.removed_backup_dirs),
                    "removed_update_copies": update_copies_removed,
                    "backups_preserved": w_res.backups_preserved,
                    "external_copies_deleted": w_res.external_copies_deleted,
                    "physical_ssd_erasure_guaranteed": w_res.physical_ssd_erasure_guaranteed,
                    "notice": w_res.notice,
                },
                as_json=as_json,
                title="SAM Memory Wipe",
            )
            return 0

        emit({"ok": False, "error": f"Unknown memory command: {mcmd}"}, as_json=as_json,
             title="Memory Error")
        return 2
    finally:
        app.shutdown()
