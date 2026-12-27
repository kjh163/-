"""隔离账号与 Windows 当前用户 DPAPI，不读取真实配置。"""
import json
import secrets
import sys
from unittest.mock import Mock, patch

import pytest
from PyQt5.QtWidgets import QApplication, QMessageBox, QDialog

from core import login_session
from core.login_dialog import LoginDialog
from core.main_window import OfflineDemoDialog, PreviewWindow
from core.user_manager import UserManager


@pytest.fixture
def account(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("core.storage.USER_ROOT", tmp_path)
    folder = tmp_path / "config"
    manager = UserManager(folder)
    password = secrets.token_hex(12)
    assert manager.register("student", password)[0]
    yield manager, password, folder


@pytest.fixture
def signed(account):
    if sys.platform != "win32":
        pytest.skip("需要真实 Windows DPAPI")
    manager, password, folder = account
    assert manager.login("student", password, auto_login=True)[0]
    assert manager.session_saved
    return account


def test_opt_in_requires_password_and_is_independent_of_name(account):
    manager, password, folder = account
    manager.set_auto_login("student", True)
    dlg = LoginDialog()
    assert dlg.user_edit.text() == "student" and dlg.remember_check.isChecked()
    assert not dlg.auto_login_check.isChecked() and not dlg.pwd_edit.text()
    assert manager.restore_session() is None
    dlg.auto_login_check.click()
    with patch.object(OfflineDemoDialog, "exec_") as demo:
        assert not hasattr(dlg, "demo_btn")
        demo.assert_not_called()
    assert not dlg.logged_in_user and not list(folder.glob("session.*"))
    dlg.pwd_edit.setText(secrets.token_hex(8))
    with patch.object(QMessageBox, "warning") as warning:
        dlg._do_login()
        warning.assert_called_once()
    assert not list(folder.glob("session.*"))
    dlg.auto_login_check.click()
    dlg.pwd_edit.setText(password)
    dlg._do_login()
    assert dlg.result() == QDialog.Accepted
    assert not list(folder.glob("session.*"))


def test_unavailable_protection_allows_manual_only(account, monkeypatch):
    manager, password, folder = account
    monkeypatch.setattr(login_session, "_dpapi", Mock(side_effect=OSError()))
    dlg = LoginDialog()
    dlg.user_edit.setText("student")
    dlg.pwd_edit.setText(password)
    dlg.auto_login_check.click()
    with patch.object(QMessageBox, "information") as notice:
        dlg._do_login()
        notice.assert_called_once()
    assert dlg.result() == QDialog.Accepted and not dlg.pwd_edit.text()
    assert manager.restore_session() is None and not list(folder.glob("session.*"))


def test_restart_dpapi_and_logout(signed):
    manager, password, folder = signed
    session = manager.session
    assert len(session.verifier.read_bytes()) == 32
    token = login_session._dpapi(session.blob.read_bytes(), protect=False)
    assert password.encode() not in token
    for path in folder.iterdir():
        assert password.encode() not in path.read_bytes()
        assert json.loads(token)[2].encode() not in path.read_bytes()
    dlg = LoginDialog()
    with patch.object(dlg, "exec_", side_effect=AssertionError):
        assert dlg.authenticate(allow_auto=True)
    assert dlg.logged_in_user["username"] == "student" and not dlg.pwd_edit.text()
    w = PreviewWindow(offline=True, username="student")
    with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
        w._logout()
    assert not w.logout_requested and manager.restore_session()
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        w._logout()
    assert w.logout_requested and not list(folder.glob("session.*"))
    session.blob.write_bytes(login_session._dpapi(token, protect=True))
    assert manager.restore_session() is None
    with patch.object(LoginDialog, "exec_", return_value=QDialog.Rejected) as prompt:
        assert not LoginDialog().authenticate(allow_auto=False)
        prompt.assert_called_once()


@pytest.mark.parametrize("case", [
    "blob", "digest", "expired", "password", "disabled", "role", "permission", "delete", "corrupt"
])
def test_invalid_session_returns_to_manual_and_is_removed(signed, case, monkeypatch):
    manager, password, folder = signed
    session = manager.session
    if case in ("blob", "digest"):
        path = session.blob if case == "blob" else session.verifier
        data = bytearray(path.read_bytes())
        data[-1] ^= 1
        path.write_bytes(data)
    elif case == "expired":
        monkeypatch.setattr(login_session, "time", Mock(time=lambda: 4102444800))
    else:
        path = folder / "users.json"
        db = json.loads(path.read_text(encoding="utf8"))
        user = db["users"]["student"]
        if case == "delete":
            del db["users"]["student"]
        elif case == "password":
            user["password_hash"] = manager._hash_password(secrets.token_hex(12))
        elif case == "disabled":
            user["enabled"] = False
        elif case == "permission":
            user["can_login"] = False
        elif case == "role":
            user["role"] = "observer"
        path.write_text("{" if case == "corrupt" else json.dumps(db), encoding="utf8")
    with patch.object(LoginDialog, "exec_", return_value=QDialog.Rejected) as prompt:
        assert not LoginDialog().authenticate(allow_auto=True)
        prompt.assert_called_once()
    assert not list(folder.glob("session.*"))
    if case in ("password", "disabled", "delete", "permission", "corrupt"):
        assert not manager.login("student", password, auto_login=True)[0]


def test_switch_replaces_session_and_unchecked_cancels(signed):
    manager, password, folder = signed
    old = manager.session.blob.read_bytes()
    other = secrets.token_hex(12)
    assert manager.register("other", other)[0]
    assert manager.login("other", other, auto_login=True)[0]
    assert UserManager(folder).restore_session()["username"] == "other"
    manager.session.blob.write_bytes(old)
    assert not manager.restore_session()
    assert manager.login("student", password, auto_login=True)[0]
    assert manager.login("other", other)[0]
    assert not UserManager(folder).restore_session()
    assert not list(folder.glob("session.*"))
