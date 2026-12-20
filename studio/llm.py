"""Chamadas ao Claude com saída estruturada via ferramenta (sem tool_choice forçado, que o modelo atual não aceita)."""
import anthropic

from . import config

_client = None


def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic()    # usa ANTHROPIC_API_KEY
    return _client


def call_tool(system: str, content, tool_name: str, description: str, schema: dict, modelo: str | None = None,
              max_tokens: int = 16000, max_rounds: int = 3) -> dict:
    modelo = modelo or config.load_studio().modelo_claude
    tools = [{"name": tool_name, "description": description, "input_schema": schema}]
    messages = [{"role": "user", "content": content}]
    for _ in range(max_rounds):
        resp = client().messages.create(model=modelo, max_tokens=max_tokens, system=system, tools=tools, messages=messages)
        for bloco in resp.content:
            if bloco.type == "tool_use" and bloco.name == tool_name:
                return bloco.input
        messages = messages + [{"role": "assistant", "content": resp.content},
                               {"role": "user", "content": f"Registre agora o resultado chamando a ferramenta `{tool_name}`. Não responda em texto."}]
    raise RuntimeError(f"O modelo não chamou a ferramenta `{tool_name}` após {max_rounds} tentativas.")
