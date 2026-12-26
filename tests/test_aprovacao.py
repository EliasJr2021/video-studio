import json
import shutil
import subprocess
from pathlib import Path

import pytest

from studio import aprovacao, comando, config, estado, metadados, qc

ROOT = Path(__file__).resolve().parent.parent
STUDIO = config.load_studio(ROOT)


def plano():
    return {"marca": "pratikamente", "slug": "s1", "titulo": "O Enigma do Triângulo das Bermudas: De Lenda a Explicação Científica",
            "link_artigo": "https://x/a/", "legenda": "O Triângulo das Bermudas engole navios e aviões? Veja 3 explicações.",
            "hashtags": ["#A", "B", "#C"], "duracao_total_s": 82.5, "rotulo_ia": {"sempre_visivel": True},
            "cenas": [{"i": 1, "imagem_placeholder": False}]}


# ───── QC ─────
def sonda_ok(**kw):
    s = {"largura": 1080, "altura": 1920, "fps": 30.0, "vcodec": "h264", "acodec": "aac", "duracao": 82.5, "tamanho": 17e6}
    s.update(kw)
    return s


def nivel(itens, id_):
    return next(i["nivel"] for i in itens if i["id"] == id_)


def test_tecnico_ok_e_falhas():
    it = qc.checar_tecnico(Path("x"), STUDIO, sonda_=sonda_ok(), lufs=-14.0, sil=[])
    assert qc.veredito(it) == "aprovado_auto"
    it = qc.checar_tecnico(Path("x"), STUDIO, sonda_=sonda_ok(duracao=58.0), lufs=-14.0, sil=[])
    assert nivel(it, "duracao") == "falha" and qc.veredito(it) == "reprovado"
    it = qc.checar_tecnico(Path("x"), STUDIO, sonda_=sonda_ok(largura=720), lufs=-20.0, sil=[(30.0, 33.0)])
    assert nivel(it, "resolucao") == "falha" and nivel(it, "volume") == "aviso" and nivel(it, "silencios") == "aviso"


def test_conteudo_avisos():
    rot = {"revisao": {"veredito": "reter"}, "exige_humano": True, "pendencias": []}
    it = qc.checar_conteudo(rot, plano(), STUDIO)
    assert nivel(it, "revisao_roteiro") == "aviso" and nivel(it, "tema_sensivel") == "aviso"
    assert qc.veredito(it) == "revisar"
    ok = qc.checar_conteudo({"revisao": {"veredito": "ok"}, "exige_humano": False}, plano(), STUDIO)
    assert qc.veredito(ok) == "aprovado_auto"
    p = plano(); p["rotulo_ia"]["sempre_visivel"] = False
    assert qc.veredito(qc.checar_conteudo({"revisao": {"veredito": "ok"}}, p, STUDIO)) == "reprovado"


