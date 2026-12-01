"use client";
import { useEffect, useMemo, useState } from "react";
import { Link2, Swords } from "lucide-react";
import { useStore } from "@/lib/store";
import { buildCareerPath } from "@/lib/engine";
import { PERSONAS } from "@/lib/data/personas";
import { careerInterestOf } from "@/lib/interest";
import { evolution, outfitFor, stageTitle } from "@/lib/hayang";
import { decodeDuelist, duel, duelistOf, encodeDuelist, type Duelist, type Together } from "@/lib/duel";
import { HayangFigure } from "@/components/Hayang";

const FRIEND_KEY = "duel-friend";

type Result = ReturnType<typeof duel>;
const evoOf = (who: Duelist) => evolution(who.nodes.map((n) => ({ state: n.done ? "self" : "none" })));
// 같이 할 일 종류별 버튼 테 색
const MOVE_COLOR: Record<Together["type"], string> = { both: "#d9480f", teach: "#2b8a3e", learn: "#1864ab", kind: "#862e9c" };

/** 이름·진화 단계·노드 진행 막대를 담은 상태 패널 */
function Plate({ who, numbers }: { who: Duelist; numbers?: boolean }) {
  const evo = evoOf(who);
  return (
    <div className="retro-plate w-[46%] min-w-36 max-w-56 px-2 py-1.5">
      <p className="flex items-baseline justify-between gap-2">
        <span className="truncate text-sm font-bold">{who.name}</span>
        <span className="shrink-0 font-display text-xs" title="하양이 진화 단계">Lv{evo.stage}</span>
      </p>
      <div className="mt-1 flex items-center gap-1">
        <span className="rounded-sm bg-[#2b2540] px-1 text-[9px] font-bold leading-4 text-[#f7c63d]">노드</span>
        <span className="h-2.5 flex-1 overflow-hidden rounded-full border-2 border-[#2b2540] bg-[#cfc7b0]">
          <span className="duel-bar block h-full bg-[#2fb36a]" style={{ width: `${evo.total ? (evo.done / evo.total) * 100 : 0}%` }} />
        </span>
      </div>
      <p className="mt-0.5 flex justify-between gap-2 text-[10px] text-[#4a4152]">
        <span className="truncate">{stageTitle(evo.stage, outfitFor(who.jobId, who.startup))}</span>
        {numbers && <span className="shrink-0 font-display text-[#241c2e]">{evo.done}/{evo.total}</span>}
      </p>
    </div>
  );
}

/** 대전 화면에서 내 쪽에 세우는 하양이 뒷모습(직접 그린 그림: 복슬복슬한 털, 양옆 뿔, 과잠 등판, 꼬리) */
function HayangBack() {
  const line = { stroke: "#2b2540", strokeWidth: 2.5, strokeLinejoin: "round" as const };
  return (
    <svg viewBox="0 0 120 150" className="h-40 w-32 drop-shadow-[0_6px_10px_rgb(0_0_0/0.35)]" role="img" aria-label="하양이 뒷모습">
      {/* 다리와 신발 */}
      <rect x="44" y="124" width="12" height="16" rx="5" fill="#fff" {...line} />
      <rect x="64" y="124" width="12" height="16" rx="5" fill="#fff" {...line} />
      <ellipse cx="50" cy="141" rx="9" ry="5" fill="#2b2540" />
      <ellipse cx="70" cy="141" rx="9" ry="5" fill="#2b2540" />
      {/* 과잠 소매와 등판 */}
      <rect x="22" y="86" width="16" height="34" rx="8" fill="#f4f1ea" {...line} />
      <rect x="82" y="86" width="16" height="34" rx="8" fill="#f4f1ea" {...line} />
      <rect x="22" y="112" width="16" height="8" rx="3" fill="#1d2a6b" {...line} />
      <rect x="82" y="112" width="16" height="8" rx="3" fill="#1d2a6b" {...line} />
      <path d="M36 84 Q60 74 84 84 L86 124 Q60 132 34 124 Z" fill="#1d2a6b" {...line} />
      <path d="M35 118 Q60 126 85 118" fill="none" stroke="#f4f1ea" strokeWidth="3" />
      <text x="60" y="108" textAnchor="middle" fontSize="15" fontWeight="800" fill="#f4f1ea" letterSpacing="1">CUK</text>
      {/* 꼬리 */}
      <circle cx="60" cy="126" r="7" fill="#fff" {...line} />
      {/* 뿔: 머리 양옆으로 말려 나온다 */}
      {[18, 102].map((x) => <g key={x}>
        <ellipse cx={x} cy="58" rx="13" ry="15" fill="#9a6a3a" {...line} />
        <ellipse cx={x} cy="60" rx="6" ry="7" fill="#c9965c" stroke="#2b2540" strokeWidth="1.5" />
      </g>)}
      {/* 뒤통수 털: 구름처럼 겹친 원 */}
      <g fill="#fff" {...line}>
        {[[60, 20, 15], [38, 28, 15], [82, 28, 15], [26, 48, 15], [94, 48, 15], [34, 70, 15], [86, 70, 15], [60, 80, 15]].map(([cx, cy, r]) => <circle key={`${cx}-${cy}`} cx={cx} cy={cy} r={r} />)}
      </g>
      <circle cx="60" cy="50" r="33" fill="#fff" />
      {/* 털 결 */}
      <g fill="none" stroke="#cfd3e6" strokeWidth="2" strokeLinecap="round">
        <path d="M44 40 q6 -6 12 0" /><path d="M64 34 q6 -6 12 0" /><path d="M50 58 q6 -6 12 0" /><path d="M70 54 q6 -6 12 0" /><path d="M40 66 q5 -5 10 0" />
      </g>
    </svg>
  );
}

