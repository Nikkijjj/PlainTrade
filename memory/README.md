# memory/
职责：对话历史（会话 + 轮次），落**独立的** `data_files/chat.db`；只用于 UI 回放。
禁止：保存用户资产/收入/持仓；写 `plantrade.db`；import 上层模块；把历史回喂 prompt。
接口：`new_session(id/新建) / ensure_session / add_turn / list_sessions / get_session / delete_session`
