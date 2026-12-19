#!/usr/bin/env python3
"""Carrega as regras do projeto-exemplo no PostgreSQL configurado.

Uso: uv run python scripts/seed-demo.py [--reset] [--no-embed] [diretório-de-regras]
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ifabrica.config import get_settings
from ifabrica.errors import IfabricaError
from ifabrica.storage.seed import seed_rules

DEFAULT_RULES_DIR = Path(__file__).resolve().parent.parent / "examples" / "ecommerce-demo" / "rules"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rules_dir", nargs="?", type=Path, default=DEFAULT_RULES_DIR)
    parser.add_argument("--reset", action="store_true", help="Trunca as tabelas antes de carregar.")
    parser.add_argument("--no-embed", action="store_true", help="Não gerar embeddings.")
    args = parser.parse_args()
    try:
        result = seed_rules(get_settings(), args.rules_dir, reset=args.reset, embed=not args.no_embed)
    except IfabricaError as exc:
        print(f"✗ {exc}")
        return 1
    print(
        f"✓ seed: {result['rules_total']} regras, {result['versions_total']} versões "
        f"({result['rules_inserted']} regras / {result['versions_inserted']} versões inseridas; "
        f"embedded={result['embedded']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
