"use client";
import { useEffect, useState } from "react";
import { Sparkles } from "lucide-react";
import type { NextMove } from "@/lib/nextMoves";

/** 스킬트리 위의 '다음 수' 띠. 노드를 완료하면 잠깐 다시 고르는 모습을 보여 주고 새 추천 셋을 띄운다 */
export function NextMoves({ moves, pulse, onPick, goal }: { moves: NextMove[]; pulse: string; onPick: (skill: string) => void; goal?: string }) {
  const [settled, setSettled] = useState(pulse);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(pulse), 700);
    return () => window.clearTimeout(timer);
  }, [pulse]);
  const thinking = settled !== pulse;
  if (!moves.length) return null;
  return (
    <div className="border-b border-line bg-go/5 px-3 py-2" aria-live="polite">
      <p className="flex items-center gap-1.5 text-xs font-bold text-go">
        <Sparkles size={13} className={thinking ? "next-spin" : ""} />
        {thinking ? "방금 찍은 노드를 반영해 다음 수를 다시 고르는 중…" : `AI 추천 · ${goal ? `${goal} 입사까지 ` : ""}지금 찍으면 좋은 노드`}
      </p>
      <ol className={`mt-1.5 grid gap-1.5 sm:grid-cols-3 ${thinking ? "next-thinking" : ""}`}>
        {moves.map((move, index) => (
          <li key={move.skill} className="next-move" style={{ animationDelay: `${index * 0.12}s` }}>
            <button type="button" onClick={() => onPick(move.skill)} disabled={thinking}
              className="h-full w-full rounded-md border border-go/60 bg-panel px-2 py-1.5 text-left hover:border-go hover:bg-go/10">
              <span className="block text-sm font-bold leading-tight"><span className="mr-1 text-go">{index + 1}</span>{move.name}</span>
              <span className="mt-0.5 block text-[11px] leading-tight text-ink/65">{move.reason}</span>
            </button>
          </li>
        ))}
      </ol>
    </div>
  );
}
