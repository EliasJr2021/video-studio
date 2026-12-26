"""Passo 9b: envia o vídeo para aprovação — publica os arquivos na branch `aprovacao` e abre uma Issue com /aprovar e /rejeitar.

  python -m studio.aprovacao --marca pratikamente --slug SLUG
Variáveis: GITHUB_TOKEN, GITHUB_REPOSITORY (dono/repositório). Só o dono do repositório aprova (ver studio/comando.py).
A branch `aprovacao` é recriada a cada envio (sem histórico) e guarda só os últimos vídeos, para o repositório não crescer.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import requests

from . import config, metadados

BRANCH = "aprovacao"
MANTER = 6
MARCADOR = "<!-- video-studio:"


def _git(cwd: Path, *args: str, extra: list[str] | None = None, check: bool = True) -> subprocess.CompletedProcess:
    cmd = ["git", "-c", "user.name=video-studio-bot", "-c", "user.email=bot@users.noreply.github.com", *(extra or []), *args]
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"git {args[0]} falhou: {r.stderr.strip()[-300:]}")
    return r


def publicar_branch(pasta_video: Path, marca: str, slug: str, remote: str, extra: list[str] | None = None, manter: int = MANTER,
                    arquivos=("video.mp4", "thumb.jpg", "publicacao.json", "qc.md")) -> None:
    """Coloca os arquivos em <marca>/<slug>/ na branch de aprovação e recria a branch sem histórico."""
    tmp = Path(tempfile.mkdtemp(prefix="aprov_"))
    try:
        _git(tmp, "init", "-q")
        _git(tmp, "remote", "add", "origin", remote)
        indice: list[dict] = []
        if _git(tmp, "fetch", "--depth", "1", "origin", BRANCH, extra=extra, check=False).returncode == 0:
            _git(tmp, "checkout", "-q", "FETCH_HEAD")
            if (tmp / "indice.json").exists():
                indice = json.loads((tmp / "indice.json").read_text(encoding="utf-8"))
        destino = tmp / marca / slug
        destino.mkdir(parents=True, exist_ok=True)
        for a in arquivos:
            if (pasta_video / a).exists():
                shutil.copy(pasta_video / a, destino / a)
        indice = [i for i in indice if (i["marca"], i["slug"]) != (marca, slug)]
        indice.append({"marca": marca, "slug": slug, "quando": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        for velho in indice[:-manter]:
            shutil.rmtree(tmp / velho["marca"] / velho["slug"], ignore_errors=True)
        indice = indice[-manter:]
        (tmp / "indice.json").write_text(json.dumps(indice, ensure_ascii=False, indent=1), encoding="utf-8")
        _git(tmp, "checkout", "-q", "--orphan", "nova")
        _git(tmp, "add", "-A")
        _git(tmp, "commit", "-q", "-m", f"aprovação: {marca}/{slug}")
        _git(tmp, "push", "-q", "-f", "origin", f"nova:{BRANCH}", extra=extra)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def url_raw(repo: str, marca: str, slug: str, arquivo: str) -> str:
    return f"https://raw.githubusercontent.com/{repo}/{BRANCH}/{marca}/{slug}/{arquivo}"


def corpo_issue(repo: str, plano: dict, pub: dict, qc: dict, exige_humano: bool) -> str:
    m, s = plano["marca"], plano["slug"]
    linhas = [f"{MARCADOR}{json.dumps({'marca': m, 'slug': s})} -->",
              f"## {plano['titulo']}", "",
              f"[![miniatura]({url_raw(repo, m, s, 'thumb.jpg')})]({url_raw(repo, m, s, 'video.mp4')})", "",
              f"▶️ **[Assistir ao vídeo]({url_raw(repo, m, s, 'video.mp4')})** · duração {plano['duracao_total_s']:.0f} s · artigo: {plano.get('link_artigo', '')}", ""]
    if exige_humano:
        linhas += ["> ⚠️ **Tema sensível:** o roteiro pede decisão humana. Leia o roteiro e confira os fatos antes de aprovar.", ""]
    linhas += ["### Controle de qualidade", ""]
    ic = {"ok": "✅", "aviso": "⚠️", "falha": "❌"}
    linhas += [f"- {ic[i['nivel']]} **{i['id']}**: {i['msg']}" for i in qc["itens"]]
    linhas += ["", "### Texto de publicação", "", f"**Título:** {pub['titulo']}", "", "```", pub["descricao"], "```", "",
               "### Decisão (só o dono do repositório)", "",
               "Comente **`/aprovar`** para liberar a publicação ou **`/rejeitar motivo`** para descartar.", ""]
    return "\n".join(linhas)


def criar_issue(repo: str, token: str, titulo: str, corpo: str, labels: list[str], api: str = "https://api.github.com") -> dict:
    r = requests.post(f"{api}/repos/{repo}/issues", headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                      json={"title": titulo, "body": corpo, "labels": labels}, timeout=60)
    if r.status_code >= 300:
        raise RuntimeError(f"não foi possível abrir a Issue (HTTP {r.status_code}): {r.text[:200]}")
    return r.json()


def executar(marca: str, slug: str, root: Path = config.ROOT, base: Path | None = None) -> int:
    repo, token = os.getenv("GITHUB_REPOSITORY", ""), os.getenv("GITHUB_TOKEN", "")
    if not repo or not token:
        print("❌ GITHUB_REPOSITORY/GITHUB_TOKEN ausentes (só funcionam dentro do GitHub Actions).")
        return 1
    base = base or root / "out"
    brands = config.load_brands(root)
    pv = base / "video" / marca / slug
    plano = json.loads((base / "cenas" / marca / slug / "cenas.json").read_text(encoding="utf-8"))
    roteiro = json.loads((root / "producao" / marca / slug / "roteiro.json").read_text(encoding="utf-8"))
    qc = json.loads((pv / "qc.json").read_text(encoding="utf-8"))
    if qc["veredito"] == "reprovado":
        print("❌ vídeo reprovado no controle de qualidade; não será enviado.")
        return 4
    info = json.loads((pv / "audio_info.json").read_text(encoding="utf-8")) if (pv / "audio_info.json").exists() else {}
    pub = metadados.montar(plano, brands[marca], info.get("credito", ""))
    (pv / "publicacao.json").write_text(json.dumps(pub, ensure_ascii=False, indent=1), encoding="utf-8")
    auth = "Authorization: Basic " + __import__("base64").b64encode(f"x-access-token:{token}".encode()).decode()
    publicar_branch(pv, marca, slug, f"https://github.com/{repo}.git", extra=["-c", f"http.extraheader={auth}"])
    exige = bool(roteiro.get("exige_humano"))
    labels = ["video-pendente", f"marca:{marca}"] + (["revisao-humana"] if exige else [])
    issue = criar_issue(repo, token, f"[vídeo] {brands[marca].nome} · {pub['titulo']}", corpo_issue(repo, plano, pub, qc, exige), labels)
    print(f"✅ Issue aberta: {issue['html_url']}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--marca", required=True)
    ap.add_argument("--slug", required=True)
    a = ap.parse_args(argv)
    return executar(a.marca, a.slug)


if __name__ == "__main__":
    sys.exit(main())
