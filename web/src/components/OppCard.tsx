"use client";
import Link from "next/link";
import type { Recommendation } from "@/lib/engine";
import { DDay, TypeTag, VerdictBadge, VirtualTag } from "./ui";

export function OppCard({ r, now, isNew }: { r: Recommendation; now: Date; isNew?: boolean }) {
  const o = r.opp;
  // 지원금·혜택에 금액이 적혀 있으면 카드에서 바로 보이게 한다
  const money = o.facts?.find((f) => /지원금|혜택/.test(f.label))?.value.match(/(?:최대\s*)?\d[\d,.]*\s*(?:억|천만|백만|만)\s*원/)?.[0];
  // 수배서(현상금 포스터) 모양: 누런 종이, 큰 머리글, 가운데 초상 칸, 이름, 아래에 현상금 자리
  return (
    <Link href={`/opportunities/${o.id}`} className={`wanted block transition hover:-translate-y-0.5 ${isNew ? "unlock" : ""}`}>
      <div className="flex flex-wrap items-center gap-1.5">
        <TypeTag type={o.type} />
        {o.isVirtual && <VirtualTag />}
        <span className="ml-auto"><DDay opp={o} now={now} /></span>
      </div>
      <p className="wanted-head" aria-hidden>WANTED</p>
      <div className="wanted-photo">
        <span className="wanted-face">{(o.org || o.title).replace(/㈜|\(주\)|주식회사|\s/g, "").slice(0, 2)}</span>
        {isNew && <span className="wanted-stamp">새 기회</span>}
      </div>
      <p className="wanted-rule"><span>{o.type} 모집</span></p>
      <h3 className="wanted-name">{o.title}</h3>
      <div className="mt-1 flex items-end justify-between gap-2">
        <span className="wanted-bounty">{money ?? ""}</span>
        <span className="min-w-0 truncate text-right text-sm font-bold">{o.org}</span>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-1.5 border-t border-[#5a3d1e]/40 pt-2">
        <VerdictBadge v={r.verdict} />
      </div>
      <ul className="mt-1.5 space-y-0.5 text-xs text-[#4a3319]">
        {r.reasons.slice(0, 3).map((x) => (
          <li key={x}>· {x}</li>
        ))}
      </ul>
      {r.retrievalEvidence?.[0] && <blockquote className="mt-2 line-clamp-3 border-l-2 border-[#5a3d1e]/50 pl-2 text-xs text-[#4a3319]/90">
        {r.retrievalEvidence[0].sectionId.startsWith("title:") ? "공고 제목" : "공고 원문"} · {r.retrievalEvidence[0].quote}
      </blockquote>}
    </Link>
  );
}
