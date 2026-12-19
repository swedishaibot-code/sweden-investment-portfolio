"""Lightweight session-based authentication for the Streamlit app.

Uses SHA-256 password hashing (no plain-text passwords in code).
For production deployment on Streamlit Community Cloud, you can override or add users
via `.streamlit/secrets.toml` under `[users]`.
"""

import hashlib
import hmac
import streamlit as st

# Default accounts:
# - xuan / Hangzhou_123
# - user / Test123
DEFAULT_USERS_SHA256 = {
    "xuan": "065118407ce81d0443ad20e9e260551ddcc718aeba549fd8f59115f7fce09456",
    "user": "d9b5f58f0b38198293971865a14074f59eba3e82595becbe86ae51f1d9f1f65e",
}


def _hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def _load_users() -> dict:
    users = DEFAULT_USERS_SHA256.copy()
    try:
        if "users" in st.secrets:
            for uname, val in st.secrets["users"].items():
                if isinstance(val, str) and len(val) == 64 and all(c in "0123456789abcdef" for c in val.lower()):
                    users[uname] = val.lower()
                else:
                    users[uname] = _hash_password(str(val))
    except Exception:
        pass
    return users


def verify_credentials(username: str, password: str) -> bool:
    users = _load_users()
    uname = username.strip()
    if uname not in users:
        return False
    expected = users[uname]
    actual = _hash_password(password)
    return hmac.compare_digest(actual, expected)


def require_login() -> str:
    """Render a clean centered login gate. Returns the authenticated username once logged in."""
    if st.session_state.get("authenticated", False):
        return st.session_state.get("username", "")

    st.markdown(
        """
        <style>
        .login-header {
            text-align: center;
            margin-top: 2rem;
            margin-bottom: 1.5rem;
        }
        </style>
        <div class="login-header">
            <h1>🔐 瑞典 Avanza 被动指数基金配置与税务模拟器</h1>
            <p style="color: #666;">请输入账号和密码以继续访问</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    col_left, col_mid, col_right = st.columns([1, 1.2, 1])
    with col_mid:
        with st.form("login_form", clear_on_submit=False):
            username = st.text_input("用户名", placeholder="请输入用户名")
            password = st.text_input("密码", type="password", placeholder="请输入密码")
            submitted = st.form_submit_button("登录", use_container_width=True, type="primary")

            if submitted:
                if verify_credentials(username, password):
                    st.session_state["authenticated"] = True
                    st.session_state["username"] = username.strip()
                    st.rerun()
                else:
                    st.error("用户名或密码错误，请重试。")

        st.caption("提示：如在 Streamlit Cloud 部署，可通过 Secrets (`[users]`) 管理账号。")

    st.stop()


def render_logout_sidebar(username: str) -> None:
    """Display logged-in user and logout button at the top of the sidebar."""
    st.sidebar.success(f"👤 当前登录：**{username}**")
    if st.sidebar.button("退出登录", use_container_width=True):
        st.session_state["authenticated"] = False
        st.session_state["username"] = ""
        st.rerun()
    st.sidebar.markdown("---")
