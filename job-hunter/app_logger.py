from __future__ import annotations

import logging as std_logging
from logging import Logger
from pathlib import Path
from typing import Optional, Dict, Any

# 日志目录
LOG_DIR = Path("logs")
LOG_DIR.mkdir(exist_ok=True)

# 日志文件
APP_LOG_FILE = LOG_DIR / "app.log"
MODEL_LOG_FILE = LOG_DIR / "model_calls.log"


def _init_root_logger() -> None:
    """
    初始化全局 logging 配置，只在第一次调用时执行。
    """
    logger = std_logging.getLogger()
    if logger.handlers:
        # 已经配置过了，避免重复添加 handler
        return

    logger.setLevel(std_logging.INFO)

    # 控制台输出
    console_handler = std_logging.StreamHandler()
    console_format = std_logging.Formatter(
        "[%(asctime)s] [%(levelname)s] %(name)s - %(message)s"
    )
    console_handler.setFormatter(console_format)

    # 应用级别日志文件
    file_handler = std_logging.FileHandler(APP_LOG_FILE, encoding="utf-8")
    file_format = std_logging.Formatter(
        "[%(asctime)s] [%(levelname)s] %(name)s - %(message)s"
    )
    file_handler.setFormatter(file_format)

    logger.addHandler(console_handler)
    logger.addHandler(file_handler)


def get_logger(name: str = "app") -> Logger:
    """
    获取一个带统一配置的 Logger。
    """
    _init_root_logger()
    return std_logging.getLogger(name)


def log_model_call(
    prompt: str,
    response: Optional[str],
    *,
    ok: bool,
    model_name: str,
    extra: Optional[Dict[str, Any]] = None,
    error: Optional[str] = None,
) -> None:
    """
    专门记录模型调用日志，写入 model_calls.log。
    """
    _init_root_logger()
    logger = std_logging.getLogger("model")

    # 独立的文件 handler，只写模型调用日志
    if not any(isinstance(h, std_logging.FileHandler) and h.baseFilename.endswith(str(MODEL_LOG_FILE))  # type: ignore[attr-defined]
               for h in logger.handlers):
        fh = std_logging.FileHandler(MODEL_LOG_FILE, encoding="utf-8")
        fh.setFormatter(std_logging.Formatter(
            "[%(asctime)s] [%(levelname)s] %(name)s - %(message)s"
        ))
        logger.addHandler(fh)

    status = "OK" if ok else "FAIL"
    prompt_preview = prompt[:200].replace("\n", " ")
    resp_preview = (response or "")[:200].replace("\n", " ")

    msg = f"[{status}] model={model_name} prompt={prompt_preview!r} resp_len={len(response or '')}"
    if error:
        msg += f" error={error!r}"
    if extra:
        msg += f" extra={extra!r}"

    if ok:
        logger.info(msg)
    else:
        logger.error(msg)


import json
from logging.handlers import RotatingFileHandler

SEARCH_STATE_LOG_FILE = LOG_DIR / "search_state.log"


def get_search_state_logger() -> Logger:
    """
    专门用于记录 search_agent / auto_apply 的状态演进（JSON 行日志）
    """
    _init_root_logger()
    logger = std_logging.getLogger("search_state")

    # 避免重复添加 handler
    if any(
        isinstance(h, RotatingFileHandler)
        and getattr(h, "baseFilename", "").endswith(str(SEARCH_STATE_LOG_FILE))
        for h in logger.handlers
    ):
        return logger

    logger.setLevel(std_logging.INFO)

    fh = RotatingFileHandler(
        SEARCH_STATE_LOG_FILE,
        maxBytes=5 * 1024 * 1024,  # 5MB
        backupCount=5,
        encoding="utf-8",
    )

    # 只写 message，本身就是 JSON
    fh.setFormatter(std_logging.Formatter("%(message)s"))

    logger.addHandler(fh)
    logger.propagate = False
    return logger


def log_search_state(
    *,
    site_key: str,
    action: str,
    stage: str,
    prev_raw: Optional[str] = None,
    new_raw: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """
    结构化记录 search_agent 的状态变化（一行一条 JSON）

    action: INIT / STEP / NEED_INIT / END / STOP
    stage: before / after
    """
    logger = get_search_state_logger()

    record = {
        "site_key": site_key,
        "action": action,
        "stage": stage,
        "prev_raw": prev_raw,
        "new_raw": new_raw,
        "extra": extra or {},
    }

    logger.info(json.dumps(record, ensure_ascii=False))
