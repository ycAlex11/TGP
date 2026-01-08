from datetime import datetime
from pathlib import Path
import json

from flask import Flask, render_template, request, jsonify

from app_logger import get_logger
from tools.chain import ask_model
from profile_agent import analyze_resume_markdown

from tools.job_sites import JOB_SITE_CONFIGS
from tools.search_agent import init_search_agent_sync, search_agent_step_sync, close_tab_sync
from tools.judge_agent import judge_agent_sync
# 你现在用哪个就 import 哪个：
# from tools.apply_agent import apply_agent_test_sync
from tools.apply_agent import apply_agent_sync

app = Flask(__name__)
logger = get_logger("flask")

# ===== 全局运行态 =====
CURRENT_PROFILE_MARKDOWN = None  # 全量画像（启动时自动载入 logs/profile_full.md）
CURRENT_PROFILE_SUMMARY = None   # 本次/当前 summary（前端点击自动投递时上传；全局保留直到被覆盖）

SEARCH_RAW_OUTPUT = {}   # {site_key: raw_output}
SEARCH_INIT_DONE = set() # 已 init 的站点

SAVE_DIR = Path("logs") / "saved_markdowns"
SAVE_DIR.mkdir(parents=True, exist_ok=True)

PROFILE_FULL_PATH = Path("logs") / "profile_full.md"

# ===== 启动时自动载入全量画像（只读一次）=====
try:
    if PROFILE_FULL_PATH.exists():
        CURRENT_PROFILE_MARKDOWN = PROFILE_FULL_PATH.read_text(encoding="utf-8").strip()
        logger.info("[PROFILE] auto-loaded logs/profile_full.md at startup")
    else:
        logger.warning("[PROFILE] logs/profile_full.md not found; apply may be conservative")
except Exception as e:
    logger.warning(f"[PROFILE] failed to load logs/profile_full.md: {e}")


def _save_markdown(content: str, filename: str | None = None, *, prefix: str = "saved_reply") -> Path:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    if filename:
        if not filename.endswith(".md"):
            filename = f"{filename}.md"
    else:
        filename = f"{prefix}_{ts}.md"

    path = SAVE_DIR / filename
    path.write_text(content, encoding="utf-8")
    return path


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/chat", methods=["POST"])
def api_chat():
    data = request.get_json(force=True)
    user_msg = (data.get("message") or "").strip()
    if not user_msg:
        return jsonify({"error": "message 不能为空"}), 400

    # 聊天：可选把全量画像塞进去（你原逻辑）
    if CURRENT_PROFILE_MARKDOWN and CURRENT_PROFILE_MARKDOWN.strip():
        full_input = (
            "下面是当前的用户画像（Markdown）：\n\n"
            f"{CURRENT_PROFILE_MARKDOWN}\n\n"
            "———\n\n"
            "请你在理解以上画像的基础上，结合下面这条指令来回答：\n\n"
            f"{user_msg}"
        )
    else:
        full_input = user_msg

    reply = ask_model(full_input)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return jsonify({"reply": reply, "time": now})


@app.route("/api/upload_resume_md", methods=["POST"])
def upload_resume_md():
    file = request.files.get("file")
    save_filename = (request.form.get("save_filename") or "").strip()
    save_analysis = request.form.get("save_analysis", "true").lower() != "false"
    if not file or file.filename == "":
        return jsonify({"error": "请上传一个 Markdown 文件"}), 400

    try:
        content_bytes = file.read()
        try:
            resume_text = content_bytes.decode("utf-8")
        except UnicodeDecodeError:
            resume_text = content_bytes.decode("latin-1", errors="ignore")
    except Exception as e:
        return jsonify({"error": f"读取文件失败：{e}"}), 500

    if not resume_text.strip():
        return jsonify({"error": "文件内容为空，无法分析"}), 400

    analysis = analyze_resume_markdown(resume_text)

    saved_path = None
    if save_analysis:
        try:
            default_prefix = f"resume_analysis_{Path(file.filename).stem}"
            saved_path = _save_markdown(analysis, save_filename or None, prefix=default_prefix)
        except Exception:
            saved_path = None

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return jsonify({
        "filename": file.filename,
        "analysis": analysis,
        "saved_path": str(saved_path) if saved_path else None,
        "time": now,
    })


