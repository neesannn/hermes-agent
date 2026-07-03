# Hermes 记忆加固修复 — 备份 & 恢复工具包

这是对 Hermes 长期记忆系统做的 **Phase 1 六项安全修复**的 GitHub 备份。用于：
**将来 Hermes agent / Studio 更新把当前修复冲坏或覆盖时，从这里一键恢复。**

## 这个 fork 里有什么

- 分支 **`memory-audit-phase1`** — 六项修复的**源码**（对 `hermes_agent` 的改动，2 个 commit）。这是源真。
- 分支 **`memory-hardening-restore`**（本分支）— **恢复工具包**：
  - `inject_memory_hardening.py` — 幂等注入器，把修复打进 Studio 打包 runtime
  - `memory_hardening.patch` — 5 个源文件的 unified diff（注入器套用的就是它）
  - `RESTORE.md` — 本说明

## 六项修复（详见 `memory_hardening.patch` / 分支 diff）

1. CJK 中文注入/外泄模式 — `tools/threat_patterns.py`
2. 裸密钥 lint（sk-/ghp_/xox../AKIA/AIza/glpat-）— `tools/threat_patterns.py`
3. 后台复盘写入强制审批 — `tools/write_approval.py`
4. 错误回显 current_entries 消毒 — `tools/memory_tool.py`
5. 注入渲染截断 + 超大条目拦截 — `tools/memory_tool.py`
6. 星图节点内容哈希寻址 — `agent/learning_graph.py` + `agent/learning_mutations.py`

## 背景：为什么会被冲坏

Studio 桌面端跑的是**独立打包**的 `hermes_agent`，装在
`~/.hermes-web-ui/desktop-runtime/hermes/<版本>/.../site-packages/`，**不是**
`~/.hermes/hermes-agent` 那个 git 检出。每次 Studio/webui 更新装新版 runtime，
补丁会被全新原版覆盖（和 Codex 用量徽章一个道理）。

## 如何恢复（更新后修复没了/坏了）

```bash
# 1) 取回工具包（若本地已在 ~/.hermes-web-ui/memory-hardening-patch/ 可跳过 clone）
git clone -b memory-hardening-restore https://github.com/neesannn/hermes-agent.git restore-kit
cd restore-kit   # 或 cd ~/.hermes-web-ui/memory-hardening-patch

# 2) 看当前打包 runtime 是否已打补丁
python3 inject_memory_hardening.py --verify

# 3) 应用（幂等、自动发现所有 runtime、打前备份、打后 py_compile 校验）
python3 inject_memory_hardening.py

# 4) 重启 Hermes Studio，补丁才对新进程生效
```

## 如果注入器报 "dry-run 失败 / 锚点漂移"

说明新版本的目标文件改了、静态 `memory_hardening.patch` 套不上了。这时：
1. 用分支 `memory-audit-phase1` 的 diff 看清六项修复到底改了什么；
2. 对照新版本的 `tools/*.py`、`agent/*.py` 重新定位锚点，重生成 `memory_hardening.patch`
   （`git diff <新版本base>..<改好的分支> -- <5 文件>`），或直接手工套用；
3. 再跑注入器。

> gateway / CLI / Telegram 那条路用的是 `~/.hermes/hermes-agent` git 检出（分支
> `memory-audit-phase1` 已含修复），不吃这个 runtime 补丁；那条路重启 gateway 即加载。
