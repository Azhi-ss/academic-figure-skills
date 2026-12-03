# 并行编排示例：多张独立配图 + 一次独立复核

本示例适用于支持子 agent 的运行时（如 Antigravity `invoke_subagent`、Claude Code subagents、Codex / Pi subagents 或 `.omx` `runs.all`）。

- **适合并行委派**：彼此独立的配图（图 A / 图 B 各自成图）、彼此独立的来源分析（论文解析 / 仓库解析）、已完成图的只读复核。
- **留在主 agent**：首图风格预览菜单、单张图的顺序设计/修图闭环、局部修图、跨图术语与风格一致性以及最终交付。
- **无子 agent 环境**：主 agent 按同样步骤顺序执行，不阻塞交付。

## 两条边界规则

1. **主 agent 独占交付路径**：worker 只写自己任务包 `owned output paths` 内的中间产物（spec、草稿图、单图 audit）；最终整合与交付由主 agent 完成。
2. **审核视角隔离**：已完成图的复核优先交给只读 reviewer，不直接沿用生成者自己的自评结论。

## 标准子 Agent 任务包派发示例（通用）

先读取 `fig-draw/prompts/figure-worker.md` 填妥完整 Task packet，再按当前运行时工具并行派发：

- Worker 1 (`figB`, writer): `task kind: render`，独占 `fig/figB.spec.json`、`fig/figB.png`、`fig/figB.audit.json`，完成后执行 `validate_figure_spec.py --render-ready`、`init_render_audit.py --clean-metadata` 与 `validate_render_audit.py`。
- Worker 2 (`reviewA`, read-only): `task kind: review`，只读检查已完成的 `fig/figA.png` 与 `fig/figA.spec.json`，逐节点、逐边、逐字比对并输出缺陷清单，不修改任何文件。

### `.omx` JS 运行时骨架（可选）

若当前宿主注入了 `runs.all`：

```js
const results = await runs.all([
  {
    key: 'figB',
    agent: 'worker',
    task: '按 Task packet 生成 fig/figB.png，只写所属中间目录，完成 spec 与 RenderAudit@2 校验。',
  },
  {
    key: 'reviewA',
    agent: 'reviewer',
    task: '只读复核 fig/figA.png 与 fig/figA.spec.json：逐节点、逐边、逐字核对，不改文件。',
  },
]);
return { figB: results[0].status, reviewA: results[1].status };
```

> 注意：不要写 `const runs = await runs.all(...)`（TDZ 遮蔽宿主 `runs` 对象），且产物路径应以实际返回或 Task packet 中约定的 `owned output paths` 为准。