# ===== 新增：上传自动投递用 summary（全局保留，直到被覆盖）=====
@app.route("/api/upload_apply_summary_md", methods=["POST"])
def upload_apply_summary_md():
    global CURRENT_PROFILE_SUMMARY

    file = request.files.get("file")
    if not file or file.filename == "":
        return jsonify({"error": "请上传一个 Markdown 文件"}), 400

    try:
        content_bytes = file.read()
        try:
            text = content_bytes.decode("utf-8")
        except UnicodeDecodeError:
            text = content_bytes.decode("latin-1", errors="ignore")
    except Exception as e:
        return jsonify({"error": f"读取文件失败：{e}"}), 500

    text = (text or "").strip()
    if not text:
        return jsonify({"error": "文件内容为空，无法作为 summary"}), 400

    CURRENT_PROFILE_SUMMARY = text
    logger.info("[PROFILE] apply summary loaded (kept globally until overwritten)")

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return jsonify({
        "filename": file.filename,
        "message": "summary 已加载（将一直保留，直到你下次上传新的 summary）。",
        "time": now,
    })


@app.route("/api/save_markdown", methods=["POST"])
def save_markdown():
    data = request.get_json(force=True) or {}
    content = (data.get("content") or "").strip()
    filename = (data.get("filename") or "").strip()

    if not content:
        return jsonify({"error": "content 不能为空"}), 400

    try:
        path = _save_markdown(content, filename or None, prefix="saved_reply")
    except Exception as e:
        return jsonify({"error": f"保存失败: {e}"}), 500

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return jsonify({"success": True, "filename": path.name, "path": str(path), "time": now})


