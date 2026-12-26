# Estúdio de Vídeos (canais dark): História em Dia e Pratikamente

Gera vídeos verticais (65 a 88 s) e longos (8:30 a 10:00) a partir dos artigos dos dois sites, com narração, imagens e animações simples sincronizadas à fala. Plano completo: documento “Estúdio de Vídeos para Canais Dark — Plano Definitivo”.

## Passo 1 — esqueleto e diagnóstico (este pacote)
1. Crie o repositório **público** `video-studio` na sua conta do GitHub (sem README).
2. Suba o conteúdo desta pasta:
   ```bash
   git init -b main && git add . && git commit -m "Passo 1: esqueleto" 
   git remote add origin https://github.com/EliasJr2021/video-studio.git
   git push -u origin main
   ```
3. *Settings › Actions › General › Workflow permissions*: **Read and write**.
4. *Settings › Secrets and variables › Actions*: se quiser, já crie `ANTHROPIC_API_KEY` (pode ser a mesma dos carrosséis).
5. *Actions › Diagnóstico (Doctor) › Run workflow* e abra o log da etapa **Diagnóstico**.

Esperado agora: configuração ✅, sites ✅, Anthropic ✅ (se criada) e o resto ⏳ pendente. Nada pago é executado.

## Passo 3 — voz de cada marca
1. *Actions › Amostras de voz › Run workflow*; no fim da página da execução, em **Artifacts**, baixe `amostras-voz`.
2. Ouça os `.wav` (8 vozes por marca: 4 femininas e 4 masculinas) e anote a escolhida.
3. Edite `voz.nome` em `brands/historia.yaml` e `brands/pratikamente.yaml` (ex.: `pt-BR-Chirp3-HD-Charon`).
4. Rode o **Diagnóstico**: deve aparecer ✅ `voz válida` para cada marca.

## Passo 4 — biblioteca de música e efeitos
1. *Actions › Baixar ativos › Run workflow*. O robô baixa as músicas de `assets/music/manifest.yaml` (gravações da Musopen no Wikimedia Commons), **confere a licença de cada arquivo pela API** (só CC0 ou domínio público), converte para MP3, gera efeitos e camadas de ambiente por síntese (sem IA) e grava tudo no repositório, com `assets/library.json` e o registro em `assets/LICENSES.md`.
2. Rode o **Diagnóstico**: deve aparecer ✅ `Biblioteca de ativos` com pelo menos 6 músicas.
3. Nos vídeos, a descrição leva o crédito da música (cortesia pedida pela Musopen).

## Passo 5 — roteiro do vídeo vertical
1. *Actions › Gerar roteiro › Run workflow*: escolha a marca (slug vazio = próximo da fila; **não** marque “registrar” nos testes).
2. Baixe o artefato `roteiro-<marca>` e leia `roteiro.md`: blocos de narração, imagem prevista, valor original, legenda e hashtags.
3. O motor lê o artigo pela API do site, varia a fórmula em relação aos vídeos anteriores, escreve com o Claude no tamanho certo, recusa roteiros que copiam o artigo (>20% em sequências de 8 palavras) ou se parecem com os anteriores, faz revisão independente e marca temas sensíveis como **exige decisão humana**.
4. Código de saída 3 (aviso amarelo) = roteiro salvo, mas precisa da sua decisão.

## Passo 6 — narração e tempos
1. *Gerar roteiro* agora salva o resultado em `producao/<marca>/<slug>/` (o slug aparece no log: "Artigo: …").
2. *Actions › Gerar narração*: marca + slug (+ "aprovado" se o roteiro exigir decisão humana).
3. Artefato `narracao-<marca>`: `narracao.mp3/.wav`, `tempos.json` (início/fim de cada bloco e palavra) e `relatorio.md` (duração, palavras/s medidas, velocidade sugerida).

## Passo 7 — imagens e plano de cenas
1. Rode *Gerar narração* (agora ela também salva `tempos.json` em `producao/`).
2. *Actions › Gerar cenas*: marca + slug (+ "aprovado" se o roteiro exigir decisão humana).
3. Artefato `cenas-<marca>`: `img_01…jpg` (1080×1920), `contato.jpg` (todas as imagens numa folha), `cenas.json` (imagem, movimento, texto de tela e palavras de cada cena, nos tempos da narração) e `relatorio.md`.
4. Cada imagem é conferida pelo Claude (sem texto, sem pessoas reais, sem violência, fiel ao briefing); se reprovada, tenta de novo e depois no provedor reserva; sem aprovação, vira cartão neutro (aviso amarelo). O gasto fica em `state/gastos.json` (limite diário e mensal em `studio.yaml`).

## Passo 8 — montagem do vídeo
*Actions › Produzir vídeo* (marca + slug, "aprovado" se o roteiro exigir) faz tudo numa execução: narração → imagens e cenas → vídeo.
Artefato `video-<marca>`: `video.mp4` (1080×1920, 30 fps, −14 LUFS), `thumb.jpg`, `quadros/` (amostras), relatórios e `contato.jpg`.
No vídeo: zoom/pan e transições suaves, texto de tela na palavra-âncora, legendas palavra a palavra, rótulo "Imagens geradas por IA" sempre visível, cartão final (marca + site), narração + música livre (atenuada sob a voz) + efeitos.
Com "guardar imagens" marcado, as imagens vão para `producao/<marca>/<slug>/imagens/` e novos testes não gastam imagens de novo.

## Estrutura
- `studio.yaml`: limites e regras globais (duração, orçamento, conformidade).
- `brands/*.yaml`: uma marca por arquivo (site, redes, voz, cadência, tema, séries).
- `studio/`: código (`config.py`, `doctor.py`).
- `assets/`: fontes (OFL), música CC0 e registro de licenças.
- `tests/`: `pip install -r requirements-dev.txt && python -m pytest -q`.

## Passo 9 — Controle de qualidade, aprovação e pacote de publicação

1. **QC automático** (`python -m studio.qc`): checa formato, duração, volume (LUFS), silêncios, rótulo de IA, revisão do roteiro e, com visão do Claude, legendas/imagens. Veredito: `aprovado_auto`, `revisar` ou `reprovado` (reprovado não vai para aprovação). Gera `qc.json` e `qc.md`.
2. **Aprovação**: no workflow *Produzir vídeo*, marque **enviar_para_aprovacao**. Abre uma Issue com o vídeo, o QC e o texto de publicação.
3. **Decisão** (só o dono do repositório): comente `/aprovar` ou `/rejeitar motivo`. Aprovar registra o artigo como usado e comenta o pacote (vídeo, miniatura, título, descrição). Rejeitar descarta o artigo.
4. A publicação é manual por enquanto (rótulo de IA ligado; não é conteúdo para crianças). Upload automático vem nos próximos passos.

O vídeo fica na branch `aprovacao` (sem histórico, só os 6 últimos).
