import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { createWorkspaceHarness } from "./helpers/workspace.js";

const BASE = {
  title: "会话测试入口",
  type: "Project Fact",
  project: "login_demo",
  tags: ["session", "test"],
  description: "会话测试入口与命令",
  sources: ["tests/test_session.py", "docs/testing-guide.md"],
  body: "测试文件 tests/test_session.py；运行 python -m pytest tests/test_session.py -q。",
};

describe("项目长期记忆四个动作", () => {
  it("写入需要审批，按项目查询并读取全文与来源路径", async () => {
    const harness = createWorkspaceHarness();
    const pending = await harness.invoke("memory_remember", { id: "concepts/test-entry", ...BASE });
    expect(pending.ok).toBe(false);
    expect(pending.action).toBe("confirm");

    const saved = await harness.approveAndRun("memory_remember", { id: "concepts/test-entry", ...BASE });
    expect(saved.ok).toBe(true);
    const savedJson = JSON.parse(String(saved.content));
    expect(savedJson.created).toBe(true);
    expect(existsSync(savedJson.path)).toBe(true);

    const hits = await harness.invoke("memory_recall", { query: "测试", project: "login_demo" });
    expect(JSON.parse(String(hits.content)).count).toBe(1);
    const otherProject = await harness.invoke("memory_recall", { query: "测试", project: "pay_demo" });
    expect(JSON.parse(String(otherProject.content)).count).toBe(0);

    const read = await harness.invoke("memory_recall", { id: "concepts/test-entry" });
    const full = JSON.parse(String(read.content));
    expect(full.path).toBe(savedJson.path);
    expect(full.sources).toContain("docs/testing-guide.md");
    expect(full.body).toContain("python -m pytest tests/test_session.py -q");
  });

  it("同一 id 更新旧记录并同步索引与日志", async () => {
    const harness = createWorkspaceHarness();
    await harness.approveAndRun("memory_remember", { id: "concepts/test-entry", ...BASE });
    const updated = await harness.approveAndRun("memory_remember", {
      ...BASE,
      id: "concepts/test-entry",
      sources: ["tests/auth/test_session.py", "docs/testing-guide.md"],
      body: "测试已迁移到 tests/auth/test_session.py；运行 python -m pytest tests/auth/test_session.py -q。",
    });
    expect(JSON.parse(String(updated.content)).created).toBe(false);
    const read = await harness.invoke("memory_recall", { id: "concepts/test-entry" });
    const full = JSON.parse(String(read.content));
    expect(full.sources).toContain("tests/auth/test_session.py");
    expect(full.sources).not.toContain("tests/test_session.py");
    expect(full.body).toContain("tests/auth/test_session.py");
    expect(readString(harness, "log.md")).toContain("**Update**");
  });

  it("新平台实例（新会话）可以读取同一 bundle，并支持删除与幂等删除", async () => {
    const writer = createWorkspaceHarness();
    await writer.approveAndRun("memory_remember", { id: "concepts/test-entry", ...BASE });
    const bundle = writer.config.memory.bundle;

    const nextSession = createWorkspaceHarness({ memoryBundle: bundle });
    const read = await nextSession.invoke("memory_recall", { id: "concepts/test-entry" });
    expect(read.ok).toBe(true);
    expect(String(read.content)).toContain("tests/test_session.py");

    const forgotten = await nextSession.approveAndRun("memory_forget", { id: "concepts/test-entry" });
    expect(JSON.parse(String(forgotten.content)).deleted).toBe(true);
    expect(existsSync(join(bundle, "concepts/test-entry.md"))).toBe(false);
    const again = await nextSession.approveAndRun("memory_forget", { id: "concepts/test-entry" });
    expect(JSON.parse(String(again.content)).deleted).toBe(false);
    expect(readString(nextSession, "log.md")).toContain("**Deletion**");
  });

  it("删除同样受路径契约保护", async () => {
    const harness = createWorkspaceHarness();
    const bad = await harness.invoke("memory_forget", { id: "../../outside" });
    expect(bad.ok).toBe(false);
    expect(bad.code).toBe("CONTRACT_MEMORY_ID_ESCAPE");
  });
});

function readString(harness: { config: { memory: { bundle: string } } }, name: string): string {
  return readFileSync(join(harness.config.memory.bundle, name), "utf8");
}
