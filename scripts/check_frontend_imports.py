"""前端 `<script setup>` / .ts 的 Vue API 导入一致性检查（v30）。

背景：v28 给 VideoTaskPanel.vue 加了 `watch(...)` 做草稿持久化，却没在
`import { ... } from 'vue'` 里补 watch。@vue/compiler-sfc 只做语法编译，
标签/括号检查也不校验自由变量，441 条 pytest 全绿仍漏过，真机表现为
`ReferenceError: watch is not defined` → 视频面板整块不渲染、② 下拉状态错乱。

本脚本专门补这一层：在 `<script setup>`（及 .ts）里被当作函数调用的 Vue API，
必须出现在对应的 vue import 中。只读源码，不依赖 node_modules / 浏览器。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "web" / "src"

# 只覆盖有明确调用形态、且漏导入会直接让 setup() 抛 ReferenceError 的 API
VUE_APIS = {
    "watch", "watchEffect", "watchPostEffect", "watchSyncEffect",
    "computed", "ref", "shallowRef", "reactive", "readonly", "toRef", "toRefs",
    "onMounted", "onUnmounted", "onBeforeMount", "onBeforeUnmount",
    "onActivated", "onDeactivated", "onUpdated", "onBeforeUpdate",
    "onErrorCaptured", "nextTick", "defineComponent", "inject", "provide",
    "useAttrs", "useSlots", "useCssModule", "markRaw", "unref", "isRef",
    "customRef", "triggerRef", "effectScope", "onScopeDispose", "getCurrentInstance",
}

SCRIPT_SETUP = re.compile(r"<script\s+setup[^>]*>(.*?)</script>", re.S | re.I)
VUE_IMPORT = re.compile(r"import\s*\{([^}]*)\}\s*from\s*['\"]vue['\"]", re.S)
CALL = re.compile(r"(?<![.\w$])([A-Za-z_$][\w$]*)\s*\(")
IDENT = re.compile(r"[A-Za-z_$][\w$]*")


def imports_of(code: str) -> set[str]:
    found: set[str] = set()
    for m in VUE_IMPORT.finditer(code):
        for part in m.group(1).split(","):
            part = part.strip()
            if not part or part.startswith("//"):
                continue
            # `type X` / `X as Y` 取可用绑定名
            if part.startswith("type "):
                continue
            name = part.split(" as ")[-1].strip()
            if IDENT.fullmatch(name):
                found.add(name)
    return found


def check_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    blocks: list[tuple[str, str]] = []
    if path.suffix == ".vue":
        for i, m in enumerate(SCRIPT_SETUP.finditer(text)):
            blocks.append((f"script setup #{i + 1}", m.group(1)))
    else:
        blocks.append(("module", text))
    errs: list[str] = []
    for label, code in blocks:
        imported = imports_of(code)
        # 去掉 import 语句本身再找调用，避免把 `import(` 之类误判
        body = VUE_IMPORT.sub("", code)
        body = re.sub(r"^\s*import\s+[^;]*?;\s*$", "", body, flags=re.M | re.S)
        called = {m.group(1) for m in CALL.finditer(body)}
        missing = sorted((called & VUE_APIS) - imported)
        if missing:
            errs.append(f"{path.relative_to(ROOT)} [{label}]: 使用了未从 'vue' 导入的 API: "
                        + ", ".join(missing))
    return errs


def main() -> int:
    if not SRC.is_dir():
        print(f"前端源码目录不存在：{SRC}")
        return 2
    files = sorted([*SRC.rglob("*.vue"), *SRC.rglob("*.ts")])
    errs: list[str] = []
    for f in files:
        errs.extend(check_file(f))
    print(f"检查 {len(files)} 个前端文件（.vue script setup + .ts）")
    if errs:
        print(f"发现 {len(errs)} 处导入不一致：")
        for e in errs:
            print("  ✗", e)
        return 1
    print("✓ Vue API 导入一致性检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
