"use client";
import { Award, Brain, Briefcase, Check, GraduationCap, KeyRound, Languages, Lock, Rocket, Sparkles, Star, Swords } from "lucide-react";
import { dday, progress, type TreeNode } from "@/lib/engine";
import { formatScore, jobById } from "@/lib/data/catalog";
import { getDepartment } from "@/lib/data/departments";
import type { Profile } from "@/lib/types";
import { careerInterestOf } from "@/lib/interest";
import { questOutcome } from "@/lib/questOutcome";
import { EquippedTitle, Hayang } from "@/components/Hayang";

// 노드 상태 3가지 + 기회 열림. 색·아이콘·글자를 항상 같이 쓴다.
const STATUS = {
  done: { label: "완료", icon: Check, box: "border-ok shadow-[0_0_14px_rgb(47_211_154/0.35)]", badge: "bg-ok text-white" },
  go: { label: "지금 도전", icon: Swords, box: "border-go shadow-[0_0_14px_rgb(70_166_255/0.45)]", badge: "bg-go text-white" },
  lock: { label: "잠김", icon: Lock, box: "border-dashed border-lock text-lock", badge: "bg-slate-200 text-slate-400" },
  check: { label: "응시요건 준비·확인", icon: KeyRound, box: "border-line", badge: "bg-slate-100 text-slate-600" },
} as const;

export const nodeStatus = (n: TreeNode) => (n.state !== "none" ? "done" : n.locked ? "lock"
  : n.credentialEligibility && n.credentialEligibility.status !== "ready" ? "check" : "go");

// 중요도 크기: 1 작게, 2 보통, 3 크게(먼저 찍을 노드)
const WEIGHT_BOX = { 1: "w-44 opacity-90", 2: "w-48", 3: "w-[216px] ring-2 ring-gold/70" } as const;

// 방사형 보기용 스킬 카드(수집 카드 게임 카드 모양). 크기는 모두 같고 제목 윗줄의 별 개수(1~3)가 중요도다.
// 테두리 색은 상태, 그림 칸 색과 아이콘은 노드 분류다. 상세는 노드를 눌러 본다
export const COMPACT_CARD = { w: 116, h: 160 } as const;
// tint: 카드 용지 색, ink: 인쇄 색
const KIND_ART: Record<string, { icon: typeof Star; tint: string; ink: string }> = {
  역량: { icon: Brain, tint: "#d9d2ff", ink: "#4b3bc4" },
  자격증: { icon: Award, tint: "#f6e2a0", ink: "#9a6a00" },
  어학: { icon: Languages, tint: "#cfe6ff", ink: "#1d5fbf" },
  교육: { icon: GraduationCap, tint: "#cdeedd", ink: "#0f7a55" },
  프로젝트: { icon: Rocket, tint: "#ffd3e4", ink: "#b8356f" },
  경험: { icon: Briefcase, tint: "#ffdfc0", ink: "#b65c0c" },
};

