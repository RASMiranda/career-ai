"""The public onboarding page's example files must load with the real loaders and authorize nothing."""

import json
from pathlib import Path

from jobscan import config, cv

PAGE = Path(__file__).resolve().parent.parent / "docs" / "onboarding" / "index.html"


def _files():
    text = PAGE.read_text(encoding="utf-8")
    return {f["path"]: f["text"] for f in json.loads(text.split("const F=", 1)[1].split(";const $=", 1)[0])}


def test_example_profile_loads_and_authorizes_nothing(tmp_path):
    (tmp_path / "config.yaml").write_text("{}\n", encoding="utf-8")
    for rel, text in _files().items():
        path = tmp_path / "profiles" / "new_name" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    cfg = config.load_config(tmp_path)
    profile = cfg["profiles"][0]
    auth = config.load_authorization(tmp_path, "new_name")
    assert auth["active"] is False
    assert auth["application_submission"]["master_switch"] is False
    assert profile["apply_config"]["mode"] == "manual"
    assert sorted(cv.catalog(tmp_path, profile)) == ["general"]
    assert config.recipient_problems(cfg)  # the placeholder address is refused until replaced
