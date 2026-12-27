"""用户管理模块 — 注册、登录验证、自动登录"""

import os
import json
import hashlib
import hmac
from datetime import datetime
from typing import Optional, Tuple

from .login_session import LoginSession


class UserManager:
    """用户管理器：持久化存储用户凭据，支持注册、登录、自动登录"""

    DEFAULT_USERNAME = 'admin'

    def __init__(self, config_dir: str = None):
        if config_dir is None:
            from core.storage import USER_ROOT
            config_dir = USER_ROOT / "config"
        os.makedirs(config_dir, exist_ok=True)

        self._users_path = os.path.join(config_dir, "users.json")
        self._auto_login_path = os.path.join(config_dir, "auto_login.json")
        self.session = LoginSession(config_dir)
        self.session_saved = False
        self._users: dict = {}
        self._load()

        # 仅首次创建默认账号，不复活已删除的账号。
        if not os.path.exists(self._users_path):
            self.session.revoke()
            self._ensure_default_admin()

    # ── 持久化 ──

    def _load(self):
        self._users = {}
        try:
            with open(self._users_path, encoding="utf-8") as f:
                users = json.load(f).get("users")
            if isinstance(users, dict):
                self._users = users
                return True
        except (OSError, ValueError, AttributeError):
            pass
        return False

    def _save(self):
        with open(self._users_path, 'w', encoding='utf-8') as f:
            json.dump({'users': self._users}, f, indent=2, ensure_ascii=False)

    def _ensure_default_admin(self):
        if self.DEFAULT_USERNAME not in self._users:
            self._users[self.DEFAULT_USERNAME] = {
                'password_hash': self._hash_password('admin123'),
                'display_name': '管理员',
                'created_at': datetime.now().strftime('%Y-%m-%d %H:%M'),
            }
            self._save()

    # ── 密码哈希 ──

    @staticmethod
    def _hash_password(password: str) -> str:
        """SHA256 哈希密码"""
        return hashlib.sha256(password.encode('utf-8')).hexdigest()

    # ── 注册 ──

    def register(self, username: str, password: str, display_name: str = None) -> Tuple[bool, str]:
        """注册新用户

        Args:
            username: 用户名（字母数字下划线，3-20位）
            password: 密码（6-32位）
            display_name: 显示名称（可选）

        Returns:
            (成功, 消息)
        """
        username = username.strip()
        if not username:
            return False, "用户名不能为空"

        if len(username) < 2 or len(username) > 20:
            return False, "用户名长度应为 2-20 个字符"

        if not all(c.isalnum() or c in '_-' for c in username):
            return False, "用户名只能包含字母、数字、下划线和连字符"

        if not self._load():
            return False, "无法读取账号信息，请稍后再试"
        if username in self._users:
            return False, f"用户名 \"{username}\" 已被注册"

        if len(password) < 4 or len(password) > 32:
            return False, "密码长度应为 4-32 个字符"

        self._users[username] = {
            'password_hash': self._hash_password(password),
            'display_name': display_name or username,
            'created_at': datetime.now().strftime('%Y-%m-%d %H:%M'),
        }
        self._save()
        return True, f"注册成功！欢迎 {display_name or username}"

    # ── 登录验证 ──

    @staticmethod
    def _allowed(user):
        return (isinstance(user, dict) and isinstance(user.get("password_hash"), str)
                and user.get("enabled", True) is True and user.get("active", True) is True
                and not user.get("disabled") and not user.get("locked")
                and user.get("status", "active") == "active"
                and user.get("can_login", True) is True)

    def _identity(self, username):
        user = self._users[username]
        return {"username": username, "display_name": user.get("display_name", username),
                "created_at": user.get("created_at", "")}

    def login(self, username: str, password: str, *, auto_login=False) -> Tuple[bool, str, Optional[dict]]:
        username = username.strip()
        self.session_saved = False
        self._load()
        user = self._users.get(username)
        if user is None:
            return False, "用户名不存在", None
        if not self._allowed(user):
            return False, "账号不可用", None
        if not hmac.compare_digest(user["password_hash"].encode(), self._hash_password(password).encode()):
            return False, "密码错误", None

        if not self.session.revoke():
            return False, "无法撤销上次登录，请检查配置目录权限后重试", None
        if auto_login:
            self.session_saved = self.session.issue(username, user)
        return True, "登录成功", self._identity(username)

    def restore_session(self):
        self._load()
        username = self.session.restore(self._users)
        if username is None:
            return None
        if not self._allowed(self._users[username]):
            self.session.revoke()
            return None
        return self._identity(username)

    # 旧版 auto_login.json 只记录用户名，绝不作为登录凭据。

    def remembered_user(self) -> Optional[dict]:
        """读取旧版用户名偏好。"""
        if os.path.exists(self._auto_login_path):
            try:
                with open(self._auto_login_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                if data.get('enabled') and data.get('username'):
                    username = data['username']
                    if isinstance(username, str) and self._allowed(self._users.get(username)):
                        return self._identity(username)
            except (OSError, ValueError, TypeError, AttributeError):
                pass
        return None

    def remember_username(self, username: str, enabled: bool):
        """仅设置用户名偏好。"""
        if enabled:
            data = {
                'enabled': True,
                'username': username,
                'updated_at': datetime.now().strftime('%Y-%m-%d %H:%M'),
            }
        else:
            data = {'enabled': False}
        try:
            with open(self._auto_login_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except OSError:
            pass  # 用户名偏好不可写不影响认证

    set_auto_login = remember_username  # 旧版接口只记用户名

    def clear_auto_login(self):
        """清除自动登录"""
        self.remember_username('', False)
        self.session_saved = False
        return self.session.revoke()

    # ── 工具 ──

    def user_exists(self, username: str) -> bool:
        return username.strip() in self._users

    @property
    def user_count(self) -> int:
        return len(self._users)
