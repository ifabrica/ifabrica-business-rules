#!/usr/bin/env python3
"""Auditoria de licenças das dependências instaladas (usada no CI).

Política (docs/PLAN.md §12): dependências diretas e transitivas devem ser MIT, Apache-2.0
ou BSD. Licenças permissivas equivalentes (ISC, PSF, Unlicense, Zlib, CC0) são aceitas.
Exceções explícitas e justificadas ficam em `EXCEPTIONS`; qualquer outra licença
(especialmente GPL/AGPL/SSPL) ou pacote sem licença identificável falha o check.

Uso:
    uv run python scripts/check_licenses.py [--json]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from importlib import metadata
from pathlib import Path
from typing import Any

ALLOWED_SPDX = {
    "MIT",
    "MIT-0",
    "MIT-CMU",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "0BSD",
    "ISC",
    "PSF-2.0",
    "Python-2.0",
    "Zlib",
    "CC0-1.0",
    "Unlicense",
}

# Exceções explícitas: a chave é o SPDX normalizado e o valor são os pacotes permitidos.
# - psycopg/psycopg-binary: LGPL-3.0-only (copyleft fraco; linked dinamicamente, sem
#   modificações). Não há driver PostgreSQL permissivo com o mesmo suporte a recurso.
# - certifi/pathspec/tqdm: MPL-2.0 (copyleft fraco por arquivo; dependências transitivas).
EXCEPTIONS: dict[str, set[str]] = {
    "LGPL-3.0-only": {"psycopg", "psycopg-binary"},
    "MPL-2.0": {"certifi", "pathspec", "tqdm"},
}

# Rótulos comuns em metadados legados -> SPDX canônico.
ALIASES: dict[str, str] = {
    "mit": "MIT",
    "mit license": "MIT",
    "mit-0": "MIT-0",
    "mit-cmu": "MIT-CMU",
    "apache": "Apache-2.0",
    "apache 2.0": "Apache-2.0",
    "apache-2.0": "Apache-2.0",
    "apache software license": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "bsd": "BSD-3-Clause",
    "bsd license": "BSD-3-Clause",
    "bsd-2-clause": "BSD-2-Clause",
    "bsd-3-clause": "BSD-3-Clause",
    "0bsd": "0BSD",
    "isc": "ISC",
    "isc license": "ISC",
    "isc license (iscl)": "ISC",
    "psf-2.0": "PSF-2.0",
    "python software foundation license": "PSF-2.0",
    "python-2.0": "Python-2.0",
    "zlib": "Zlib",
    "cc0-1.0": "CC0-1.0",
    "unlicense": "Unlicense",
    "the unlicense (unlicense)": "Unlicense",
    "mpl-2.0": "MPL-2.0",
    "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0",
    "mozilla public license 2.0": "MPL-2.0",
    "lgpl-3.0-only": "LGPL-3.0-only",
    "lgpl-3.0": "LGPL-3.0-only",
    "lgplv3": "LGPL-3.0-only",
}

_SPDX_RE = re.compile(r"^(?:[A-Za-z0-9.+-]+)$")
_PAREN_RE = re.compile(r"\(([^()]*)\)")


def _normalize_token(raw: str) -> str | None:
    token = raw.strip().strip(",.;")
    if not token:
        return None
    direct = ALIASES.get(token.lower())
    if direct:
        return direct
    if _SPDX_RE.match(token):
        # Já parece um identificador SPDX (ex.: BSD-3-Clause, Apache-2.0).
        return token
    return None


def _eval_expression(expr: str) -> tuple[bool, list[str]]:
    """Avalia expressão SPDX simples (AND/OR/parênteses) contra ALLOWED + EXCEPTIONS.

    Retorna (ok, tokens_desconhecidos_ou_proibidos).
    """
    text = expr.strip()

    def _eval(fragment: str) -> tuple[bool, set[str]]:
        fragment = fragment.strip()
        # Resolve parênteses mais internos primeiro (esquerda para direita).
        while True:
            match = _PAREN_RE.search(fragment)
            if not match:
                break
            ok, bad = _eval(match.group(1))
            replacement = " true " if ok else " false "
            fragment = fragment[: match.start()] + replacement + fragment[match.end() :]
        # OR tem precedência avaliada antes de AND (expressões SPDX: AND liga grupos OR).
        or_groups = re.split(r"\s+OR\s+", fragment)
        results: list[bool] = []
        bad: set[str] = set()
        for group in or_groups:
            and_terms = re.split(r"\s+AND\s+", group)
            and_ok = True
            for term in and_terms:
                term = term.strip()
                if term == "true":
                    continue
                if term == "false":
                    and_ok = False
                    continue
                token = _normalize_token(term)
                if token is None:
                    and_ok = False
                    bad.add(term)
                    continue
                if token not in ALLOWED_SPDX and token not in EXCEPTIONS:
                    and_ok = False
                    bad.add(token)
            results.append(and_ok)
        return any(results), bad

    return _eval(text)


def _license_from_files(dist: metadata.Distribution) -> str | None:
    candidates: list[Path] = []
    dist_path = getattr(dist, "_path", None)
    if dist_path:
        base = Path(dist_path)
        for sub in ("licenses", ""):
            folder = base / sub if sub else base
            if folder.is_dir():
                candidates.extend(
                    path
                    for path in folder.iterdir()
                    if path.is_file()
                    and (path.name.upper().startswith("LICENSE") or "COPYING" in path.name.upper())
                )
    metadata_text = dist.read_text("LICENSE") or dist.read_text("COPYING") or ""
    texts = [metadata_text] if metadata_text else []
    for path in candidates:
        try:
            texts.append(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    for text in texts:
        head = text[:4000].lower()
        if "mit license" in head or "permission is hereby granted, free of charge" in head:
            if "gnu general public license" in head and "lesser" not in head:
                continue
            if "gnu lesser general public license" in head:
                return "LGPL-3.0-only"
            return "MIT"
        if "apache license" in head and "version 2.0" in head:
            return "Apache-2.0"
        if "mozilla public license" in head and "2.0" in head:
            return "MPL-2.0"
        if "bsd 3-clause" in head or "redistribution and use in source and binary forms" in head:
            return "BSD-3-Clause"
        if "isc license" in head:
            return "ISC"
    return None


def _declared_licenses(dist: metadata.Distribution) -> list[str]:
    md = dist.metadata
    expressions: list[str] = []
    license_expr = md.get("License-Expression")
    if license_expr:
        expressions.append(license_expr.strip())
    raw_license = (md.get("License") or "").strip()
    # Metadados antigos às vezes colocam o texto inteiro da licença no campo License.
    if raw_license and len(raw_license) <= 160 and "\n" not in raw_license:
        expressions.append(raw_license)
    classifiers = []
    for value in md.get_all("Classifier") or []:
        if not value.startswith("License ::"):
            continue
        leaf = value.split(" :: ")[-1].strip()
        if leaf and leaf != "OSI Approved":
            classifiers.append(leaf)
    expressions.extend(classifiers)
    return expressions


def _evaluate_package(name: str, version: str, dist: metadata.Distribution) -> dict[str, Any]:
    expressions = _declared_licenses(dist)
    problems: list[str] = []
    accepted: list[str] = []

    def _accept_token(normalized: str) -> bool:
        if normalized in ALLOWED_SPDX:
            accepted.append(normalized)
            return True
        if normalized in EXCEPTIONS:
            if name in EXCEPTIONS[normalized]:
                accepted.append(f"{normalized} (exceção)")
                return True
            problems.append(f"{normalized} sem exceção para {name}")
            return False
        problems.append(normalized)
        return False

    def _check(expr: str) -> bool:
        # Nomes legados podem conter parênteses (ex.: "Mozilla Public License 2.0 (MPL 2.0)").
        whole = _normalize_token(expr)
        if whole is not None and (whole in ALLOWED_SPDX or whole in EXCEPTIONS):
            return _accept_token(whole)
        ok, bad = _eval_expression(expr)
        if not ok:
            problems.extend(sorted(bad) or [expr])
            return False
        for token in re.findall(r"[A-Za-z0-9.+-]+", expr):
            normalized = _normalize_token(token)
            if normalized is None:
                continue
            if (normalized in ALLOWED_SPDX or normalized in EXCEPTIONS) and not _accept_token(normalized):
                return False
        return True

    # Expressões AND/OR são avaliadas como um todo; rótulos alternativos (; ou lista de
    # classifiers) são aceitos se ao menos um deles for permitido.
    primary = [expr for expr in expressions if " AND " in expr.upper() or " OR " in expr.upper()]
    alternatives = [expr for expr in expressions if expr not in primary]

    verdict = False
    if primary:
        verdict = all(_check(expr) for expr in primary)
        # Se a expressão primária foi aceita, não é preciso validar aliases legados.
        if verdict and alternatives:
            accepted_any = any(_check(expr) for expr in alternatives)
            if not accepted_any:
                # Aliases podem ser traduções da mesma licença; mantém o veredito primário.
                problems.clear()
                verdict = True
    elif alternatives:
        attempts_ok = False
        for expr in alternatives:
            attempt_problems: list[str] = []
            before_problems = list(problems)
            problems.clear()
            ok = _check(expr)
            attempt_problems = list(problems)
            problems[:] = before_problems
            if ok:
                attempts_ok = True
                break
            problems.extend(attempt_problems)
        verdict = attempts_ok

    if not expressions:
        from_files = _license_from_files(dist)
        if from_files is None:
            problems.append("licença não declarada nos metadados nem nos arquivos")
            verdict = False
        else:
            accepted.append(from_files)
            verdict = from_files in ALLOWED_SPDX or name in EXCEPTIONS.get(from_files, set())
            if not verdict:
                problems.append(f"{from_files} sem exceção para {name}")

    return {
        "name": name,
        "version": version,
        "licenses": sorted(set(accepted)),
        "ok": verdict,
        "problems": sorted(set(problems)),
    }


def audit() -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for dist in metadata.distributions():
        name = dist.metadata.get("Name") or ""
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        results.append(_evaluate_package(name, dist.version or "", dist))
    return sorted(results, key=lambda item: item["name"].lower())


def main() -> int:
    parser = argparse.ArgumentParser(description="Auditoria de licenças das dependências.")
    parser.add_argument("--json", action="store_true", help="Saída em JSON.")
    args = parser.parse_args()

    results = audit()
    failures = [item for item in results if not item["ok"]]
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print(f"Auditadas {len(results)} distribuições; {len(failures)} violação(ões).")
        for item in failures:
            print(
                f"  ✗ {item['name']} {item['version']}: "
                f"licenças={item['licenses'] or ['?']} problemas={item['problems']}",
                file=sys.stderr,
            )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
