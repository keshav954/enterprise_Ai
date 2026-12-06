"""Admin CLI utilities for managing Enterprise AI Employee API keys without restarting the server.

Usage:
    python -m app.cli keys create --name "Customer A" [--admin] [--daily-limit 500]
    python -m app.cli keys list
    python -m app.cli keys revoke <id>
"""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from app.memory import memory_service


def _cmd_keys_create(args: argparse.Namespace) -> int:
    memory_service.init_db()
    rec = memory_service.create_api_key_record(
        name=args.name,
        is_admin=bool(args.admin),
        daily_request_limit=args.daily_limit,
    )
    role_label = "admin" if rec["is_admin"] else "user"
    limit_label = str(rec["daily_request_limit"]) if rec["daily_request_limit"] is not None else "default"
    print(f"Created API key #{rec['id']} for '{rec['name']}' (role={role_label}, daily_limit={limit_label})")
    print("IMPORTANT: Copy this API key now — it will NOT be stored or shown again:")
    print(rec["api_key"])
    return 0


def _cmd_keys_list(_args: argparse.Namespace) -> int:
    memory_service.init_db()
    rows = memory_service.list_api_key_records()
    if not rows:
        print("No managed API keys found in database.")
        return 0
    print(f"{'ID':<4} {'NAME':<24} {'ROLE':<8} {'STATUS':<10} {'HASH_PREFIX':<14} {'DAILY_LIMIT':<12} CREATED")
    for r in rows:
        role = "admin" if r["is_admin"] else "user"
        status = "active" if r["active"] else "revoked"
        limit_str = str(r["daily_request_limit"]) if r["daily_request_limit"] is not None else "default"
        print(
            f"{r['id']:<4} {str(r['name'])[:23]:<24} {role:<8} {status:<10} "
            f"{r['key_hash_prefix']:<14} {limit_str:<12} {r['created_at']}"
        )
    return 0


def _cmd_keys_revoke(args: argparse.Namespace) -> int:
    memory_service.init_db()
    res = memory_service.revoke_api_key_record(args.key_id)
    if res is None:
        print(f"Error: API key #{args.key_id} not found.", file=sys.stderr)
        return 1
    if res["already_revoked"]:
        print(f"API key #{res['id']} ('{res['name']}') was already revoked.")
    else:
        print(f"Revoked API key #{res['id']} ('{res['name']}').")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Enterprise AI Employee Admin CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    keys_parser = subparsers.add_parser("keys", help="Manage SQLite-hashed API keys without server restarts")
    keys_sub = keys_parser.add_subparsers(dest="keys_action", required=True)

    create_p = keys_sub.add_parser("create", help="Create a new API key (plaintext printed once)")
    create_p.add_argument("--name", required=True, help="Human-readable owner/customer label")
    create_p.add_argument("--admin", action="store_true", help="Grant administrator permissions to this key")
    create_p.add_argument(
        "--daily-limit",
        type=int,
        default=None,
        help="Optional per-key daily request cap override",
    )
    create_p.set_defaults(func=_cmd_keys_create)

    list_p = keys_sub.add_parser("list", help="List managed API keys (hashes only)")
    list_p.set_defaults(func=_cmd_keys_list)

    revoke_p = keys_sub.add_parser("revoke", help="Revoke an active API key by ID")
    revoke_p.add_argument("key_id", type=int, help="Numeric key ID from 'keys list'")
    revoke_p.set_defaults(func=_cmd_keys_revoke)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
