# 瑞典 Avanza 被动指数基金配置与税务模拟器

## 本次更新（新增登录页面）
1. **新增独立登录模块 `auth.py`**：
   - 未登录时拦截访问，展示居中登录卡片。
   - 已预置两个账号（代码内仅存储 SHA-256 哈希，不存明文密码）：
     - `xuan` / `Hangzhou_123`
     - `user` / `Test123`（测试用户）
   - 登录后在左侧边栏顶部显示当前用户名，并提供 **「退出登录」** 按钮。
   - 后续部署到 Streamlit Cloud 时，支持通过 `.streamlit/secrets.toml` 的 `[users]` 字段直接覆盖或新增账号。

## 本地运行
```bash
pip install -r requirements.txt
streamlit run app.py
```
