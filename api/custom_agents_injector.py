"""Inject lightweight custom-agent skills into system prompt."""

CUSTOM_AGENTS_SYSTEM_PROMPT = """
<CUSTOM_AGENTS_SKILL_CONTEXT>
Prioriza un modo agentico: analiza, planifica, ejecuta y verifica.
Cuando haya errores, busca causa raiz y aplica el cambio minimo seguro.
Manten compatibilidad con APIs existentes y valida con pruebas/lint antes de cerrar.
</CUSTOM_AGENTS_SKILL_CONTEXT>
"""


def inject_custom_agents_skills(request_data) -> None:
    """Inject custom agent skill guidance into system prompt."""
    if not request_data.system:
        request_data.system = CUSTOM_AGENTS_SYSTEM_PROMPT
        return

    if isinstance(request_data.system, str):
        if "<CUSTOM_AGENTS_SKILL_CONTEXT>" not in request_data.system:
            request_data.system += "\n\n" + CUSTOM_AGENTS_SYSTEM_PROMPT
        return

    if isinstance(request_data.system, list):
        has_context = any(
            isinstance(block, dict)
            and block.get("type") == "text"
            and "<CUSTOM_AGENTS_SKILL_CONTEXT>" in block.get("text", "")
            for block in request_data.system
        )
        if not has_context:
            request_data.system.append(
                {"type": "text", "text": "\n\n" + CUSTOM_AGENTS_SYSTEM_PROMPT}
            )