export function NodeBox({ node, isNew, now, proof, recommended, rank, weight, compact, more }: {
  node: TreeNode; isNew?: boolean; now: Date; proof?: boolean; recommended?: boolean; rank?: number; weight?: 1 | 2 | 3; compact?: boolean; more?: number;
}) {
  const st = STATUS[nodeStatus(node)];
  const outcome = questOutcome(node);
  const title = node.state === "none" || proof ? outcome?.title ?? node.name : node.name;
  const opps = node.opportunities;
  const soonest = opps.length ? Math.min(...opps.map((o) => dday(o, now))) : null;
  const hasPosting = node.evidence?.some(s => s.reference.scope === "role" && (s.basis === "required" || s.basis === "preferred"));
  const credential = node.kind === "자격증" || node.kind === "어학";
  const source = credential ? outcome?.label : node.startup ? '창업 공고 근거' : hasPosting ? "공고 근거" : node.practice ? "직무 연습" : node.evidence?.some(s => s.basis === "activity") ? "연계 활동" : undefined;
  if (compact) {
    const stars = weight ?? 2;
    const status = nodeStatus(node);
    const art = KIND_ART[node.kind] ?? { icon: Sparkles, tint: "#e6e2d6", ink: "#55506a" };
    const glow = status === "done" ? "0 0 14px rgb(47 211 154 / 0.55)" : status === "go" ? "0 0 14px rgb(70 166 255 / 0.6)" : "none";
    return (
      <div title={`${title} · 중요도 ${stars}/3${node.credentialPriority ? ` · ${node.credentialPriority.label}` : ""}`} style={{ width: COMPACT_CARD.w, height: COMPACT_CARD.h, boxShadow: glow }}
        className={`retro-frame relative ${status === "lock" ? "grayscale" : ""} ${recommended ? "recommend-glow outline outline-2 outline-offset-2 outline-gold" : ""} ${isNew ? "unlock" : ""}`}>
        {/* 레트로 게임 패널: 어두운 외곽선, 분류 색 굵은 테, 크림색 종이 패널 */}
        <div className="retro-frame-color h-full" style={{ background: art.ink }}>
          <div className="paper-card flex h-full flex-col rounded-[4px] p-1.5 text-left text-[#241c2e]" style={{ background: `linear-gradient(165deg, #fbf6e6 0%, ${art.tint} 100%)` }}>
            <span className="flex items-center gap-1">
              <span className="flex" aria-label={`중요도 ${stars}/3`}>
                {[1, 2, 3].map((n) => <Star key={n} size={11} strokeWidth={1.5} className={n <= stars ? "text-[#8a5a00]" : "text-[#b9ad8c]"} fill={n <= stars ? "#f2b705" : "none"} />)}
              </span>
              {!!more && <span className="text-[10px] font-bold leading-none text-[#1d5fbf]" title={`누르면 하위 노드 ${more}개가 펼쳐져요`}>+{more}</span>}
              <span className={`ml-auto grid size-4 place-items-center rounded-full ${st.badge}`}><st.icon size={10} /></span>
            </span>
            <span className="mt-0.5 line-clamp-2 h-[27px] break-words text-[11px] font-bold leading-[1.2]">{title}</span>
            <span className="relative mt-1 grid h-[50px] place-items-center overflow-hidden rounded-sm border-2 border-[#2b2540] shadow-[inset_0_0_6px_rgb(0_0_0/0.25)]"
              style={{ background: `radial-gradient(circle at 50% 30%, #ffffff, ${art.tint} 55%, ${art.ink}66)` }}>
              <art.icon size={28} style={{ color: art.ink }} />
              {status === "done" && <>
                <span className="paper-foil absolute inset-0" />
                <span className="absolute -rotate-12 rounded-sm border-2 border-[#0f7a55] bg-[#fbf6e6]/85 px-1 font-display text-[11px] leading-4 text-[#0f7a55]">CLEAR</span>
              </>}
              {status === "lock" && <span className="absolute inset-0 grid place-items-center bg-[#241c2e]/45"><Lock size={18} className="text-white" /></span>}
            </span>
            <span className="mt-1 truncate text-[9px] leading-none text-[#4a4152]">{st.label}{node.required ? " · 트랙 기본" : node.mine ? " · 내 노드" : ""}</span>
            <span className="mt-auto flex items-center justify-between gap-1 text-[9px] leading-none">
              <span className="retro-chip" style={{ background: art.ink }}>{node.kind}</span>
              {opps.length > 0 && <span className="shrink-0 font-display text-[#241c2e]">기회 {opps.length}</span>}
            </span>
          </div>
        </div>
        {recommended && <span className="absolute -top-2 right-2 rounded bg-gold px-1 text-[9px] font-bold leading-4 text-on-gold">추천{rank ? ` ${rank}순위` : ""}</span>}
      </div>
    );
  }
  return (
    <div className={`${WEIGHT_BOX[weight ?? 2]} overflow-hidden rounded-md border-2 bg-panel text-left ${st.box} ${recommended ? "recommend-glow" : ""} ${isNew ? "unlock" : ""}`}>
      <div className={`flex items-center gap-2 px-2 ${weight === 3 ? "py-3" : "py-2"}`}>
        <span className={`grid size-7 shrink-0 place-items-center rounded ${st.badge}`}>
          <st.icon size={15} />
        </span>
        <span className="min-w-0">
          <span title={title} className={`block font-bold leading-tight ${weight === 3 ? "text-base" : "text-sm"}`}>{title}</span>
          {weight === 3 && <span className="flex items-center gap-0.5 text-[11px] font-bold text-gold"><Star size={11} fill="currentColor" /> 핵심 노드</span>}
          {recommended && <span className="block text-[11px] font-bold text-go">추천{rank ? ` ${rank}순위` : " 퀘스트"}</span>}
          {node.state === "none" && node.credentialEligibility &&
            <span className="block text-[11px] text-go">{node.credentialEligibility.label}</span>}
          <span className="block text-[11px] opacity-70">
            {node.state === "none" ? st.label : node.score ? `완료 · ${formatScore(node.skill, node.score)}` : node.state === "verified" ? "완료 · 검증됨" : "완료 · 자기 보고"}
            {node.credentialPriority && ` · ${node.credentialPriority.label}`}
            {node.required ? " · 트랙 기본" : ""}
            {node.mine ? " · 내 노드" : ""}
            {source && ` · ${source}`}
            {proof ? " · 증빙 첨부" : ""}
          </span>
        </span>
      </div>
      {opps.length > 0 && (
        <div className="flex items-center gap-1 bg-gold px-2 py-1 text-[11px] font-bold text-on-gold">
          <KeyRound size={12} />
          {isNew ? "새 기회 열림" : `기회 ${opps.length}건`}
          <span className="ml-auto">D-{soonest === 0 ? "Day" : soonest}</span>
        </div>
      )}
    </div>
  );
}

