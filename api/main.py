"""FastAPI 入口：托管单个 HTML + 提供 /api/ask。

设计要点
--------
* 前端只拿 PlainBrief JSON，不做任何业务判断。
* pipeline 还没实现时返回 mock（MOCK_FALLBACK），让前端能独立开发。
* 图表以 base64 内嵌进 JSON，避免静态路径与 CORS 问题。
"""
from __future__ import annotations

import base64
import json as _json
import queue as _queue
import threading as _threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI  # type: ignore[import-not-found]
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse  # type: ignore[import-not-found]
from fastapi.staticfiles import StaticFiles  # type: ignore[import-not-found]
from pydantic import BaseModel  # type: ignore[import-not-found]

from api.sessions import router as sessions_router
from config.paths import frontend_dir
from config.settings import settings
from memory import chat_store

CST = timezone(timedelta(hours=8))
FRONTEND = frontend_dir()


def _warmup() -> None:
    """live 模式启动预热：后台抓今天的数据，失败不崩（前端会显示旧数据日期）。"""
    try:
        from data import refresh
        refresh.ensure_fresh(["news", "prices", "index", "board",
                              "announcements", "financials"], verbose=False)
    except Exception:                               # noqa: BLE001
        pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.mode == "live":
        _threading.Thread(target=_warmup, daemon=True).start()
    yield


app = FastAPI(title="PlainTrade", version="0.1.0", lifespan=lifespan)
app.include_router(sessions_router)      # D-24：/api/sessions 列表/详情/删除


class AskRequest(BaseModel):
    query: str
    as_of: str | None = None
    session_id: str | None = None      # D-24：历史对话靠它在服务端续上


def _now_as_of() -> str:
    """live 模式用当前时刻；回放模式用「今天」（当天公告不可见）。"""
    now = datetime.now(CST)
    return now.strftime("%Y-%m-%d %H:%M:%S") if settings.mode == "live" else now.strftime("%Y-%m-%d")


def _mock_brief(query: str) -> dict:
    """pipeline 未实现时的兜底，字段与 contracts/brief.py 完全一致。"""
    return {
        "task": "stock_outlook",
        "one_liner": "（mock）生意还在增长，但速度慢下来了，估值已经把较好的预期算进去了。",
        "stance_plain": "谨慎偏乐观",
        "confidence_plain": {"value": "大概六成",
                             "anchor": "六成约等于抛硬币偏一点，不是「很确定」"},
        "why": [{"point": "最新一期营收比去年同期多 12%，增速回落 3 个百分点。",
                 "evidence": ["e1"], "glossary_id": "t1"}],
        "charts": [{"spec": {"decision": "skip", "need_type": "no_attribution",
                             "chart_type": None, "data_ref": "",
                             "annotations": [], "caption": "",
                             "reason": "pipeline 未实现，暂不渲染图表"},
                    "image_path": ""}],
        "what_would_change_our_mind": ["下季度增速掉到 5% 以下"],
        "what_you_should_not_do": ["这不是让你买或卖。"],
        "glossary": [{"id": "t1", "term": "估值", "plain": "简单说就是贵不贵",
                      "analogy": "同样的铺子，租金越高回本越慢"}],
        "citations": ["（mock 数据，非真实来源）"],
        "audit": {"mode": "mock", "query": query, "note": "pipeline.run 尚未实现"},
    }


def _png_data_url(path: str) -> str:
    """把渲染好的 PNG 塞成 data URL，前端 <img src> 直接用。"""
    p = Path(path)
    if not p.exists():
        return ""
    return "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()


def _inline_images(brief) -> None:
    """响应前把 image_path 换成 base64，前端无需再取静态文件。"""
    for block in getattr(brief, "charts", []) or []:
        ip = getattr(block, "image_path", "")
        if ip and not ip.startswith("data:"):
            block.image_path = _png_data_url(ip)


