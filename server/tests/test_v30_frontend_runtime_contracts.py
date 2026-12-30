"""v30 契约锁：修复 v28/v29 视频面板整块不渲染（watch 未导入），并锁住 ② 下拉联动。

真机现象：v28/v29 视频反推 tab 的 ① 内容相对 v27 全部消失，② 两个下拉
选择/弹出层异常；v27 正常。根因是 VideoTaskPanel 的 script setup 用了
watch(...) 做草稿持久化，却没在 vue import 里导入 watch。
compiler-sfc 编译、标签检查、441 条 pytest 都不校验自由变量，必须补静态检查。
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web" / "src"
CHECKER = ROOT / "scripts" / "check_frontend_imports.py"


def _load_checker():
    spec = importlib.util.spec_from_file_location("cw_frontend_imports", CHECKER)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_frontend_import_checker_passes_on_repo():
    r = subprocess.run([sys.executable, str(CHECKER)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "导入一致性检查通过" in r.stdout
    assert "36 个前端文件" in r.stdout


def test_checker_would_have_caught_missing_watch():
    """负向证明：把 watch 从 import 去掉，检查器必须报错（正是 v28/v29 的回归）。"""
    mod = _load_checker()
    src = (WEB / "components/VideoTaskPanel.vue").read_text(encoding="utf-8")
    broken = src.replace("import { computed, onMounted, ref, watch } from 'vue'",
                         "import { computed, onMounted, ref } from 'vue'")
    assert broken != src
    tmp = ROOT / "server" / "tests" / "_tmp_broken.vue"
    try:
        tmp.write_text(broken, encoding="utf-8")
        errs = mod.check_file(tmp)
        assert errs and "watch" in errs[0]
    finally:
        tmp.unlink(missing_ok=True)


def test_video_panel_imports_watch_and_keeps_full_content():
    s = (WEB / "components/VideoTaskPanel.vue").read_text(encoding="utf-8")
    assert "import { computed, onMounted, ref, watch } from 'vue'" in s
    assert s.count("let restoring = true") == 1
    assert "const FRAME_STRATEGY_VALUES" in s
    assert "onMounted(async () =>" in s
    # ① 面板的全部静态内容仍在（防止「内容缺失」回归）
    # v33：① 的两级来源下拉替换了原单模型下拉与「使用 ② 来源反推（API）」按钮，
    # 主提交按钮按来源自动路由，故关键字同步为 v33 结构，覆盖度不降低。
    for key in ("视频反推 P0", "抽帧策略", "上传并探测", "选择反推模型", "提交视频任务",
                "显存阶梯", "为何是这些来源 / 模型", "计数怎么来的",
                "分段局部描述 + 文本 LLM 归并", "归并分段描述", "查看分段",
                "云端 / 本地 API", "本地调度器", "refreshLists",
                "strategyInfo[opts.strategy]?.principle"):
        assert key in s, key


def test_workbench_tab_and_dropdown_contract():
    s = (WEB / "views/WorkbenchView.vue").read_text(encoding="utf-8")
    assert 'v-model:value="activeTab"' in s
    assert "const activeTab = ref<'image' | 'video'>('image')" in s
    assert "active_tab: activeTab.value" in s
    assert "d.active_tab === 'image'" in s
    assert s.count("let restoring = true") == 1
    # ② 两个下拉与联动加固
    assert 'v-model:value="selectedSourceKind"' in s
    assert 'v-model:value="selectedModel"' in s
    assert '@update:value="onModelChange"' in s
    assert "watch(modelOptions, (opts) =>" in s
    assert "if (!opts.some((o: any) => o.value === selectedModel.value))" in s
    assert "flush: 'post'" in s


def test_all_vue_scripts_have_import_consistency():
    mod = _load_checker()
    errs: list[str] = []
    for f in sorted([*WEB.rglob("*.vue"), *WEB.rglob("*.ts")]):
        errs.extend(mod.check_file(f))
    assert not errs, errs


def test_settings_help_persistence_contract():
    """v30 补齐：设置页可编辑界面/策略，帮助语言可持久化。"""
    st = (WEB / "views/SettingsView.vue").read_text(encoding="utf-8")
    for key in ("ui.language", "ui.remember_drafts", "generation.storage_policy",
                "helpLangOptions", "storagePolicyOptions", "settings.ui.drafts"):
        assert key in st, key
    hp = (WEB / "views/HelpView.vue").read_text(encoding="utf-8")
    assert "ui?.language" in hp and "onLangChange" in hp
    assert "api.updateSettings({ ui: { language: lang.value } })" in hp
    store = (WEB / "stores/app.ts").read_text(encoding="utf-8")
    assert "remember_drafts" in store and "storage_policy" in store


def test_help_registry_covers_v30():
    from app.services import help_content as h
    entries = h.all_entries()
    keys = {e["key"] for e in entries}
    assert {"faq.workbench_tab_draft", "faq.dropdown_linkage",
            "faq.catalog_probe_criterion", "faq.cloud_caps_edit",
            "faq.api_segmented_video", "faq.llama_server_props_boundary",
            "faq.video_source_parity", "params.frame_selection_strategies",
            "vram.max_frames_choices", "mirrors.transnet_v2"} <= keys
    assert len(entries) >= 84
    for e in entries:
        assert e["zh"] and e["en"] and e["section"]


def test_api_paths_all_have_backend_routes():
    """顺带核对：前端调用的 API 路径都能在后端路由里找到。"""
    import re
    client = (WEB / "api/client.ts").read_text(encoding="utf-8")
    used = set(re.findall(r"['\"](/api/[A-Za-z0-9_/{}$.:-]*)['\"]", client))
    routes = set()
    for f in (ROOT / "server/app/api").glob("*.py"):
        for m in re.finditer(r"@router\.(?:get|post|put|delete|patch)\(\s*[\"']([^\"']+)",
                             f.read_text(encoding="utf-8")):
            routes.add(m.group(1).split("{")[0].rstrip("/"))
    def norm(p: str) -> str:
        return re.sub(r"\$\{[^}]*\}", "{x}", p.split("?")[0]).rstrip("/")
    missing = [u for u in sorted(used)
               if not any(norm(u) == r or norm(u).startswith(r + "/") or r.startswith(norm(u) + "/")
                          for r in routes)]
    assert not missing, missing
