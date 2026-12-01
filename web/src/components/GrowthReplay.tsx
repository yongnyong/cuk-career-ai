"use client";
import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Play, RotateCcw, Sparkles, X } from "lucide-react";
import { useStore } from "@/lib/store";
import { jobById } from "@/lib/data/catalog";
import { careerInterestOf } from "@/lib/interest";
import { outfitFor, stageTitle } from "@/lib/hayang";
import { layoutRadial, nodeWeights, RADIAL_RX, RADIAL_RY, ringOf } from "@/lib/treeRadial";
import { progressionStage } from "@/lib/treeProgression";
import { recommendedTitle } from "@/lib/questOutcome";
import { BIG_BEAT, creationScript, replayScript, replayState } from "@/lib/growthReplay";
import type { TreeNode } from "@/lib/engine";
import { HayangFigure, useTitles } from "@/components/Hayang";
import { HOME_PROOFS } from "@/lib/hayang";

const RADIUS = { 1: 11, 2: 15, 3: 21 } as const;

/** create: 트리 생성 연출(모든 노드가 돋아난다). 아니면 지금까지의 성장 또는 완성 미리보기 */
function Replay({ tree, onClose, create = false }: { tree: TreeNode[]; onClose: () => void; create?: boolean }) {
  const s = useStore();
  const p = s.profile!;
  const mode = careerInterestOf(p) === "startup" ? "startup" : "employment";
  const outfit = outfitFor(p.jobId, mode === "startup");
  const doneCount = tree.filter((n) => n.state !== "none").length;
  // 완료한 노드가 거의 없으면 밋밋하니 완성 미리보기부터 보여 준다
  const [full, setFull] = useState(doneCount < 3);
  const [index, setIndex] = useState(0);
  const { proofs, evolution: now } = useTitles();
  const events = useMemo(() => create ? creationScript(tree, now.stage) : replayScript(tree, full, full || proofs >= HOME_PROOFS),
    [tree, full, proofs, create, now.stage]);
  const layout = useMemo(() => layoutRadial(tree), [tree]);
  const weights = useMemo(() => nodeWeights(tree), [tree]);
  const state = replayState(events, index);
  const lit = new Set(state.lit);
  const shown = new Set(state.shown);
  const ended = state.current.type === "end";

  useEffect(() => {
    if (index >= events.length - 1) return;
    const t = window.setTimeout(() => setIndex((i) => i + 1), events[index].ms);
    return () => window.clearTimeout(t);
  }, [index, events]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const restart = (nextFull: boolean) => { setFull(nextFull); setIndex(0); };
  const w = (layout.outer + 95) * RADIAL_RX, h = (layout.outer + 80) * RADIAL_RY;
  const exp = tree.filter((n) => lit.has(n.skill)).reduce((sum, n) => sum + (full || n.state === "verified" ? 100 : 60), 0);
  const pct = Math.round((exp / (tree.length * 100 || 1)) * 100);
  const quest = s.careerPath?.recommendedQuest;
  const questNode = quest && tree.find((n) => n.skill === quest.skillId);
  const nextTitle = questNode && quest ? recommendedTitle(questNode, quest) : tree.find((n) => n.state === "none" && !n.locked)?.name;
  const evolving = state.current.type === "evolve" ? state.current : null;
  // 천천히 찍히는 동안에는 노드를 화면 가운데에 크게 하나씩 보여 주고, 빨라지면 아래 한 줄로만 넘긴다
  const step = state.current.type === "node" || state.current.type === "spawn" ? state.current : null;
  const big = step && step.ms >= BIG_BEAT ? step : null;
  const bigDone = !big || big.type === "node" || big.done;
  const bigNode = big && tree.find((n) => n.skill === big.skill);

  return createPortal(
    <div className="fixed inset-0 z-50 flex flex-col bg-paper/95 backdrop-blur-sm" role="dialog" aria-modal="true" aria-label="성장 재생">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
        <p className="font-display leading-none"><span className="text-sm">Lv.</span><span className="text-4xl">{1 + Math.floor(exp / 40)}</span></p>
        <div className="min-w-40 flex-1">
          <p className="text-sm font-bold">{create ? "스킬트리 생성" : full ? "완성 미리보기" : "지금까지의 성장"} · {jobById(p.jobId)?.name ?? "목표 직무"}</p>
          <div className="exp mt-1"><div className="h-full bg-gradient-to-r from-go to-gold transition-all duration-300" style={{ width: `${pct}%` }} /></div>
          <p className="mt-0.5 text-[11px] text-ink/60">{create ? `노드 ${shown.size}/${tree.length} · 내 학과와 목표 직무에 맞춰 트리를 만들고 있어요` : `노드 ${lit.size}/${tree.length} · 준비 단계 순서로 재생해요(실제 완료한 날짜 순서가 아니에요)`}</p>
        </div>
        <button className="btn-ghost !px-2 !py-1" onClick={onClose} aria-label="닫기"><X size={16} /></button>
      </div>

      <div className="relative min-h-0 flex-1">
        <svg viewBox={`${-w} ${-h} ${2 * w} ${2 * h}`} className="h-full w-full" aria-hidden>
          {layout.rings.map((ring, i) => state.rings.includes(ring.stage) && (
            <g key={ring.stage} className="grow-ring">
              <ellipse rx={ring.r * RADIAL_RX} ry={ring.r * RADIAL_RY} fill="rgb(124 108 255 / 0.05)" stroke="#4a5596" strokeDasharray="4 6" />
              <text y={-ring.r * RADIAL_RY - 6} textAnchor="middle" fontSize={12} fontWeight={700} fill="#b9c2ff">{i + 1}단계 · {progressionStage(ring.stage, mode).title}</text>
            </g>
          ))}
          {tree.flatMap((n) => n.prereq.map((parent) => {
            const a = layout.positions.get(parent), b = layout.positions.get(n.skill);
            const both = (set: Set<string>) => set.has(parent) && set.has(n.skill);
            return a && b && (both(lit) || (create && both(shown))) && <line key={`${parent}-${n.skill}`} className="grow-edge" x1={a.x} y1={a.y} x2={b.x} y2={b.y}
              stroke={both(lit) ? "#7c6cff" : "#3d4680"} strokeWidth={both(lit) ? 2.5 : 1.5} pathLength={1} />;
          }))}
          {tree.map((n) => {
            const at = layout.positions.get(n.skill);
            if (!at) return null;
            const tier = weights.get(n.skill)?.tier ?? 2;
            const r = RADIUS[tier];
            const on = lit.has(n.skill);
            const color = tier === 3 ? "#f7c63d" : "#2fd39a";
            if (create && !shown.has(n.skill)) return null;
            return (
              <g key={n.skill} transform={`translate(${at.x} ${at.y})`}>
                {on
                  ? <g className="grow-node"><circle r={r + 7} fill={color} opacity={0.22} /><circle r={r} fill={color} stroke="#fff" strokeWidth={2} /></g>
                  : create
                    ? <g className="grow-node"><circle r={r + 5} fill="#7c6cff" opacity={0.18} /><circle r={r} fill="#171b3a" stroke={tier === 3 ? "#f7c63d" : "#7c6cff"} strokeWidth={2} /></g>
                    : <circle r={r} fill="#11132b" stroke="#3d4680" strokeDasharray="3 4" opacity={ended ? 0.9 : 0.45} />}
                {(on || ended) && <text y={r + 15} textAnchor="middle" fontSize={11} fontWeight={on ? 700 : 400} fill={on ? "#ecebff" : "#8087b3"}>{n.name.length > 13 ? n.name.slice(0, 12) + "…" : n.name}</text>}
              </g>
            );
          })}
          <g>
            <ellipse rx={66} ry={26} fill="#07081a" stroke="#46a6ff" strokeWidth={2.5} />
            <text y={5} textAnchor="middle" fontSize={14} fontWeight={700} fill="#ecebff">{jobById(p.jobId)?.name ?? "목표 직무"}</text>
          </g>
        </svg>

        <div key={state.stage} className={`absolute bottom-3 left-4 flex flex-col items-center ${state.stage > 1 ? "grow-evolve" : ""}`}>
          <HayangFigure stage={state.stage} outfit={outfit} size="md" />
          <p className="mt-1 text-xs font-bold">{stageTitle(state.stage, outfit)}</p>
        </div>
        {evolving && <p className="grow-banner absolute inset-x-0 top-6 text-center font-display text-2xl text-gold">하양이 진화! {stageTitle(evolving.to, outfit)}</p>}
        {big && (
          <div key={big.skill} className="spawn-card pointer-events-none absolute inset-0 grid place-items-center" style={{ animationDuration: `${big.ms}ms` }}>
            <div className="flex max-w-[90%] flex-col items-center gap-3 rounded-2xl bg-paper/80 px-8 py-6 text-center">
              <span className={`grid size-28 place-items-center rounded-full border-4 text-5xl font-bold ${bigDone ? "border-ok bg-ok/20 text-ok" : "border-go bg-go/20 text-go"}`}>{bigDone ? "✓" : "＋"}</span>
              <p className="text-3xl font-bold leading-tight sm:text-4xl">{big.name}</p>
              {bigNode && <p className="text-sm font-bold text-ink/70">{progressionStage(ringOf(bigNode.depth), mode).title}{bigDone ? " · 완료" : ""}</p>}
            </div>
          </div>
        )}
        {step && !big && <p key={step.skill} className="grow-caption absolute inset-x-0 bottom-4 text-center text-2xl font-bold">{step.type === "node" || step.done ? "✓" : "＋"} {step.name}</p>}
        {state.current.type === "intro" && <p className="grow-caption absolute inset-x-0 bottom-4 text-center text-lg font-bold">{create ? "스킬트리를 만드는 중…" : "빈 트리에서 시작했어요"}</p>}

        {ended && (
          <div className="grow-caption absolute inset-x-0 bottom-4 mx-auto flex w-fit max-w-[92%] flex-col items-center gap-2 rounded-lg border-2 border-edge bg-panel px-4 py-3 text-center">
            <p className="font-bold">{create ? `스킬트리가 만들어졌어요 · 노드 ${tree.length}개 중 ${doneCount}개 완료` : full ? `전부 채우면 이런 모습이에요 · 지금은 ${doneCount}/${tree.length}` : `여기까지 노드 ${lit.size}개를 쌓았어요`}</p>
            {nextTitle && <p className="unlock rounded-md border border-go px-2 py-1 text-sm">다음 퀘스트: <b className="text-go">{nextTitle}</b></p>}
            <div className="flex flex-wrap justify-center gap-2">
              <button className="btn-ghost !py-1 text-sm" onClick={() => restart(full)}><RotateCcw size={14} /> 다시 보기</button>
              {!create && <button className="btn-ghost !py-1 text-sm" onClick={() => restart(!full)}><Sparkles size={14} /> {full ? "지금까지의 성장 보기" : "완성 미리보기"}</button>}
              <button className="btn-gold !py-1 text-sm" onClick={onClose}>{create ? "시작하기" : "닫기"}</button>
            </div>
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
}

/**
 * 빈 트리에서 지금 트리까지 쌓이는 과정을 전체 화면으로 재생하는 버튼.
 * intro를 주면 이 계정·직무의 트리를 처음 볼 때(첫 로그인, 직무 변경) 트리 생성 연출을 한 번 자동으로 보여 준다.
 */
export function GrowthReplayButton({ className = "btn-ghost", intro = false }: { className?: string; intro?: boolean }) {
  const s = useStore();
  const [open, setOpen] = useState<"replay" | "create" | null>(null);
  const tree = s.careerPath?.tree ?? [];
  const introKey = intro && s.profile && s.treeSettled && tree.length ? `tree-intro:${s.profile.pseudoId}:${s.profile.jobId}` : "";
  useEffect(() => {
    if (!introKey) return;
    // 본 것으로 적는 일은 실제로 띄울 때 한다(개발 모드는 효과를 두 번 돌려서, 미리 적으면 한 번도 안 뜬다)
    const t = window.setTimeout(() => {
      try {
        if (localStorage.getItem(introKey)) return;
        localStorage.setItem(introKey, "1");
      } catch { return; /* 저장소 없음: 자동 연출 생략 */ }
      setOpen("create");
    }, 300);
    return () => window.clearTimeout(t);
  }, [introKey]);
  if (!s.profile || tree.length === 0) return null;
  return <>
    <button className={className} onClick={() => setOpen("replay")}><Play size={14} /> 성장 재생</button>
    {open && <Replay key={open} tree={tree} create={open === "create"} onClose={() => setOpen(null)} />}
  </>;
}
