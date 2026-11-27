"""One-off index-only archival of approved dependency and unpublished alarm commits.

Does not edit worktree files. Keeps the previous tip under refs/codex/ for recovery.
"""
from pathlib import Path
import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FW = ROOT / "firmware"
BASE = "d0321fc6828e7e525c69b2f22a72141358d24249"
OLD = "b8ac285dc566e4cb5dcf1712a83169cd03310272"


def git(*args, data=None, env=None):
    return subprocess.run(["git", "-C", str(FW), *args], input=data, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout


def read(path):
    return (FW / path).read_text(encoding="utf-8")


def change(text, old, new):
    assert text.count(old) == 1, old[:80]
    return text.replace(old, new, 1)


def method(text, signature):
    start = text.index(signature)
    brace = text.index("{", start)
    depth, end = 1, brace + 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


def main():
    assert git("rev-parse", "HEAD").decode().strip() == OLD
    assert not git("diff", "--cached", "--name-only").strip()
    # Remove only this batch's alarm additions to archive the previously approved owner.
    header = read("main/app/ctrl_client.h")
    owner_h = change(header, "bool SendText(const char* json, uint32_t expected_generation = 0);\n    uint32_t connection_epoch() const { return generation_.load(); }", "bool SendText(const char* json);")
    source = read("main/app/ctrl_client.cc")
    owner_cc = change(source, '#include "alarm_controller.h"\n', "")
    owner_cc = change(owner_cc, '    if (dafeiyu::AlarmController::GetInstance().Ready()) {\n        cJSON_AddItemToArray(caps, cJSON_CreateString("alarm.v1"));\n    }\n', "")
    owner_cc = change(owner_cc, "bool CtrlClient::SendText(const char* json, uint32_t expected_generation)", "bool CtrlClient::SendText(const char* json)")
    owner_cc = change(owner_cc, " || (expected_generation && expected_generation != generation)", "")
    owner_cc = change(owner_cc, '    const bool alarm = cJSON_IsString(type) && std::strcmp(type->valuestring, "alarm.sync") == 0;\n    if (alarm && IsCurrent(generation)) {\n        dafeiyu::AlarmController::GetInstance().Submit(data, len, generation);\n    }\n', "")
    owner_cc = change(owner_cc, "!pong && !alarm && IsCurrent", "!pong && IsCurrent")
    lifecycle = read("scripts/tests/fixtures/ctrl_client/lifecycle.cc")
    owner_test = change(lifecycle, '#include "alarm_controller.h"\n', "")
    start = owner_test.index("namespace dafeiyu {")
    end = owner_test.index("#include <vector>", start)
    owner_test = owner_test[:start] + owner_test[end:]
    start = owner_test.index('    Emit("{\\\"type\\\":\\\"alarm.sync')
    end = owner_test.index("    // Bounded, nonblocking enqueue", start)
    owner_test = owner_test[:start] + owner_test[end:]
    ui = git("show", BASE + ":main/ui/dafeiyu_ui.cc").decode("utf-8")
    ui = change(ui, '#include "night_display.h"\n', '#include "night_display.h"\n#include "alarm_controller.h"\n')
    ui = change(ui, "        self->UpdateNightDisplay();", "        self->UpdateAlarmBanner();\n        self->UpdateNightDisplay();")
    ui = change(ui, "app.IsPttRequested() ||\n", "app.IsPttRequested() || app.AwaitingVoiceReply() ||\n")
    marker = "// ---------------- 触摸 / 手势 ----------------"
    ui = change(ui, marker, method(read("main/ui/dafeiyu_ui.cc"), "void DafeiyuUi::UpdateAlarmBanner()") + "\n\n" + marker)
    ui_h = git("show", BASE + ":main/ui/dafeiyu_ui.h").decode("utf-8")
    ui_h = change(ui_h, "    void UpdateNightDisplay();", "    void UpdateNightDisplay();\n    void UpdateAlarmBanner();\n    lv_obj_t* alarm_banner_ = nullptr;\n    lv_obj_t* alarm_time_ = nullptr;\n    lv_obj_t* alarm_label_ = nullptr;")
    descriptor, index_name = tempfile.mkstemp(prefix="alarm-archive-", dir=FW / ".git")
    os.close(descriptor)
    Path(index_name).unlink()
    env = {**os.environ, "GIT_INDEX_FILE": index_name}
    commits = []
    parent = BASE

    def stage(path, content=None):
        if content is None:
            content = read(path)
        if isinstance(content, str):
            content = content.encode("utf-8")
        blob = git("hash-object", "-w", "--stdin", data=content).decode().strip()
        git("update-index", "--add", "--cacheinfo", "100644", blob, path, env=env)

    def commit(message):
        nonlocal parent
        tree = git("write-tree", env=env).decode().strip()
        parent = git("commit-tree", tree, "-p", parent, data=(message + "\n").encode()).decode().strip()
        commits.append((parent, message))

    try:
        git("read-tree", BASE, env=env)
        stage("main/app/ctrl_client.h", owner_h)
        stage("main/app/ctrl_client.cc", owner_cc)
        stage("scripts/tests/fixtures/ctrl_client/lifecycle.cc", owner_test)
        for path in ("scripts/tests/fixtures/ctrl_client/fake_platform.h", "scripts/tests/test_dafeiyu_ctrl_client.py"):
            stage(path)
        commit("feat(control): archive approved bounded owner and lifecycle regression")
        for path in ("main/application.cc", "main/application.h"):
            stage(path)
        commit("fix(application): arbitrate approved local alarm audio focus")
        stage("main/app/ctrl_client.h", header)
        api = change(owner_cc, method(owner_cc, "bool CtrlClient::SendText("), method(source, "bool CtrlClient::SendText("))
        stage("main/app/ctrl_client.cc", api)
        for path in ("main/app/alarm_controller.cc", "main/app/alarm_controller.h", "main/app/alarm_model.h", "main/app/night_display.h", "scripts/tests/test_dafeiyu_alarm.py", "scripts/tests/fixtures/ptt/application_stub.h"):
            stage(path)
        for path in sorted((FW / "scripts/tests/fixtures/alarm").glob("*")):
            if path.is_file():
                stage(path.relative_to(FW).as_posix())
        stage("main/assets/extra/alarm_tone.bin", (FW / "main/assets/extra/alarm_tone.bin").read_bytes())
        commit("feat(alarm): add bounded NVS scheduler, epoch API and fixed tone")
        stage("main/CMakeLists.txt")
        commit("build: register approved local alarm controller")
        stage("main/app/ctrl_client.cc", source)
        stage("main/ui/dafeiyu_ui.cc", ui)
        stage("main/ui/dafeiyu_ui.h", ui_h)
        stage("scripts/tests/fixtures/ctrl_client/lifecycle.cc", lifecycle)
        commit("feat(alarm): bind control snapshots and large stop banner")
        stage("main/main.cc")
        commit("fix(main): initialize local alarms before control hello")
        git("update-ref", "refs/codex/alarm-before-dependency-order", OLD)
        branch = git("symbolic-ref", "HEAD").decode().strip()
        git("update-ref", branch, parent, OLD)
        git("read-tree", parent)  # Align index only; preserves every worktree file.
        for sha, message in commits:
            print(sha, message)
    finally:
        Path(index_name).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