def test_visual_indisponivel_nao_bloqueia(monkeypatch):
    monkeypatch.setattr(qc.llm, "call_tool", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    f = ROOT / "README.md"
    assert qc.checar_visual([f], STUDIO)[0]["nivel"] == "aviso"
    monkeypatch.setattr(qc, "_bloco_img", lambda p: {"type": "text", "text": "img"})
    monkeypatch.setattr(qc.llm, "call_tool", lambda *a, **k: {"legendas_legiveis": True, "texto_cortado_ou_fora_da_tela": False, "imagem_problematica": True, "observacoes": ["mão deformada"]})
    it = qc.checar_visual([f], STUDIO)
    assert qc.veredito(it) == "reprovado"


# ───── metadados ─────
def test_metadados():
    brand = config.load_brands(ROOT)["pratikamente"]
    m = metadados.montar(plano(), brand, "Música: X")
    assert m["titulo"].startswith("O Triângulo das Bermudas engole") and len(m["titulo"]) <= 70
    assert m["youtube"]["selfDeclaredMadeForKids"] is False and m["youtube"]["containsSyntheticMedia"] is True
    assert m["tiktok"]["is_aigc"] is True and m["tiktok"]["privacy_level"] == "SELF_ONLY"
    assert "inteligência artificial" in m["descricao"] and "Música: X" in m["descricao"] and "#B" in m["hashtags"]


# ───── branch de aprovação (com repositório remoto local) ─────
def test_publicar_branch_sem_historico_e_com_poda(tmp_path):
    remoto = tmp_path / "remoto.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remoto)], check=True)
    pv = tmp_path / "v"
    pv.mkdir()
    (pv / "video.mp4").write_bytes(b"x" * 100)
    (pv / "thumb.jpg").write_bytes(b"t")
    for k in range(4):
        aprovacao.publicar_branch(pv, "m", f"s{k}", str(remoto), manter=2)
    clone = tmp_path / "c"
    subprocess.run(["git", "clone", "-q", "-b", aprovacao.BRANCH, str(remoto), str(clone)], check=True)
    log = subprocess.run(["git", "log", "--oneline"], cwd=clone, capture_output=True, text=True).stdout.strip().splitlines()
    assert len(log) == 1                                              # histórico recriado a cada envio
    assert sorted(p.name for p in (clone / "m").iterdir()) == ["s2", "s3"]   # só os 2 últimos


def test_corpo_issue_tem_comandos_e_marcador():
    qcj = {"veredito": "revisar", "itens": [{"id": "volume", "nivel": "aviso", "msg": "x"}]}
    pub = {"titulo": "T", "descricao": "D"}
    c = aprovacao.corpo_issue("dono/repo", plano(), pub, qcj, True)
    assert aprovacao.MARCADOR in c and "/aprovar" in c and "/rejeitar" in c and "Tema sensível" in c
    assert "raw.githubusercontent.com/dono/repo/aprovacao/pratikamente/s1/video.mp4" in c


# ───── comandos ─────
class FakeGh:
    repo = "dono/repo"

    def __init__(self):
        self.chamadas = []

    def comentar(self, n, t): self.chamadas.append(("comentar", n, t))
    def rotular(self, n, add, rem): self.chamadas.append(("rotular", n, add, rem))
    def fechar(self, n, m="completed"): self.chamadas.append(("fechar", n, m))


def evento(corpo="/aprovar", autor="dono", labels=("video-pendente",), com_marcador=True, dono="dono", pr=False):
    body = f'{aprovacao.MARCADOR}{json.dumps({"marca": "pratikamente", "slug": "s1"})} -->\ntexto' if com_marcador else "sem"
    issue = {"number": 7, "labels": [{"name": l} for l in labels], "body": body}
    if pr:
        issue["pull_request"] = {}
    return {"action": "created", "issue": issue, "comment": {"body": corpo, "user": {"login": autor}}, "repository": {"owner": {"login": dono}}}


@pytest.fixture
def raiz(tmp_path):
    shutil.copytree(ROOT / "brands", tmp_path / "brands")
    shutil.copy(ROOT / "studio.yaml", tmp_path / "studio.yaml")
    pr = tmp_path / "producao/pratikamente/s1"
    pr.mkdir(parents=True)
    (pr / "roteiro.json").write_text(json.dumps({"formula": {"arquetipo": "a", "gancho": "g", "ritmo": "r", "tema_visual": "t"},
                                                 "roteiro": {"blocos": [{"narracao": "um dois"}, {"narracao": "três"}]}}))
    (pr / "publicacao.json").write_text(json.dumps({"titulo": "T", "descricao": "D"}))
    return tmp_path


def test_aprovar_registra_e_fecha(raiz):
    gh = FakeGh()
    assert comando.executar(evento(), gh, raiz) == "aprovado"
    assert ("fechar", 7, "completed") in gh.chamadas
    est = estado.carregar("pratikamente", raiz)
    assert "s1" in est["usados"] and est["historico"][-1]["narracao"] == "um dois três"
    assert any("Aprovado" in c[2] for c in gh.chamadas if c[0] == "comentar")


def test_rejeitar_descarta_artigo(raiz):
    gh = FakeGh()
    assert comando.executar(evento("/rejeitar imagens fracas"), gh, raiz) == "rejeitado"
    est = estado.carregar("pratikamente", raiz)
    assert "s1" in est["usados"] and est["rejeitados"][0]["motivo"] == "imagens fracas"
    assert ("fechar", 7, "not_planned") in gh.chamadas


def test_so_o_dono_aprova(raiz):
    gh = FakeGh()
    assert comando.executar(evento(autor="intruso"), gh, raiz) == "negado"
    assert not estado.carregar("pratikamente", raiz)["usados"]
    assert not any(c[0] == "fechar" for c in gh.chamadas)


@pytest.mark.parametrize("kw", [dict(labels=()), dict(com_marcador=False), dict(corpo="oi, tudo bem?"), dict(pr=True)])
def test_eventos_ignorados(raiz, kw):
    gh = FakeGh()
    assert comando.executar(evento(**kw), gh, raiz) == "ignorado" and not gh.chamadas
