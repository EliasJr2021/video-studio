"""Gera amostras de voz (Chirp 3 HD, pt-BR) para você escolher a voz de cada marca e mede a velocidade de fala.

Pelo GitHub: Actions > Amostras de voz > Run workflow; baixe o artefato `amostras-voz` no fim da execução.
Local:       python -m studio.voz_amostras
Depois: edite `voz.nome` em brands/<marca>.yaml (ex.: pt-BR-Chirp3-HD-Charon).
"""
import os
import sys
from pathlib import Path

from . import tts

OUT = Path("out/amostras_voz")
PREFERIDAS = {
    "FEMALE": ["Kore", "Leda", "Aoede", "Zephyr", "Achernar", "Gacrux"],
    "MALE": ["Charon", "Fenrir", "Orus", "Puck", "Algenib", "Enceladus"],
}
TEXTOS = {
    "historia": ("Em 1912, um navio considerado inafundável partiu em sua primeira viagem. Poucos dias depois, a história "
                 "mudou para sempre. Neste vídeo, você vai conhecer o que realmente aconteceu, e por que esse episódio "
                 "ainda ensina tanto."),
    "pratikamente": ("Você já parou para pensar por que o céu é azul? A resposta envolve luz, átomos e um detalhe curioso "
                     "que a maioria das pessoas desconhece. Neste vídeo, vamos explicar de um jeito simples, e você vai "
                     "ver que a ciência está em todo lugar."),
}


def escolher(vozes: list[dict], por_genero: int = 4) -> list[tuple[str, str]]:
    """Seleciona até `por_genero` vozes Chirp 3 HD de cada gênero, priorizando as mais conhecidas."""
    chirp = [v for v in vozes if "Chirp3-HD" in v.get("name", "")]
    sel: list[tuple[str, str]] = []
    for genero in ("FEMALE", "MALE"):
        do_genero = {v["name"].split("-")[-1]: v["name"] for v in chirp if v.get("ssmlGender") == genero}
        ordem = [n for n in PREFERIDAS[genero] if n in do_genero] + sorted(n for n in do_genero if n not in PREFERIDAS[genero])
        sel += [(genero, do_genero[n]) for n in ordem[:por_genero]]
    return sel


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        tok = tts.token()
        vozes = tts.list_voices(tok)
    except tts.TTSError as e:
        print(f"❌ {e}")
        return 1
    selecionadas = escolher(vozes, int(os.getenv("VOZES_POR_GENERO", "4") or 4))
    if not selecionadas:
        print("❌ Nenhuma voz Chirp 3 HD encontrada para pt-BR.")
        return 1
    linhas = ["| Voz | Gênero | Marca | Duração | Palavras/s | Arquivo |", "|---|---|---|---|---|---|"]
    feitos = 0
    for genero, nome in selecionadas:
        curto = nome.split("-")[-1]
        for marca, texto in TEXTOS.items():
            try:
                wav = tts.synthesize(texto, nome, tok)
            except tts.TTSError as e:
                print(f"❌ {nome} ({marca}): {e}")
                continue
            dur = tts.wav_duration(wav)
            palavras = len(texto.split())
            arq = f"{marca}_{'F' if genero == 'FEMALE' else 'M'}_{curto}.wav"
            (OUT / arq).write_bytes(wav)
            linhas.append(f"| {nome} | {'feminina' if genero == 'FEMALE' else 'masculina'} | {marca} | {dur:.1f} s | {palavras / dur:.2f} | {arq} |")
            print(f"✅ {arq}: {dur:.1f} s · {palavras / dur:.2f} palavras/s", flush=True)
            feitos += 1
    (OUT / "resumo.md").write_text(
        "# Amostras de voz\n\n" + "\n".join(linhas) +
        "\n\nA velocidade (palavras por segundo) entra na fórmula do roteiro: palavras = velocidade × (duração − 6 s).\n",
        encoding="utf-8")
    print(f"\n{feitos} amostras em {OUT}/ (baixe pelo artefato `amostras-voz`).")
    return 0 if feitos else 1


if __name__ == "__main__":
    sys.exit(main())
