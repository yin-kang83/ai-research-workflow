"""一致性检查脚本的回归测试（离线，不访问网络）。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_consistency.py"
spec = importlib.util.spec_from_file_location("check_consistency", SCRIPT)
check_consistency = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(check_consistency)


def test_zenodo_token_reads_configured_file(monkeypatch, tmp_path):
    """密钥文件路径可配置：环境变量指定，不再依赖某台机器的绝对路径。"""
    key = tmp_path / "zenodo.txt"
    key.write_text("FILE-TOKEN-123\n", encoding="utf-8")
    monkeypatch.delenv("ZENODO_TOKEN", raising=False)
    monkeypatch.setenv("ZENODO_TOKEN_FILE", str(key))
    assert check_consistency.zenodo_token() == "FILE-TOKEN-123"


def test_zenodo_token_env_var_wins(monkeypatch, tmp_path):
    key = tmp_path / "zenodo.txt"
    key.write_text("FILE-TOKEN-123\n", encoding="utf-8")
    monkeypatch.setenv("ZENODO_TOKEN", "ENV-TOKEN")
    monkeypatch.setenv("ZENODO_TOKEN_FILE", str(key))
    assert check_consistency.zenodo_token() == "ENV-TOKEN"


def test_zenodo_token_unreadable_file_raises_clear_error(monkeypatch, tmp_path):
    """配了却读不到时要给清晰错误，而不是静默返回空串。"""
    monkeypatch.delenv("ZENODO_TOKEN", raising=False)
    monkeypatch.setenv("ZENODO_TOKEN_FILE", str(tmp_path / "missing.txt"))
    with pytest.raises(check_consistency.TokenNotConfigured) as exc:
        check_consistency.zenodo_token()
    assert "ZENODO_TOKEN" in str(exc.value)


def test_zenodo_token_has_no_machine_specific_default(monkeypatch):
    """默认不得指向特定机器；什么都没配时返回空串（公开记录可匿名读）。"""
    source = SCRIPT.read_text(encoding="utf-8")
    assert "Zenodo-KEY.txt" not in source
    assert "E:\\_keys" not in source
    monkeypatch.delenv("ZENODO_TOKEN", raising=False)
    monkeypatch.delenv("ZENODO_TOKEN_FILE", raising=False)
    assert check_consistency.zenodo_token() == ""


def test_gitee_commit_verdict_reports_real_difference():
    """Gitee main 与本地 commit 不同就要报差异，不能写死 OK。"""
    verdict = check_consistency.gitee_commit_verdict("a" * 40, "b" * 40)
    assert verdict.startswith("DIFF")
    assert "OK" not in verdict
    assert check_consistency.gitee_commit_verdict("a" * 40, "a" * 40) == "MATCH"


def test_gitee_commit_verdict_when_not_reachable():
    """访问不到时要说清未校验，不能谎报 OK。"""
    verdict = check_consistency.gitee_commit_verdict("a" * 40, "")
    assert "未校验" in verdict
    assert "OK" not in verdict
