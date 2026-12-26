"""Passo 9c: trata os comentários /aprovar e /rejeitar nas Issues de vídeo (só o dono do repositório).

Roda no workflow `aprovacao.yml` (evento issue_comment). Lê GITHUB_EVENT_PATH, GITHUB_TOKEN e GITHUB_REPOSITORY.
/aprovar  → rótulo `video-aprovado`, registra o artigo como usado, comenta com o pacote de publicação e fecha a Issue.
/rejeitar [motivo] → rótulo `video-rejeitado`, marca o artigo como descartado (não volta à fila) e fecha a Issue.
"""
import json
import os
import re
import sys
from pathlib import Path

import requests

from . import aprovacao, config, estado

API = "https://api.github.com"


def analisar(evento: dict) -> dict | None:
    """Devolve {'acao','motivo','marca','slug','numero','autor'} ou None se o evento não é um comando válido."""
    if evento.get("action") != "created" or "pull_request" in evento.get("issue", {}):
        return None
    labels = {l["name"] for l in evento["issue"].get("labels", [])}
    m = re.match(r"\s*/(aprovar|rejeitar)\b\s*(.*)", evento["comment"]["body"], re.S)
    if not m or "video-pendente" not in labels:
        return None
    meta = re.search(re.escape(aprovacao.MARCADOR) + r"(\{.*?\}) -->", evento["issue"].get("body") or "")
    if not meta:
        return None
    d = json.loads(meta.group(1))
    return {"acao": m.group(1), "motivo": m.group(2).strip()[:300], "marca": d["marca"], "slug": d["slug"],
            "numero": evento["issue"]["number"], "autor": evento["comment"]["user"]["login"]}


def e_dono(evento: dict) -> bool:
    return evento["comment"]["user"]["login"].lower() == evento["repository"]["owner"]["login"].lower()


class Gh:
    def __init__(self, repo: str, token: str, api: str = API):
        self.repo, self.api = repo, api
        self.h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}

    def _req(self, metodo: str, caminho: str, **kw):
        r = requests.request(metodo, f"{self.api}/repos/{self.repo}{caminho}", headers=self.h, timeout=60, **kw)
        if r.status_code >= 300:
            raise RuntimeError(f"GitHub {metodo} {caminho}: HTTP {r.status_code} {r.text[:200]}")
        return r

    def comentar(self, n: int, texto: str):
        self._req("POST", f"/issues/{n}/comments", json={"body": texto})

    def rotular(self, n: int, add: list[str], remover: list[str]):
        self._req("POST", f"/issues/{n}/labels", json={"labels": add})
        for l in remover:
            requests.delete(f"{self.api}/repos/{self.repo}/issues/{n}/labels/{l}", headers=self.h, timeout=60)

    def fechar(self, n: int, motivo: str = "completed"):
        self._req("PATCH", f"/issues/{n}", json={"state": "closed", "state_reason": motivo})


def pacote_aprovado(repo: str, marca: str, slug: str, root: Path) -> str:
    pub = root / "producao" / marca / slug / "publicacao.json"
    if not pub.exists():       # a publicação fica só na branch de aprovação; baixamos o texto de lá se preciso
        r = requests.get(aprovacao.url_raw(repo, marca, slug, "publicacao.json"), timeout=60)
        dados = r.json() if r.ok else {}
    else:
        dados = json.loads(pub.read_text(encoding="utf-8"))
    video, thumb = (aprovacao.url_raw(repo, marca, slug, a) for a in ("video.mp4", "thumb.jpg"))
    linhas = ["✅ **Aprovado.**", "", f"- Vídeo: {video}", f"- Miniatura: {thumb}", ""]
    if dados:
        linhas += ["**YouTube (Shorts) e TikTok:** publique com o rótulo de conteúdo gerado por IA ligado e, no YouTube, «não é conteúdo para crianças».", "",
                   f"**Título:** {dados['titulo']}", "", "```", dados["descricao"], "```", ""]
    linhas.append("A publicação automática (YouTube privado e rascunho no TikTok) entra nos próximos passos; por enquanto, publique manualmente com este pacote.")
    return "\n".join(linhas)


def executar(evento: dict, gh: Gh, root: Path = config.ROOT) -> str:
    cmd = analisar(evento)
    if not cmd:
        return "ignorado"
    n = cmd["numero"]
    if not e_dono(evento):
        gh.comentar(n, f"⛔ @{cmd['autor']}: só o dono do repositório pode usar `/{cmd['acao']}`.")
        return "negado"
    est = estado.carregar(cmd["marca"], root)
    if cmd["acao"] == "aprovar":
        rj = root / "producao" / cmd["marca"] / cmd["slug"] / "roteiro.json"
        if rj.exists():
            d = json.loads(rj.read_text(encoding="utf-8"))
            estado.registrar(est, cmd["slug"], d["formula"], " ".join(b["narracao"] for b in d["roteiro"]["blocos"]))
            estado.salvar(cmd["marca"], est, root)
        gh.rotular(n, ["video-aprovado"], ["video-pendente"])
        gh.comentar(n, pacote_aprovado(gh.repo, cmd["marca"], cmd["slug"], root))
        gh.fechar(n, "completed")
        return "aprovado"
    if cmd["slug"] not in est["usados"]:
        est["usados"].append(cmd["slug"])
    est.setdefault("rejeitados", []).append({"slug": cmd["slug"], "motivo": cmd["motivo"]})
    estado.salvar(cmd["marca"], est, root)
    gh.rotular(n, ["video-rejeitado"], ["video-pendente"])
    gh.comentar(n, "🗑️ **Rejeitado.**" + (f" Motivo: {cmd['motivo']}" if cmd["motivo"] else "") + "\nO artigo não volta para a fila automática.")
    gh.fechar(n, "not_planned")
    return "rejeitado"


def main() -> int:
    evento = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    r = executar(evento, Gh(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]))
    print(r)
    return 0


if __name__ == "__main__":
    sys.exit(main())
