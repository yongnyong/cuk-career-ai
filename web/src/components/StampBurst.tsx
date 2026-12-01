"use client";
import { useEffect, useState } from "react";

const SPARKS = 14;

/** 노드를 완료한 순간 화면 가운데에서 터지는 도장 효과. key를 바꿔 다시 띄운다 */
export function StampBurst({ name }: { name: string }) {
  const [gone, setGone] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setGone(true), 1100);
    return () => window.clearTimeout(timer);
  }, []);
  if (gone) return null;
  return (
    <div className="pointer-events-none fixed inset-0 z-40 grid place-items-center" aria-hidden>
      <div className="relative grid size-56 place-items-center">
        <span className="stamp-ring absolute inset-0 rounded-full border-4 border-ok" />
        <span className="stamp-ring stamp-ring-2 absolute inset-0 rounded-full border-2 border-gold" />
        {Array.from({ length: SPARKS }, (_, index) => (
          <span key={index} className="stamp-spark absolute left-1/2 top-1/2 h-1.5 w-6 rounded-full"
            style={{ rotate: `${(360 / SPARKS) * index}deg`, background: index % 2 ? "var(--color-gold)" : "var(--color-ok)", animationDelay: `${(index % 3) * 0.03}s` }} />
        ))}
        <p className="stamp-mark relative max-w-52 rounded-md border-2 border-ok bg-panel px-3 py-2 text-center text-sm font-bold text-ok shadow-[0_0_30px_rgb(47_211_154/0.5)]">
          <span className="block font-display text-2xl leading-none">CLEAR</span>
          <span className="mt-1 block leading-tight text-ink">{name}</span>
        </p>
      </div>
    </div>
  );
}
