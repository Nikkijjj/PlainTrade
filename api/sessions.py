"""历史对话 API（D-24）：列表 / 详情 / 删除。

单独成文件是为了守住「单文件 ≤200 行」；挂载点在 api/main.py 的 include_router。
"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from memory import chat_store

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


@router.get("")
def sessions(limit: int = 30) -> dict:
    """左侧历史列表：标题 + 轮数 + 更新时间，按最近活动倒序。"""
    return {"ok": True, "sessions": chat_store.list_sessions(limit)}


@router.get("/{sid}")
def session_detail(sid: str):
    got = chat_store.get_session(sid)
    if got is None:
        return JSONResponse({"ok": False, "error": "会话不存在"}, status_code=404)
    return {"ok": True, "session": got}


@router.delete("/{sid}")
def session_delete(sid: str) -> dict:
    return {"ok": chat_store.delete_session(sid)}
