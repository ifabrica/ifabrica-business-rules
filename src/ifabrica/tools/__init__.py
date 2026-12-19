"""Implementação das ferramentas MCP (chamada pelo servidor e pelos testes)."""

from ifabrica.tools.aprovar import aprovar_regra, rejeitar_regra
from ifabrica.tools.common import require_writable
from ifabrica.tools.consultar import consultar_regras
from ifabrica.tools.diff import diff_regras
from ifabrica.tools.historico import historico_regra
from ifabrica.tools.impacto import impacto_regra
from ifabrica.tools.propor import propor_regra
from ifabrica.tools.validar import validar_alteracao

__all__ = [
    "aprovar_regra",
    "consultar_regras",
    "diff_regras",
    "historico_regra",
    "impacto_regra",
    "propor_regra",
    "rejeitar_regra",
    "require_writable",
    "validar_alteracao",
]