/** 레트로 게임의 대결 화면처럼: 상대는 오른쪽 위, 나는 왼쪽 아래. 버튼은 싸움 기술이 아니라 둘이 같이 할 일이다 */
function Battle({ me, rival, result }: { me: Duelist; rival: Duelist; result: Result }) {
  const [move, setMove] = useState<number | null>(null);
  const chosen = move === null ? null : togetherText(result.together[move], rival.name);
  return (
    <div>
      <div className="relative h-64 overflow-hidden rounded-lg border-[3px] border-[#2b2540] sm:h-72"
        style={{ background: "linear-gradient(#1b1d4a 0%, #3a3390 52%, #5a4bc0 52%, #2a2468 100%)" }}>
        <div className="absolute left-2 top-2 w-full"><Plate who={rival} /></div>
        <div className="duel-in-right absolute right-[9%] top-[5%] flex flex-col items-center">
          <span className="absolute bottom-[-6%] h-[22%] w-[150%] rounded-[50%] bg-[#8d7df0]/60" />
          <HayangFigure stage={evoOf(rival).stage} outfit={outfitFor(rival.jobId, rival.startup)} size="sm" />
        </div>
        <div className="duel-in-left absolute bottom-[-9%] left-[9%] flex flex-col items-center">
          <span className="absolute bottom-[4%] h-[20%] w-[150%] rounded-[50%] bg-[#8d7df0]/60" />
          <div className="relative"><HayangBack /></div>
        </div>
        <span className="duel-vs absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 font-display text-5xl text-gold drop-shadow-[0_3px_0_#2b2540]" aria-hidden>VS</span>
        <div className="absolute bottom-2 right-2 flex w-full justify-end"><Plate who={me} numbers /></div>
      </div>
      <div className="retro-plate mt-2 min-h-14 px-3 py-2 text-sm" aria-live="polite">
        {chosen ? <><b>{chosen.tag} · {chosen.text}</b><span className="block text-xs text-[#4a4152]">{chosen.hint}</span></>
          : result.together.length ? <b>{rival.name}와(과) 무엇을 같이 할까요?</b>
          : <span>겹치는 준비가 아직 없어요. 다른 상대를 골라 보세요.</span>}
      </div>
      <div className="mt-2 grid grid-cols-2 gap-2">
        {result.together.map((item, index) => {
          const t = togetherText(item, rival.name);
          return (
            <button key={index} type="button" onClick={() => setMove(index)} aria-pressed={move === index}
              className={`retro-frame duel-item text-left ${move === index ? "outline outline-2 outline-offset-2 outline-gold" : ""}`} style={{ animationDelay: `${0.4 + index * 0.1}s` }}>
              <span className="retro-frame-color block" style={{ background: MOVE_COLOR[item.type] }}>
                <span className="paper-card block rounded-[4px] bg-[#fbf6e6] px-2 py-1.5 text-[#241c2e]">
                  <span className="block truncate text-center text-sm font-bold">{t.text}</span>
                  <span className="mt-1 flex items-center justify-between gap-1 text-[10px]">
                    <span className="retro-chip" style={{ background: MOVE_COLOR[item.type] }}>{t.tag}</span>
                    <span className="font-display">{item.kind}</span>
                  </span>
                </span>
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

function togetherText(item: Together, other: string) {
  if (item.type === "both") return { tag: "같이 시작", text: item.name, hint: "둘 다 아직이에요. 날짜를 정해 같이 해요." };
  if (item.type === "teach") return { tag: "내가 도와주기", text: item.name, hint: `내가 먼저 해 봤어요. ${other}에게 알려 줄 수 있어요.` };
  if (item.type === "learn") return { tag: "물어보기", text: item.name, hint: `${other}이(가) 먼저 해 봤어요. 어떻게 했는지 물어봐요.` };
  return { tag: `${item.kind} 짝`, text: `${item.mine} ↔ ${item.theirs}`, hint: "서로 다른 준비지만 같은 분류예요. 일정을 맞춰 같이 해요." };
}

/** 홈의 스킬트리 대전. 승패는 내지 않고, 두 트리를 비교해 둘이 같이 하면 좋은 일을 보여 준다 */
export function Duel() {
  const s = useStore();
  const p = s.profile!;
  const now = s.nowDate;
  const [friend, setFriend] = useState<Duelist | null>(null);
  const [picked, setPicked] = useState<string>("");
  const [copied, setCopied] = useState(false);

  // 친구가 보낸 링크(?vs=)로 들어왔으면 그 트리를 상대로 둔다. 한 번 받은 친구는 이 브라우저에 남겨 둔다
  useEffect(() => {
    const t = window.setTimeout(() => {
      try {
        const code = new URLSearchParams(window.location.search).get("vs");
        const found = decodeDuelist(code ?? localStorage.getItem(FRIEND_KEY) ?? "");
        if (!found) return;
        if (code) localStorage.setItem(FRIEND_KEY, code);
        setFriend(found);
        if (code) setPicked("friend");
      } catch { /* 저장소 없음 */ }
    }, 0);
    return () => window.clearTimeout(t);
  }, []);

  const me = useMemo(() => duelistOf(p.pseudoId, "나", p.jobId, careerInterestOf(p) === "startup", s.careerPath?.tree ?? []), [p, s.careerPath]);
  const rivals = useMemo(() => {
    const demo = PERSONAS.filter((x) => x.profile.pseudoId !== p.pseudoId).map((x) => ({
      id: x.id,
      who: duelistOf(x.label, x.desc, x.profile.jobId, careerInterestOf(x.profile) === "startup", buildCareerPath(x.profile, s.opportunities, now, [], s.startupCatalog).tree),
    }));
    return friend ? [{ id: "friend", who: { ...friend, desc: friend.desc || "친구" } }, ...demo] : demo;
  }, [p.pseudoId, s.opportunities, s.startupCatalog, now, friend]);
  const rival = (rivals.find((x) => x.id === picked) ?? rivals[0])?.who;
  const result = useMemo(() => rival && duel(me, rival), [me, rival]);
  if (!rival || !result || me.nodes.length === 0) return null;

  const share = async () => {
    const url = `${window.location.origin}/?vs=${encodeDuelist({ ...me, desc: "친구" })}`;
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch { window.prompt("이 주소를 복사해 친구에게 보내세요", url); }
  };
  const pct = (x: { done: number; total: number }) => (x.total ? (x.done / x.total) * 100 : 0);

  return (
    <section className="window overflow-hidden" aria-label="스킬트리 대전">
      <div className="flex flex-wrap items-center gap-2 border-b-2 border-edge bg-navy px-4 py-2 text-white">
        <h2 className="flex items-center gap-1.5 font-bold"><Swords size={16} /> 스킬트리 대전</h2>
        <span className="text-xs text-white/75">이기고 지는 것보다, 둘이 같이 하면 좋은 걸 찾아요</span>
        <button className="btn-ghost ml-auto !border-white/40 !px-2 !py-1 text-xs !text-white" onClick={share}>
          <Link2 size={13} /> {copied ? "복사했어요" : "내 대전 링크 복사"}
        </button>
      </div>
      <div className="flex flex-wrap gap-1.5 px-4 pt-3">
        {rivals.map((x) => (
          <button key={x.id} onClick={() => setPicked(x.id)} aria-pressed={x.who === rival}
            className={`chip border px-2 py-1 text-xs ${x.who === rival ? "border-gold bg-gold font-bold text-on-gold" : "border-line bg-panel"}`}>
            {x.id === "friend" ? `친구 ${x.who.name}` : `${x.who.name} · 시연 계정`}
          </button>
        ))}
      </div>

      <div key={rival.name + rival.jobId} className="grid gap-4 p-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,4fr)]">
        <Battle me={me} rival={rival} result={result} />
        <div className="rounded-md border-2 border-line bg-panel p-3">
          <h3 className="text-sm font-bold">분류별 진행 · 나 vs {rival.name}</h3>
          <ul className="mt-3 space-y-1.5">
            {result.axes.map((axis) => (
              <li key={axis.kind} className="grid grid-cols-[1fr_4.5rem_1fr] items-center gap-2 text-[11px]">
                <span className="flex h-3 justify-end overflow-hidden rounded-full bg-line">
                  <span className="duel-bar block h-full rounded-full bg-go" style={{ width: `${pct(axis.me)}%` }} />
                </span>
                <span className="text-center font-bold">{axis.kind}<span className="block font-normal text-ink/60">{axis.me.done}/{axis.me.total} · {axis.other.done}/{axis.other.total}</span></span>
                <span className="flex h-3 overflow-hidden rounded-full bg-line">
                  <span className="duel-bar block h-full rounded-full bg-gold" style={{ width: `${pct(axis.other)}%` }} />
                </span>
              </li>
            ))}
          </ul>
          <div className="mt-3 border-t border-line pt-2">
            <p className="text-[11px] text-ink/70">둘이 합쳐 노드 <b className="text-ink">{result.team.done}</b>/{result.team.total} 완료</p>
            <div className="mt-1 h-2 overflow-hidden rounded-full bg-line">
              <div className="duel-bar h-full rounded-full bg-gradient-to-r from-go via-ok to-gold" style={{ width: `${pct(result.team)}%` }} />
            </div>
          </div>
        </div>
      </div>
      <p className="px-4 pb-3 text-[11px] text-ink/50">시연 계정은 가상의 학생이에요. 링크에는 닉네임과 트리 진행 상황만 담기고 서버에 저장되지 않아요.</p>
    </section>
  );
}
