import { Type } from "typebox";
import type { ManagedTool } from "../domain.js";
import type { OkfMemory } from "../memory.js";
import { integer, optionalText, text } from "./args.js";

export function createMemoryTools(memory: OkfMemory, options: { requireConfirmation: boolean }): ManagedTool[] {
  return [
    createMemoryRecallTool(memory),
    createMemoryRememberTool(memory, options.requireConfirmation),
    createMemoryForgetTool(memory, options.requireConfirmation),
  ];
}

export function createMemoryRecallTool(memory: OkfMemory): ManagedTool {
  return {
    metadata: {
      internalName: "memory_recall",
      description: "按 id 读全文，或按项目与关键词检索长期记忆。返回概念内容与落盘路径。",
      version: "2.0.0",
      parameters: Type.Object(
        {
          id: Type.Optional(Type.String({ description: "概念 ID，例如 concepts/login-test-entry；与 query 二选一，优先用 id", minLength: 1 })),
          query: Type.Optional(Type.String({ description: "检索关键词，匹配标题、描述、标签与正文；不给则列出摘要", minLength: 1 })),
          project: Type.Optional(Type.String({ description: "按项目过滤，例如 login_demo；只在 query 模式生效", minLength: 1 })),
          limit: Type.Optional(Type.Number({ description: "最多返回的摘要条数，默认 20，范围 1 到 100", minimum: 1, maximum: 100 })),
        },
        { additionalProperties: false },
      ),
      risk: "read",
      permissions: ["memory:read"],
      requiresConfirmation: false,
      timeoutMs: 5_000,
      maxRetries: 2,
      idempotent: true,
      source: "local",
    },
    async handler({ args }) {
      const id = optionalText(args, "id");
      if (id) {
        const concept = memory.read(id);
        return JSON.stringify(
          {
            id: concept.id,
            path: concept.path,
            type: concept.type,
            title: concept.title,
            project: concept.project ?? null,
            sources: concept.frontmatter.sources ?? [],
            tags: concept.tags,
            generatedAt: concept.generatedAt ?? null,
            body: concept.body.trim(),
          },
          null,
          2,
        );
      }
      const limit = integer(args, "limit", 20);
      const query = optionalText(args, "query");
      const project = optionalText(args, "project");
      const hits = memory.search(query, limit, project);
      if (hits.length === 0) {
        return JSON.stringify({ project: project ?? null, query: query ?? null, count: 0, items: [] }, null, 2);
      }
      return JSON.stringify(
        {
          project: project ?? null,
          query: query ?? null,
          count: hits.length,
          items: hits.map((meta) => ({
            id: meta.id,
            path: meta.path,
            title: meta.title,
            project: meta.project ?? null,
            description: meta.description,
          })),
        },
        null,
        2,
      );
    },
  };
}

export function createMemoryRememberTool(memory: OkfMemory, requireConfirmation: boolean): ManagedTool {
  return {
    metadata: {
      internalName: "memory_remember",
      description: "写入或按同一 id 更新长期记忆。写入会落盘并同步 index.md 与 log.md。",
      version: "2.0.0",
      parameters: Type.Object(
        {
          id: Type.Optional(Type.String({ description: "概念 ID；更新旧记录时传同一个 id", minLength: 1 })),
          type: Type.String({ description: "OKF 概念类型，例如 Project Fact", minLength: 1 }),
          title: Type.String({ description: "概念标题", minLength: 1 }),
          description: Type.Optional(Type.String({ description: "一句话摘要，进入 index.md", minLength: 1 })),
          tags: Type.Optional(Type.Array(Type.String({ description: "单个标签", minLength: 1 }), { description: "标签列表", maxItems: 12 })),
          project: Type.Optional(Type.String({ description: "所属项目名称，例如 login_demo", minLength: 1 })),
          sources: Type.Optional(Type.Array(Type.String({ description: "来源相对路径", minLength: 1 }), { description: "来源文件列表", maxItems: 20 })),
          body: Type.String({ description: "Markdown 正文，写明事实、版本、测试证据与待核对事项", minLength: 1 }),
          resource: Type.Optional(Type.String({ description: "可选外部 URI 或资源标识", minLength: 1 })),
          status: Type.Optional(Type.String({ description: "生命周期状态：draft、stable 或 deprecated", minLength: 1 })),
        },
        { additionalProperties: false },
      ),
      risk: "write",
      permissions: ["memory:write"],
      requiresConfirmation: requireConfirmation,
      timeoutMs: 5_000,
      maxRetries: 0,
      idempotent: false,
      source: "local",
    },
    async handler({ args, context }) {
      const result = memory.remember({
        id: optionalText(args, "id"),
        type: text(args, "type"),
        title: text(args, "title"),
        description: optionalText(args, "description"),
        tags: Array.isArray(args.tags) ? (args.tags as string[]) : undefined,
        project: optionalText(args, "project"),
        sources: Array.isArray(args.sources) ? (args.sources as string[]) : undefined,
        body: text(args, "body"),
        resource: optionalText(args, "resource"),
        status: optionalText(args, "status"),
        generatedBy: `${context.agentName}/2.0.0`,
      });
      return JSON.stringify(result, null, 2);
    },
  };
}

export function createMemoryForgetTool(memory: OkfMemory, requireConfirmation: boolean): ManagedTool {
  return {
    metadata: {
      internalName: "memory_forget",
      description: "按 id 删除长期记忆，并同步 index.md 与 log.md。重复删除返回 deleted=false。",
      version: "1.0.0",
      parameters: Type.Object(
        {
          id: Type.String({ description: "要删除的概念 ID，例如 concepts/temporary-debug-note", minLength: 1 }),
        },
        { additionalProperties: false },
      ),
      risk: "write",
      permissions: ["memory:write"],
      requiresConfirmation: requireConfirmation,
      timeoutMs: 5_000,
      maxRetries: 0,
      idempotent: true,
      source: "local",
    },
    async handler({ args }) {
      return JSON.stringify(memory.forget(text(args, "id")), null, 2);
    },
  };
}