def _resolve_session(sid: str | None) -> str:
    """带 session_id 就沿用（服务端缺失则补建），否则新开一个。"""
    if sid:
        got = chat_store.ensure_session(sid)
        if got:
            return got["id"]
    return chat_store.new_session()["id"]


def _save_turn(sid: str, query: str, brief) -> None:
    """会话落盘失败不能影响这次回答 —— 历史是附加价值，不是主链路。

    回答 payload 也要洗：用户可能把资产数字写进问题，回答再复述一遍，
    只脱敏用户原话而放过 payload，等于留了后门。
    """
    try:
        tokens = chat_store.asset_tokens(query)
        payload = chat_store.scrub(brief.model_dump(mode="json"), tokens)
        text = chat_store.scrub(brief.one_liner, tokens)
        chat_store.add_turn(sid, "user", query)
        chat_store.add_turn(sid, "assistant", text, payload)
    except Exception:                                   # noqa: BLE001
        pass


@app.get("/api/health")
def health() -> dict:
    from data import db
    return {"ok": True, "mode": settings.mode, "as_of": _now_as_of(),
            "latest_date": db.latest_data_date(),
            "db": str(settings.db_path), "db_exists": Path(settings.db_path).exists()}


@app.post("/api/ask")
def ask(req: AskRequest):
    """跑一次完整请求。失败时返回 ok=false + error，前端显示降级提示。"""
    as_of = req.as_of or _now_as_of()
    try:
        from pipeline.run import run                       # 延迟导入：避免启动即失败
        sid = _resolve_session(req.session_id)
        brief = run(req.query, as_of=as_of, session_id=sid)
        _inline_images(brief)
        _save_turn(sid, req.query, brief)
        return JSONResponse({"ok": True, "brief": brief.model_dump(mode="json"),
                             "as_of": as_of, "mode": settings.mode,
                             "session_id": sid})
    except NotImplementedError as e:
        return JSONResponse({"ok": True, "brief": _mock_brief(req.query),
                             "as_of": as_of, "mode": "mock",
                             "warning": f"pipeline 未实现：{e}"})
    except Exception as e:                                  # noqa: BLE001
        return JSONResponse({"ok": False, "error": f"{type(e).__name__}: {e}"},
                            status_code=500)


@app.post("/api/ask/stream")
def ask_stream(req: AskRequest):
    """流式：NDJSON，每行一个事件。

    事件类型：
      {"type":"stage","stage":"router","label":"正在理解你的问题…"}  ← 进度
      {"type":"brief","ok":true,"brief":{...},"as_of":...}            ← 最终结果
      {"type":"error","error":"..."}
    """
    as_of = req.as_of or _now_as_of()
    q: "_queue.Queue" = _queue.Queue()

    def _worker() -> None:
        def on_event(evt: dict) -> None:
            q.put(evt)
        try:
            from pipeline.run import run                   # 延迟导入
            sid = _resolve_session(req.session_id)
            brief = run(req.query, as_of=as_of, on_event=on_event, session_id=sid)
            _inline_images(brief)
            _save_turn(sid, req.query, brief)
            q.put({"type": "brief", "ok": True,
                   "brief": brief.model_dump(mode="json"),
                   "as_of": as_of, "mode": settings.mode, "session_id": sid})
        except Exception as e:                              # noqa: BLE001
            q.put({"type": "error", "error": f"{type(e).__name__}: {e}"})
        finally:
            q.put(None)                                     # 哨兵

    _threading.Thread(target=_worker, daemon=True).start()

    def gen():
        while True:
            item = q.get()
            if item is None:
                break
            yield _json.dumps(item, ensure_ascii=False) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@app.get("/")
def index() -> FileResponse:
    # no-cache：避免浏览器缓存旧版 index.html（迭代期前端经常改）
    return FileResponse(FRONTEND / "index.html",
                        headers={"Cache-Control": "no-cache"})


if FRONTEND.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND)), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)