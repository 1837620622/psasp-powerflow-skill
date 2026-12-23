"""Scoped visual interaction with an identified PSASP window. No global input."""
from __future__ import annotations

from pathlib import Path
import time

from . import desktop as ui
from .common import Problem, check, fingerprint, inside, load, save


def observe(dest, options):
    check(set(options) <= {"hwnd", "region", "control"}, "观察只接受窗口和画布参数")
    state = ui.desktop("controls", {"hwnd": options.get("hwnd")}, dest)
    check(state["application"] == "psasp", "仅观察 PSASP")
    params = dict(options, hwnd=state["hwnd"], token=state["token"])
    photo = ui.desktop("capture_view", params, dest)
    save(dest / "controls.json", state)
    return dict(source="PSASP_WINDOW", hwnd=state["hwnd"], title=state["title"],
                file_version=state["file_version"], active=state["active"],
                enabled=state["enabled"], window_dpi=state["window_dpi"],
                window_rect=state["window_rect"], client_rect=state["client_rect"],
                view_rect=photo["view"]["rect"], view_sha256=photo["view"]["sha256"],
                screenshot_sha256=photo["screenshot"]["sha256"], ttl_seconds=ui.TOKEN_TTL,
                controls=state["controls"], menus=state["menus"], verified_simulation=False)


def translate(action, options, state, image):
    common = {"action", "wait_ms"}
    required = {"click_at": {"x", "y", "space"}, "click": {"control"},
                "invoke": {"control"}, "set_text": {"control", "value"},
                "select": {"control", "value"}, "menu": {"command"}}
    check(isinstance(action, str) and action in required, "未允许的窗口动作")
    fields = required[action]
    check(fields <= set(options) <= fields | common, "动作字段缺失或多余")
    params = {key: options[key] for key in fields}
    if action == "click_at":
        space = params.pop("space")
        check(space in ("view", "window"), "space 应与所看 PNG 一致，使用 view 或 window")
        rect = image["view"]["rect"] if space == "view" else [0, 0, state["width"], state["height"]]
        for i, key in enumerate(("x", "y")):
            value = ui._integer(params[key], key, 0, rect[i + 2] - 1)
            params[key] = value + rect[i]
        check(ui._within([params["x"], params["y"], 1, 1], state["client_rect"]),
              "只允许在已确认的客户区内点击")
    elif action == "menu":
        check(len([m for m in state["menus"] if m["command"] == params["command"]
                   and m["enabled"]]) == 1, "菜单项不存在或不可用")
    else:
        roles = {"set_text": "edit", "select": "combo"}
        check(any(c["control"] == params["control"] and c["enabled"] and
                  c["role"] == roles.get(action, "button") for c in state["controls"]),
              "未在这张观察图中找到对应的可用控件")
    return params


def act(src: Path, dest: Path, options):
    state = load(inside(src, "controls.json"))
    image = load(inside(src, "capture.json"))
    action = options.get("action")
    delay = ui._integer(options.get("wait_ms", 600), "wait_ms", 100, 5000)
    check(image["application"] == state["application"] == "psasp"
          and state["hwnd"] == image["hwnd"] and state["enabled"], "观察窗口不符或不可用")
    params = translate(action, options, state, image)
    focus = dict(hwnd=state["hwnd"], token=state["token"])
    if action == "click_at":
        before = dest / "before"
        before.mkdir()
        fresh = ui.desktop("capture_view", dict(focus, region=image["view"]["rect"]), before)
        source = "view" if options["space"] == "view" else "screenshot"
        check(fresh[source]["sha256"] == image[source]["sha256"],
              "画面内容变化，请重新观察后再点击")
    # Atomically consume a frame before dispatch. A timeout must never trigger a retry.
    lock = dest.parent / (".used-" + fingerprint([str(src), state["token"]]))
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        raise Problem("同一观察已消费，重新观察窗口后再操作") from None
    receipt = ui.desktop(action, dict(params, **focus, confirm=True), dest)
    save(dest / "receipt.json", receipt)
    result = dict(source="PSASP_WINDOW", action=action, receipt=receipt, retry=False,
                  verified_simulation=False, after_capture=False, next_action="observe")
    time.sleep(delay / 1000)
    try:
        snapshot = ui.desktop("capture_view", {"hwnd": state["hwnd"]}, dest)
        check(snapshot["pid"] == state["pid"] and
              snapshot["process_start_filetime"] == state["process_start_filetime"],
              "窗口进程已变化")
        result.update(after_capture=True, pixels_changed=(
            snapshot["screenshot"]["sha256"] != image["screenshot"]["sha256"]))
    except (OSError, ValueError, RuntimeError) as exc:
        result.update(warning=str(exc), next_action="list_windows")
    return result
