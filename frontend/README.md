# AI 简历工作台前端

Vue 3 + Vite + Element Plus 单页工作台。生产构建由 FastAPI 同源提供，`index.html` 中的 `resume-api-token` meta 会在服务启动时注入；请求同时发送 `X-Resume-Token` 与 Bearer 头。

## 开发要求

- Node.js 20.19 或更新版本；本机旧 Node 14 不能构建当前 Vite。
- pnpm 11。

本目录不依赖 Codex 内部运行时路径。最终用户使用已经生成的 `dist/`，启动应用时不需要 Node。

```powershell
pnpm install --frozen-lockfile
pnpm lint
pnpm test
pnpm build
```

开发服务器默认代理到 `http://127.0.0.1:8765`。如需直接从 Vite 页面访问受保护 API，可在本地 `.env.local` 设置 `VITE_API_TOKEN`；不要提交实际令牌。

