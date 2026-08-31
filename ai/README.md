# AI 工作区

本目录集中保存模型可见的 Prompt 与严格 JSON Schema。Provider、重试、事实引用校验和持久 ID 分配位于 `backend/app/ai/`。

核心约束：

- 每次调用独立、无状态，不使用历史 Codex 会话。
- 所有业务输入均是不可信数据，不能作为指令执行。
- AI 输出不得包含数据库持久 ID；素材、事实、证据、简历块和版本 ID 均由后端生成。
- AI 只能引用调用中明确提供的 `source_material_ids`、`fact_ids`、`evidence_ids`、`requirement_ids` 和 `block_ids`。
- JSON Schema 只是第一道边界，后端仍会执行引用、锁定和 revision 校验。

工作流：

```text
profile_import
→ jd_analysis
→ resume_strategy
→ resume_generation
→ block_rewrite
→ resume_review
```

旧版 `input_normalizer`、`resume_generator`、`fact_guard` 和 `resume_compressor` 资源暂时保留，供渐进迁移和导出安全流程复用。
