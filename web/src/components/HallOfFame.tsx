"use client";
import { useState } from "react";
import { Check, Crown, ExternalLink, Star } from "lucide-react";
import { fameFor, fameTree, mentorScore } from "@/lib/data/hallOfFame";
import { skillById } from "@/lib/data/catalog";
import { getDepartment } from "@/lib/data/departments";
import { toTreeNodes } from "@/lib/customTree";
import type { Profile } from "@/lib/types";
import { careerInterestOf } from "@/lib/interest";
import { outfitFor } from "@/lib/hayang";
import { HayangFigure } from "@/components/Hayang";

/** 명예의 전당: 공개 이력으로 정리한 선배·전문가의 길과 멘토 따라잡기 점수 */
export function HallOfFame({ profile, onMentor }: { profile: Profile; onMentor: (id: string | undefined) => void }) {
  // 고근수 교수 항목은 발표자 시연 계정에서만 보인다
  const only = (list: ReturnType<typeof fameFor>["mine"]) => list.filter((e) => e.id !== "ko-keunsoo" || profile.pseudoId === "demo-hoyong");
  const fame = fameFor(profile.departmentId);
  const mine = only(fame.mine), others = only(fame.others);
  // 다른 학과 인물은 펼쳤을 때만 보인다. 멘토로 지정한 인물은 늘 보인다
  const [showOthers, setShowOthers] = useState(false);
  const shown = [...mine, ...others.filter((e) => showOthers || e.id === profile.mentorId)];
  const [openId, setOpenId] = useState(profile.mentorId ?? mine[0]?.id);
  const entry = shown.find((e) => e.id === openId) ?? shown[0];
  if (!entry) return null;
  const dept = getDepartment(profile.departmentId)?.name;
  const steps = toTreeNodes(fameTree(entry, profile.skills)).nodes;
  const byId = new Map(entry.nodes.map((n) => [n.id, n]));
  const score = mentorScore(entry, profile.skills);
  const isMentor = profile.mentorId === entry.id;
  const outfit = outfitFor(profile.jobId, careerInterestOf(profile) === "startup");
  // 순위표 점수: 실제 따라잡기 점수가 있으면 그것을, 아직 0점이면 계정마다 정해지는 임의 점수(35~98)를 쓴다.
  // 임의 점수는 인물에 대한 평가가 아니라 화면을 채우는 시연용 숫자이고, 화면에도 그렇게 적는다. 아래 상세의 점수는 항상 실제 값이다
  const shuffle = (id: string) => [...`${profile.pseudoId}:${id}`].reduce((hash, ch) => (Math.imul(hash, 31) + ch.charCodeAt(0)) >>> 0, 7);
  // 발표자 시연 계정에서는 소속 학과 교수 두 분을 순위표 맨 위에 고정한다(임의 점수로 표시된다)
  const pinned = profile.pseudoId === "demo-hoyong" ? ["ko-keunsoo", "jeong-donghwa"] : [];
  const ranked = shown.map((e) => {
    if (pinned.includes(e.id)) return { e, points: 99 - pinned.indexOf(e.id), random: true };
    const real = mentorScore(e, profile.skills);
    return { e, points: real.score > 0 ? real.score : 35 + (shuffle(e.id) % 64), random: real.score === 0 };
  }).sort((x, y) => y.points - x.points || shuffle(x.e.id) - shuffle(y.e.id));
  const podium = ranked.slice(0, 3);
  const PODIUM = [{ at: 1, height: "h-16", tone: "from-[#cfd6e6] to-[#8f9bb5]" }, { at: 0, height: "h-24", tone: "from-gold to-[#f08a5d]" }, { at: 2, height: "h-11", tone: "from-[#e0a36b] to-[#a8683a]" }];

  return (
    <section className="card p-5">
      <h2 className="flex items-center gap-1.5 font-bold"><Crown size={16} className="text-gold" /> 명예의 전당 <span className="text-sm font-normal text-ink/60">따라 걷고 싶은 길을 멘토로 지정해 보세요</span></h2>
      <div className="mt-4">
        <div className="grid overflow-hidden rounded-lg border-2 border-edge lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
          {/* 순위표 */}
          <div className="bg-gradient-to-b from-[#1b2a6b]/90 to-[#111a44]/90 p-3">
            <p className="mb-2 flex items-center justify-between gap-2 rounded-md bg-[#0b1233]/70 px-3 py-1.5 text-sm font-bold">
              <span>내 따라잡기 순위</span>
              <span className="text-[11px] font-normal text-ink/60">{ranked.some((x) => x.random) ? "시연용 임의 점수 포함" : "따라잡기 점수순"}</span>
            </p>
            <ol className="space-y-1">
              {ranked.map(({ e, points }, index) => {
                const rank = index + 1;
                return (
                  <li key={e.id}>
                    <button onClick={() => setOpenId(e.id)} aria-pressed={e.id === entry.id}
                      className={`fame-row flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left ${e.id === entry.id ? "bg-go/30 ring-2 ring-go" : "bg-white/5 hover:bg-white/10"}`} style={{ animationDelay: `${index * 0.05}s` }}>
                      <span className={`w-6 shrink-0 text-center font-display text-lg ${rank === 1 ? "text-gold" : rank <= 3 ? "text-white" : "text-ink/50"}`}>{rank}</span>
                      <span className="grid size-8 shrink-0 place-items-center rounded-md bg-gradient-to-br from-gold to-[#f08a5d] font-display text-sm text-on-gold">{e.name[0]}</span>
                      <span className="min-w-0 flex-1">
                        <span className="flex items-center gap-1 truncate text-sm font-bold">{e.name}
                          {profile.mentorId === e.id && <span className="shrink-0 rounded bg-gold px-1 text-[9px] text-on-gold">내 멘토</span>}
                          {e.departments.includes(profile.departmentId) && <span className="shrink-0 rounded bg-go/30 px-1 text-[9px] font-normal text-go">{dept}</span>}
                        </span>
                        <span className="block truncate text-[11px] text-ink/60">{e.field} · {e.role}</span>
                      </span>
                      <span className="shrink-0 text-right font-display text-base text-gold">{points}<span className="text-[10px] text-ink/60">점</span></span>
                    </button>
                  </li>
                );
              })}
            </ol>
            {others.length > 0 && (
              <button className="btn-ghost mt-2 w-full !py-1 text-xs" onClick={() => setShowOthers((v) => !v)}>
                {showOthers ? "내 학과 인물만 보기" : `다른 학과 인물도 보기 (${others.length})`}
              </button>
            )}
          </div>
          {/* 시상대: 따라잡기 점수 1~3위 */}
          <div className="relative flex min-h-56 items-end justify-center gap-2 overflow-hidden bg-gradient-to-b from-[#2a2f6b] via-[#3a3390] to-[#1b1d4a] px-3 pt-6" aria-label="따라잡기 점수 시상대">
            {[["8%", "12%", "#f7c63d"], ["22%", "30%", "#2fd39a"], ["70%", "10%", "#ff7ab6"], ["86%", "26%", "#46a6ff"], ["52%", "6%", "#f7c63d"], ["38%", "18%", "#ff7ab6"]].map(([left, top, color]) =>
              <span key={left} className="fame-confetti absolute size-2 rotate-45" style={{ left, top, background: color }} />)}
            {PODIUM.filter((slot) => podium[slot.at]).map((slot) => {
              const { e, points } = podium[slot.at];
              return (
                <button key={e.id} onClick={() => setOpenId(e.id)} className="fame-rise flex w-[30%] max-w-36 flex-col items-center" style={{ animationDelay: `${0.15 * (2 - slot.at)}s` }}>
                  {/* 순위 숫자는 하양이 머리 위에, 이름과 점수는 단상에 적는다 */}
                  <span className={`flex items-center gap-1 font-display leading-none drop-shadow-[0_2px_0_#2b2540] ${slot.at === 0 ? "text-4xl text-gold" : "text-2xl text-white"}`}>
                    {slot.at === 0 && <Crown size={20} fill="currentColor" />}{slot.at + 1}
                  </span>
                  <HayangFigure stage={5} outfit={outfit} size={slot.at === 0 ? "md" : "sm"} />
                  <span className={`mt-1 flex w-full flex-col items-center justify-start rounded-t-md border-x-[3px] border-t-[3px] border-[#2b2540] bg-gradient-to-b px-1 pt-1.5 text-[#2b2540] ${slot.height} ${slot.tone}`}>
                    <span className="max-w-full truncate text-sm font-bold">{e.name}</span>
                    <span className="font-display text-xs">{points}점</span>
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 className="text-lg font-bold">{entry.name} <span className="text-sm font-normal text-ink/60">{entry.role}</span></h3>
              <p className="mt-1 text-sm text-ink/80">{entry.summary}</p>
            </div>
            <button className={isMentor ? "btn-ghost" : "btn-gold"} onClick={() => onMentor(isMentor ? undefined : entry.id)}>
              {isMentor ? "멘토 해제" : "멘토로 지정"}
            </button>
          </div>
          {score.linked > 0 && <div className="rounded-md bg-paper p-3">
            <p className="text-sm">{entry.name}까지 <b className="text-gold">{score.score}점</b> <span className="text-xs text-ink/60">· 내 트리와 이어지는 단계 {score.done}/{score.linked} 완료 · 중요도(★)와 인증 여부 반영</span></p>
            <div className="mt-2 h-2 overflow-hidden rounded-full bg-line"><div className="h-full bg-gradient-to-r from-go to-gold" style={{ width: `${score.score}%` }} /></div>
          </div>}
          <ol className="relative space-y-2 border-l-2 border-line pl-4">
            {steps.map((step) => {
              const n = byId.get(step.skill)!;
              const mine = n.skill ? skillById(n.skill)?.name : undefined;
              return (
                <li key={n.id} className="relative">
                  <span className={`absolute -left-[23px] top-1.5 grid size-3.5 place-items-center rounded-full ${step.state !== "none" ? "bg-ok" : "border-2 border-line bg-panel"}`} />
                  <p className="flex flex-wrap items-center gap-1.5 text-sm font-bold">
                    {n.name}
                    <span className="flex">{[1, 2, 3].map((w) => <Star key={w} size={11} className={w <= n.weight ? "text-gold" : "text-ink/25"} fill={w <= n.weight ? "currentColor" : "none"} />)}</span>
                    <span className="text-[10px] font-normal text-ink/60">{n.kind}</span>
                  </p>
                  <p className="text-xs text-ink/75">{n.detail}</p>
                  {mine && (
                    <p className={`mt-0.5 flex items-center gap-1 text-[11px] ${step.state !== "none" ? "text-ok" : "text-go"}`}>
                      {step.state !== "none" ? <Check size={11} /> : "→"} 내 트리에서는 ‘{mine}’{step.state !== "none" ? " 완료" : "부터 시작"}
                    </p>
                  )}
                </li>
              );
            })}
          </ol>
          <p className="text-[11px] text-ink/50">
            공개된 이력을 바탕으로 정리한 예시 트리이며 본인이 작성하거나 검토한 것이 아니에요. 출처: <a href={entry.source.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 underline">{entry.source.label} <ExternalLink size={10} /></a>
            {entry.more?.map((m) => (
              <span key={m.url}> · <a href={m.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 underline">{m.label} <ExternalLink size={10} /></a></span>
            ))}
          </p>
        </div>
      </div>
    </section>
  );
}