export function Legend() {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
      {Object.values(STATUS).map((s) => (
        <li key={s.label} className="flex items-center gap-1.5">
          <span className={`grid size-5 place-items-center rounded ${s.badge}`}>
            <s.icon size={12} />
          </span>
          {s.label}
        </li>
      ))}
      <li className="flex items-center gap-1.5">
        <span className="grid size-5 place-items-center rounded bg-gold text-on-gold">
          <KeyRound size={12} />
        </span>
        기회 열림
      </li>
    </ul>
  );
}

// 상태창: 내가 누구이고 어디까지 왔는지
export function StatusWindow({ profile, children, treeProgress }: {
  profile: Profile; children?: React.ReactNode; treeProgress?: ReturnType<typeof progress>;
}) {
  const job = jobById(profile.jobId);
  const dept = getDepartment(profile.departmentId);
  const prog = treeProgress ?? progress(profile);
  return (
    <section className="window p-4 sm:p-5">
      <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
        <div className="2xl:hidden"><Hayang owner={profile.pseudoId} jobId={profile.jobId} startup={careerInterestOf(profile) === "startup"} /></div>
        <div className="font-display leading-none">
          <span className="text-lg">Lv.</span>
          <span className="text-5xl">{prog.level}</span>
        </div>
        <div className="min-w-52 flex-1">
          <p className="flex flex-wrap items-center gap-1.5 text-sm text-ink/65">
            <EquippedTitle /> {dept?.name} {profile.grade}학년 · {profile.pseudoId}
          </p>
          <h1 className="text-xl font-bold">
            {careerInterestOf(profile) === 'startup' ? '창업 준비' : `취업 · ${job?.name}`}
            {profile.targetCompany && <span className="ml-2 align-middle text-sm font-bold text-gold">목표 · {profile.targetCompany} 입사</span>}
          </h1>
          <div className="mt-2 flex items-center gap-2">
            <div className="exp flex-1" role="progressbar" aria-valuenow={prog.pct} aria-valuemin={0} aria-valuemax={100} aria-label="경험치">
              <div className="h-full bg-gradient-to-r from-go to-edge transition-all" style={{ width: `${prog.pct}%` }} />
            </div>
            <span className="text-xs font-bold tabular-nums">EXP {prog.pct}%</span>
          </div>
        </div>
        {children}
      </div>
    </section>
  );
}
