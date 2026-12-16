from core.storage import _portable_paths
from core.user_manager import UserManager


def test_existing_windows_folders_are_preferred(tmp_path):
    local, docs = tmp_path / "AppData", tmp_path / "Documents"
    root, data = _portable_paths(str(local), str(docs), tmp_path / "app")
    assert root == local / "声速测量实验"
    assert data == docs / "声速测量实验"
    assert not list((root / "config").iterdir())
    assert not list(data.iterdir())


def test_permission_denied_at_login_and_save(tmp_path, monkeypatch):
    from pathlib import Path

    local = tmp_path / "AppData"
    docs = tmp_path / "Documents"
    mkdir = Path.mkdir

    def deny_system_paths(path, *args, **kwargs):
        if local in path.parents or docs in path.parents:
            raise PermissionError("access denied")
        return mkdir(path, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", deny_system_paths)
    root, data = _portable_paths(str(local), str(docs), tmp_path / "app")
    assert root == tmp_path / "app" / "本机数据"
    assert data == root / "实验记录"
    user = UserManager(root / "config")
    assert user.register("student", "test-only")[0]
    assert UserManager(root / "config").login("student", "test-only")[0]
    (data / "example.csv").write_text("test", encoding="utf-8")


def test_existing_directory_denied_does_not_retry_forever(tmp_path, monkeypatch):
    import os
    from pathlib import Path

    local = tmp_path / "AppData"
    denied = local / "声速测量实验" / "config"
    denied.mkdir(parents=True)
    attempts = []
    original_open = os.open

    def deny_create(path, flags, *args, **kwargs):
        if Path(path).parent == denied and flags & os.O_CREAT:
            attempts.append(path)
            raise PermissionError("access denied")
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", deny_create)
    monkeypatch.setattr("tempfile.TMP_MAX", 3)
    root, _ = _portable_paths(str(local), "", tmp_path / "app")
    assert root == tmp_path / "app" / "本机数据"
    assert len(attempts) == 1
    assert not list((root / "config").iterdir())


def test_missing_windows_locations_never_write_to_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    root, data = _portable_paths(None, "", tmp_path / "app")
    assert (root / "config").is_dir() and data.is_dir()
    assert not (tmp_path / "声速测量实验").exists()
