# memory/
职责：对话历史（会话 + 轮次），落**独立的** `data_files/chat.db`；界面回放，并让追问继承标的。
禁止：保存用户资产/收入/持仓；写 `plantrade.db`；import 上层模块；把上一轮回答正文回喂 prompt。
接口：`new_session / ensure_session / add_turn / list_sessions / get_session / delete_session`；`referent.bind` 只回喂标的、上一轮用户原话和工具摘录。
`redaction.py` 在写入前清理用户问题及回答文案中的资产数字；证据、链接和图像保持原样，供历史回放。
