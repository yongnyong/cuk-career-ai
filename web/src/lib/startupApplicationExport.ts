import type { StartupPlan } from "./types";
import { applicationLabels } from "./startupApplicationFields";

export function startupApplicationText(plan: StartupPlan, stale: Record<string, boolean> = {}) {
  const app = plan.application;
  if (!app) throw new Error("저장된 초안이 없어요.");
  const lines = ["글로벌 창업경진대회 · 일부 문항 초안", "2026년 양식을 활용한 모의 지원", app.source_url, ""];
  const labels = applicationLabels;
  for (const key of Object.keys(labels) as (keyof typeof labels)[]) {
    const field = app.fields[key];
    lines.push(labels[key], field?.value || "[추가 정보 필요]");
    if (stale[key]) lines.push("[근거 자료 변경 · 검토 필요]");
    lines.push(`작성 상태: ${field?.status === "edited" ? "직접 수정" : field?.status === "draft" ? "팀 자료 기반 초안" : "추가 정보 필요"}`);
    if (field?.sources.length) lines.push(`사용한 자료: ${field.sources.join(", ")}`);
    lines.push("");
  }
  return lines.join("\n");
}
