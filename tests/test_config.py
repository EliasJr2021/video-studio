import copy
import shutil
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from studio import config

ROOT = Path(__file__).resolve().parent.parent


def test_repo_configs_are_valid():
    studio = config.load_studio()
    brands = config.load_brands()
    assert set(brands) == {"historia", "pratikamente"}
    assert studio.limites.vertical_min_s > 60 and studio.limites.vertical_max_s <= 90
    assert studio.conformidade.rotulos_ia_obrigatorios and not studio.conformidade.feito_para_criancas
    assert brands["historia"].selecao == "datas" and brands["pratikamente"].selecao == "artigos"
    for b in brands.values():
        assert brands[b.id].tom and 1.5 <= b.voz.palavras_por_s <= 3.5
        assert b.site.startswith("https://") and b.cadencia.vertical_por_dia >= 1


def _copy_root(tmp_path):
    shutil.copytree(ROOT / "brands", tmp_path / "brands")
    shutil.copy(ROOT / "studio.yaml", tmp_path / "studio.yaml")
    return tmp_path


def test_invalid_vertical_window_rejected():
    with pytest.raises(ValidationError):
        config.Limites(vertical_min_s=55.0)          # TikTok exige mais de 60 s
    with pytest.raises(ValidationError):
        config.Limites(vertical_max_s=95.0)          # acima do teto seguro do Reels
    with pytest.raises(ValidationError):
        config.Limites(longo_min_s=300.0)            # abaixo de 8:00


def test_compliance_locks():
    with pytest.raises(ValidationError):
        config.Conformidade(rotulos_ia_obrigatorios=False)
    with pytest.raises(ValidationError):
        config.Conformidade(musica_gerada_por_ia=True)


def test_brand_validation(tmp_path):
    root = _copy_root(tmp_path)
    p = root / "brands" / "historia.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8"))

    bad = copy.deepcopy(data); bad["site"] = "http://inseguro.com"
    p.write_text(yaml.dump(bad, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValidationError):
        config.load_brands(root)

    bad = copy.deepcopy(data); bad["cadencia"]["horario_vertical"] = "25:99"
    p.write_text(yaml.dump(bad, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValidationError):
        config.load_brands(root)

    bad = copy.deepcopy(data); bad["cadencia"]["dias_longos"] = ["tue"]       # 2 longos por semana, 1 dia
    p.write_text(yaml.dump(bad, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValidationError):
        config.load_brands(root)

    bad = copy.deepcopy(data); bad["id"] = "outra"
    p.write_text(yaml.dump(bad, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValueError, match="deve ser igual"):
        config.load_brands(root)


def test_claude_model_env_override(monkeypatch):
    monkeypatch.setenv("CLAUDE_MODEL", "claude-haiku-5-5")
    assert config.load_studio().modelo_claude == "claude-haiku-5-5"
