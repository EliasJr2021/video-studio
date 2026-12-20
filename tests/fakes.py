"""Auxiliares de teste: artigo, roteiro e Claude simulados."""
import copy


def artigo_texto(n=60) -> str:
    return "\n".join(f"Parágrafo {i} do artigo descreve o fato número {i} com detalhes próprios e únicos sobre o tema {i}." for i in range(n))


def blocos(prefixo="p", n=15, palavras=11):
    funcoes = ["gancho", "promessa"] + ["corpo"] * (n - 4) + ["virada", "fecho"]
    return [{"funcao": f, "narracao": " ".join(f"{prefixo}{i}w{k}" for k in range(palavras)),
             "visual": {"tipo": "imagem", "descricao_en": "a calm landscape", "texto_tela": "", "ancora": f"{prefixo}{i}w0"}}
            for i, f in enumerate(funcoes)]


def roteiro_dict(prefixo="p", n=15, palavras=11, sens="baixa", **extra):
    d = {"serie": "Explicado em 60 segundos", "blocos": blocos(prefixo, n, palavras),
         "valor_original": [{"tipo": "linha_do_tempo", "descricao": "ordem dos fatos"}],
         "sensibilidade": sens, "risco": {"nivel": "baixo", "motivos": []},
         "legenda": "Um fato curioso em poucos segundos.", "hashtags": ["#ciencia"], "citacoes": []}
    d.update(extra)
    return copy.deepcopy(d)


def revisao_dict(veredito="ok", sensivel=False, **extra):
    d = {"veredito": veredito, "motivos": [], "problemas_fidelidade": [], "correcoes": [], "tema_sensivel": sensivel}
    d.update(extra)
    return d


class FakeClaude:
    """Substitui llm.call_tool: devolve respostas em fila por ferramenta e guarda o que recebeu."""

    def __init__(self, roteiros=None, revisoes=None):
        self.fila = {"registrar_roteiro": list(roteiros or []), "registrar_revisao": list(revisoes or [])}
        self.chamadas = []

    def __call__(self, system, content, tool_name, description, schema, **kw):
        self.chamadas.append((tool_name, system, content))
        fila = self.fila[tool_name]
        return fila.pop(0) if len(fila) > 1 else fila[0]
