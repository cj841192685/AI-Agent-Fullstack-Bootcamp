import { randomUUID } from "node:crypto";
import { buildPlatform, executionContext } from "../src/platform.js";

const [configPath, workspace, mode, modelName, rawArgs] = process.argv.slice(2);
if (!configPath || !workspace || !mode || !modelName || !rawArgs) {
  throw new Error("usage: run_tool.ts <config> <workspace> <invoke|auto-approve> <tool> <json>");
}

const platform = await buildPlatform({ configPath, workspace });
try {
  const context = executionContext({
    traceId: randomUUID(),
    requestId: randomUUID(),
    userId: "trainer-1",
    tenantId: "tenant_a",
    roles: ["maintainer"],
    workspace,
  });
  let result = await platform.runtime.invoke({
    context,
    toolCallId: randomUUID(),
    modelName,
    args: JSON.parse(rawArgs),
  });
  let approvalId = result.approvalId;
  if (mode === "auto-approve" && result.action === "confirm" && result.approvalId) {
    platform.store.decideApproval(result.approvalId, "approve", "trainer-1");
    result = await platform.runtime.executeApproval(result.approvalId);
  } else {
    approvalId = result.approvalId;
  }
  process.stdout.write(`${JSON.stringify({ ...result, approvalId, traceId: context.traceId })}\n`);
} finally {
  await platform.close();
}