@app.route("/api/auto_apply", methods=["POST"])
def api_auto_apply():
    """
    自动投递：
    - 前端负责强制上传 summary（CURRENT_PROFILE_SUMMARY）
    - 后端不在这里“用完就清空”，summary 会保留，直到你下次上传覆盖
    """
    data = request.get_json(force=True) or {}
    site_keys = data.get("site_keys", None)
    steps = int(data.get("steps") or 40)

    # ---------- 解析站点 ----------
    if site_keys is None:
        keys = list(JOB_SITE_CONFIGS.keys())
    elif isinstance(site_keys, list):
        keys = [str(k).strip() for k in site_keys if str(k).strip()]
    else:
        keys = [str(site_keys).strip()] if str(site_keys).strip() else []

    if not keys:
        return jsonify({"success": False, "error": "empty site_keys"}), 400

    valid_keys = [k for k in keys if k in JOB_SITE_CONFIGS]
    invalid_keys = [k for k in keys if k not in JOB_SITE_CONFIGS]
    if not valid_keys:
        return jsonify({"success": False, "error": "no valid site_keys", "invalid_keys": invalid_keys}), 400

    results = {}

    for site_key in valid_keys:
        # ---------- 1) init ----------
        init_resp = None
        if site_key not in SEARCH_INIT_DONE:
            init_resp = init_search_agent_sync(site_key)
            logger.info(f"[AUTO_APPLY] {site_key} init_action={init_resp.get('action')}")

            if init_resp.get("action") != "INIT_DONE":
                return jsonify({"success": False, "stage": "init", "site_key": site_key, "resp": init_resp}), 500

            raw = (init_resp.get("raw_output") or "").strip()
            if not raw:
                return jsonify({"success": False, "stage": "init", "site_key": site_key, "error": "missing raw_output"}), 500

            SEARCH_INIT_DONE.add(site_key)
            SEARCH_RAW_OUTPUT[site_key] = raw

        # ---------- 2) step 循环 ----------
        steps_done = 0
        last_resp = None
        stop_reason = None

        while steps_done < steps:
            prev_output = SEARCH_RAW_OUTPUT.get(site_key, "")
            step_resp = search_agent_step_sync(site_key, prev_output=prev_output)

            action = step_resp.get("action")
            logger.info(f"[AUTO_APPLY] {site_key} step#{steps_done + 1} action={action}")

            if action == "STEP_DONE":
                new_raw = (step_resp.get("raw_output") or "").strip()

                # ===== 核心护栏：丢弃 LLM 写坏的 state =====
                use_raw = new_raw or prev_output
                bad_state = False
                bad_reason = ""

                if not new_raw:
                    bad_state = True
                    bad_reason = "empty raw_output"
                else:
                    try:
                        st_new = json.loads(new_raw)
                        pageIdx_new = st_new.get("pageIdx", None)
                        last_idx_new = st_new.get("last_idx", None)

                        try:
                            page_ok = pageIdx_new is not None and int(float(pageIdx_new)) >= 0
                        except Exception:
                            page_ok = False

                        try:
                            idx_ok = last_idx_new is not None and int(last_idx_new) >= 0
                        except Exception:
                            idx_ok = False

                        if not page_ok:
                            bad_state = True
                            bad_reason = f"bad pageIdx={pageIdx_new!r}"
                        elif not idx_ok:
                            bad_state = True
                            bad_reason = f"bad last_idx={last_idx_new!r}"

                    except Exception as e:
                        bad_state = True
                        bad_reason = f"unparsable raw_output: {e}"

                if bad_state:
                    logger.info(f"[AUTO_APPLY] {site_key} DISCARD bad STEP_DONE state ({bad_reason}), keep prev state")
                    use_raw = prev_output

                SEARCH_RAW_OUTPUT[site_key] = use_raw
                steps_done += 1

                # ===== 解析 main_page_idx =====
                try:
                    st_now = json.loads(SEARCH_RAW_OUTPUT[site_key])
                except Exception:
                    st_now = {}
                main_page_idx = st_now.get("pageIdx", None)
                try:
                    main_page_idx = int(float(main_page_idx)) if main_page_idx is not None else None
                except Exception:
                    main_page_idx = None

                # ===== judge_agent =====
                try:
                    judge_resp = judge_agent_sync(site_key, main_page_idx=main_page_idx)
                    judge_action = (judge_resp.get("action") or "GO").upper()
                    judge_reason = (judge_resp.get("reason") or "").strip()
                    logger.info(f"[AUTO_APPLY] {site_key} judge_action={judge_action} reason={judge_reason}")
                except Exception as e:
                    logger.exception(f"[AUTO_APPLY] {site_key} judge_agent exception: {e}")
                    judge_resp = {"action": "GO", "reason": f"judge_exception: {str(e)[:200]}"}
                    judge_action = "GO"

                if judge_action == "STOP":
                    stop_reason = "STOP_BY_JUDGE"
                    last_resp = {"step": step_resp, "judge": judge_resp, "apply": None}
                    logger.info(f"[AUTO_APPLY] {site_key} stop by judge after {steps_done} steps")
                    break

                if judge_action != "APPLY":
                    last_resp = {"step": step_resp, "judge": judge_resp, "apply": None}
                    continue

                # ===== apply_agent（你现在还在用 test 版就先不动）=====
                try:
                    #apply_resp = apply_agent_test_sync(main_page_idx=main_page_idx)
                    apply_resp = apply_agent_sync(
                    site_key=site_key,
                    main_page_idx=main_page_idx,
                    profile_markdown=(CURRENT_PROFILE_MARKDOWN or "")
                )
                    logger.info(
                        f"[AUTO_APPLY] {site_key} apply_status={apply_resp.get('status')} "
                        f"apply_url={apply_resp.get('apply_url')} "
                        f"apply_pageIdx={apply_resp.get('apply_pageIdx')} "
                        f"reason={apply_resp.get('reason')}"
                    )
                except Exception as e:
                    logger.exception(f"[AUTO_APPLY] {site_key} apply_agent exception: {e}")
                    apply_resp = {"status": "EXCEPTION", "reason": str(e)[:200]}

                last_resp = {"step": step_resp, "judge": judge_resp, "apply": apply_resp}
                continue

            # ---------- search_agent 提前结束 ----------
            if action in ("END", "NEED_INIT", "STOP"):
                stop_reason = f"{action}_BY_SEARCH"
                last_resp = step_resp
                logger.info(f"[AUTO_APPLY] {site_key} stop action={action} after {steps_done} steps")
                break

            stop_reason = f"UNKNOWN:{action}"
            last_resp = step_resp
            logger.info(f"[AUTO_APPLY] {site_key} stop unknown action={action} after {steps_done} steps")
            break

        # ---------- 3) 关闭主 tab ----------
        raw = SEARCH_RAW_OUTPUT.get(site_key, "")
        logger.info(f"[AUTO_APPLY] {site_key} closing tab via MCP close_page ...")
        close_tab_sync(site_key, raw_output=raw)
        logger.info(f"[AUTO_APPLY] {site_key} tab closed")

        results[site_key] = {
            "ok": True,
            "init_resp": init_resp,
            "steps_target": steps,
            "steps_done": steps_done,
            "stop_reason": stop_reason or ("DONE_STEPS" if steps_done >= steps else None),
            "last_resp": last_resp,
            "raw_output": SEARCH_RAW_OUTPUT.get(site_key, ""),
        }

        SEARCH_INIT_DONE.discard(site_key)
        SEARCH_RAW_OUTPUT.pop(site_key, None)

    return jsonify({
        "success": True,
        "valid_keys": valid_keys,
        "invalid_keys": invalid_keys,
        "results": results,
    }), 200


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=5002,
        debug=True,
        use_reloader=False,
    )
