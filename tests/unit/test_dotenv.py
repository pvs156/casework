import subprocess
from pathlib import Path

from casework.config import ROOT, load_dotenv


def write(tmp_path, text):
    p = tmp_path / ".env"
    p.write_text(text, encoding="utf-8")
    return p


def test_loads_values_handles_quotes_comments_and_export(tmp_path, monkeypatch):
    for k in ("CW_A", "CW_B", "CW_C", "CW_D"):
        monkeypatch.delenv(k, raising=False)
    p = write(tmp_path, '# comment\nCW_A=plain\nCW_B="quoted value"\nexport CW_C=exported\nCW_D=trail # note\n\nnot a pair\n')
    loaded = load_dotenv(p)
    import os

    assert loaded == ["CW_A", "CW_B", "CW_C", "CW_D"]
    assert (os.environ["CW_A"], os.environ["CW_B"], os.environ["CW_C"], os.environ["CW_D"]) == ("plain", "quoted value", "exported", "trail")


def test_real_environment_wins_and_blank_placeholders_never_mask_a_key(tmp_path, monkeypatch):
    import os

    monkeypatch.setenv("CW_X", "from-host")
    monkeypatch.setenv("CW_Y", "")
    monkeypatch.delenv("CW_Z", raising=False)
    p = write(tmp_path, "CW_X=from-file\nCW_Y=filled\nCW_Z=\n")
    assert load_dotenv(p) == ["CW_Y"]  # empty host value is treated as unset; a blank file value is skipped
    assert os.environ["CW_X"] == "from-host" and os.environ["CW_Y"] == "filled" and "CW_Z" not in os.environ


def test_missing_file_is_fine_and_values_are_never_returned(tmp_path, monkeypatch):
    assert load_dotenv(tmp_path / "nope.env") == []
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    names = load_dotenv(write(tmp_path, "GROQ_API_KEY=gsk_secretvalue123\n"))
    assert names == ["GROQ_API_KEY"] and all("gsk_" not in n for n in names)


def test_env_file_is_git_ignored_and_not_tracked():
    root = Path(ROOT)
    if not (root / ".git").exists():
        return
    ignored = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=root).returncode == 0
    tracked = subprocess.run(["git", "ls-files", "--error-unmatch", ".env"], cwd=root, capture_output=True).returncode == 0
    assert ignored and not tracked
