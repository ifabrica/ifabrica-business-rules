"""Neo4j (grafo de dependências). Consultas de impacto — Fase 2."""

from __future__ import annotations

from typing import Any

from ifabrica.config import Settings
from ifabrica.errors import ErrorCode, IfabricaError

_DIRECT_CYPHER = """
MATCH (r:Rule {code: $code})-[rel:DEPENDS_ON|OVERRIDES|CONFLICTS_WITH]-(n:Rule)
RETURN DISTINCT n.code AS code,
       type(rel) AS relationship,
       startNode(rel) = r AS outgoing,
       rel.since_version AS since_version,
       rel.condition AS condition,
       rel.reason AS reason
ORDER BY code, relationship
"""

_TRANSITIVE_CYPHER = """
MATCH p = (r:Rule {code: $code})-[:DEPENDS_ON|OVERRIDES|CONFLICTS_WITH*1..{depth}]-(n:Rule)
WHERE n <> r
RETURN DISTINCT n.code AS code,
       length(p) AS depth,
       [rel IN relationships(p) | type(rel)] AS relationships
ORDER BY depth, code
"""


def get_driver(settings: Settings) -> Any:
    try:
        from neo4j import GraphDatabase

        driver = GraphDatabase.driver(
            settings.neo4j_url,
            auth=(settings.neo4j_user, settings.neo4j_password),
            connection_timeout=settings.neo4j_connect_timeout,
        )
        driver.verify_connectivity()
        return driver
    except Exception as exc:
        raise IfabricaError(
            ErrorCode.GRAPH_UNAVAILABLE, f"não foi possível conectar ao Neo4j: {exc}"
        ) from exc


def impact_of_rule(rule_code: str, depth: int, settings: Settings) -> dict[str, Any]:
    """Retorna dependências diretas e transitivas (até `depth` hops) da regra."""
    depth = max(1, min(int(depth), 5))
    driver = get_driver(settings)
    try:
        with driver.session() as session:
            direct = [dict(record) for record in session.run(_DIRECT_CYPHER, code=rule_code)]
            transitive = [
                dict(record)
                for record in session.run(_TRANSITIVE_CYPHER.replace("{depth}", str(depth)), code=rule_code)
            ]
    except IfabricaError:
        raise
    except Exception as exc:
        raise IfabricaError(ErrorCode.GRAPH_UNAVAILABLE, f"falha na consulta ao Neo4j: {exc}") from exc
    finally:
        driver.close()
    return {"rule_code": rule_code, "depth": depth, "direct": direct, "transitive": transitive}
