"""用户管理模块 — 注册、登录验证、自动登录"""

import os
import json
import hashlib
import uuid
from datetime import datetime
from typing import Optional, Tuple


class UserManager:
    """用户管理器：持久化存储用户凭据，支持注册、登录、自动登录"""

    def __init__(self, config_dir: str = None):
        if config_dir is None:
            config_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config")
        os.makedirs(config_dir, exist_ok=True)

        self._users_path = os.path.join(config_dir, "users.json")
        self._auto_login_path = os.path.join(config_dir, "auto_login.json")
        self._users: dict = {}
        self._load()

        # 确保默认 admin 账户存在
        self._ensure_default_admin()

    # ── 持久化 ──

    def _load(self):
        if os.path.exists(self._users_path):
            try:
                with open(self._users_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                self._users = data.get('users', {})
            except (json.JSONDecodeError, KeyError):
                self._users = {}

    def _save(self):
        with open(self._users_path, 'w', encoding='utf-8') as f:
            json.dump({'users': self._users}, f, indent=2, ensure_ascii=False)

    def _ensure_default_admin(self):
        if 'admin' not in self._users:
            self._users['admin'] = {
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

    def login(self, username: str, password: str) -> Tuple[bool, str, Optional[dict]]:
        """验证登录

        Returns:
            (成功, 消息, 用户信息dict或None)
        """
        username = username.strip()
        user = self._users.get(username)
        if user is None:
            return False, "用户名不存在", None

        if user['password_hash'] != self._hash_password(password):
            return False, "密码错误", None

        return True, "登录成功", {
            'username': username,
            'display_name': user.get('display_name', username),
            'created_at': user.get('created_at', ''),
        }

    # ── 自动登录 ──

    def get_auto_login(self) -> Optional[dict]:
        """获取自动登录信息，返回 None 表示不自动登录"""
        if os.path.exists(self._auto_login_path):
            try:
                with open(self._auto_login_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                if data.get('enabled') and data.get('username'):
                    username = data['username']
                    if username in self._users:
                        return {
                            'username': username,
                            'display_name': self._users[username].get('display_name', username),
                        }
            except (json.JSONDecodeError, KeyError):
                pass
        return None

    def set_auto_login(self, username: str, enabled: bool):
        """设置自动登录"""
        if enabled:
            data = {
                'enabled': True,
                'username': username,
                'updated_at': datetime.now().strftime('%Y-%m-%d %H:%M'),
            }
        else:
            data = {'enabled': False}
        with open(self._auto_login_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def clear_auto_login(self):
        """清除自动登录"""
        self.set_auto_login('', False)

    # ── 工具 ──

    def user_exists(self, username: str) -> bool:
        return username.strip() in self._users

    @property
    def user_count(self) -> int:
        return len(self._users)
