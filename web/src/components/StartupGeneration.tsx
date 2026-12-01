"use client";
import { useEffect, useRef, useState } from "react";
import { useStore } from "@/lib/store";

export function StartupGeneration() {
  const { startupPlan: plan, session, generateStartupPlan } = useStore();
  const attempted = useRef("");
  const pending = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const key = JSON.stringify([session, plan?.project_id, plan?.idea, plan?.goal,
    plan?.customer, plan?.format, plan?.problem, plan?.artifacts, plan?.strengths,
    plan?.gaps, plan?.differentiator, plan?.support]);
  const complete = plan?.generation_status === "generated" || plan?.generation_status === "fixture";
  const run = async () => {
    if (pending.current) return;
    pending.current = true;
    attempted.current = key;
    setBusy(true);
    setError("");
    try { await generateStartupPlan(); }
    catch (e) { setError(e instanceof Error ? e.message : "맞춤 생성에 실패했어요."); }
    finally { pending.current = false; setBusy(false); }
  };
  useEffect(() => {
    if (plan?.idea && plan.generation_status !== "fixture" && attempted.current !== key && !pending.current) void run();
    // The item identity drives automatic generation; retries are explicit.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, complete, busy]);
  if (!plan?.idea || complete) return null;
  return <div role="status" className="card p-3 text-sm text-ink/70">
    {busy ? "아이템에 맞는 결과물과 준비 순서를 만들고 있어요…" : error || "아이템에 맞는 준비 항목을 불러오고 있어요."}
    {!busy && error && <button className="btn-ghost ml-2" onClick={() => void run()}>다시 생성</button>}
  </div>;
}
