"use client";
import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ChevronRight, KeyRound } from "lucide-react";
import { useStore } from "@/lib/store";
import { useMounted } from "@/lib/useMounted";
import { buildCareerPath, dday } from "@/lib/engine";
import { DEPARTMENTS } from "@/lib/data/departments";
import { PERSONAS } from "@/lib/data/personas";
import { jobById } from "@/lib/data/catalog";
import { recommendedTitle } from "@/lib/questOutcome";
import { nextMoves } from "@/lib/nextMoves";
import { careerInterestOf } from "@/lib/interest";
import { unifiedTree } from "@/lib/treeProgression";
import { questProgress } from "@/lib/quest";
import { StatusWindow } from "@/components/quest-ui";
import { LandingTree } from "@/components/LandingTree";
import { OppCard } from "@/components/OppCard";
import { AiNotice, DDay } from "@/components/ui";
import { AssistantHero } from "@/components/Assistant";
import { Duel } from "@/components/Duel";
import { GrowthReplayButton } from "@/components/GrowthReplay";

const STEPS = [
  { title: "학과·학년·가진 것을 고른다", text: "이름과 학번은 묻지 않아요. 1분이면 끝나요." },
  { title: "목표 직무까지 스킬트리가 생긴다", text: "어학, 자격증, 프로젝트가 순서대로 이어져요." },
  { title: "공고가 올라오면 노드에서 기회가 열린다", text: "지원 자격은 충족, 미충족, 확인 필요로 나눠 알려줘요." },
];

function Landing() {
  const s = useStore();
  const router = useRouter();
  const demo = PERSONAS[0];
  const [demoBusy, setDemoBusy] = useState(false);
  const [demoError, setDemoError] = useState("");
  const now = s.nowDate;
  const previewTree = useMemo(() => {
    const { tree } = buildCareerPath(demo.profile, s.opportunities, now, []);
    return tree;
  }, [demo, now, s.opportunities]);

  return (
    <div className="space-y-12">
      <section className="grid items-center gap-8 pt-4 lg:grid-cols-[5fr_6fr]">
        <div>
          <h1 className="font-display text-4xl leading-tight sm:text-5xl">
            공지는 올라왔는데
            <br />
            나만 몰랐다
          </h1>
          <p className="mt-4 max-w-md text-ink/75">
            가톨릭대학교 {DEPARTMENTS.length}개 학과 누구나, 목표 직무를 고르면 준비할 것들이 스킬트리로 이어져요. 현장실습과 창업지원 공고가
            올라오면 내 트리의 해당 노드에서 기회가 열려요.
          </p>
          <div className="mt-6 flex flex-wrap gap-3">
            <Link href={s.session ? "/onboarding" : "/signup"} className="btn-gold">
              내 스킬트리 만들기
            </Link>
            <button className="btn-ghost" disabled={demoBusy || !s.ready} onClick={async () => {
              setDemoBusy(true);
              setDemoError("");
              const error = await s.loginDemo(demo.id, demo.profile);
              setDemoBusy(false);
              if (error) return setDemoError(error);
              router.push("/tree");
            }}>
              {demo.label}의 트리로 둘러보기
            </button>
          </div>
          {demoError && <p role="alert" className="mt-2 text-sm text-danger">{demoError}</p>}
        </div>

        <div className="window min-w-0 overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-1 border-b-2 border-edge bg-navy px-4 py-2 text-sm text-white">
            <span className="font-bold">{demo.label}의 스킬트리</span>
            <span className="text-white/70">{demo.desc}</span>
          </div>
          <LandingTree tree={previewTree} goal={jobById(demo.profile.jobId)?.name ?? "목표 직무"} />
        </div>
      </section>

      <section>
        <h2 className="text-lg font-bold">이렇게 써요</h2>
        <ol className="mt-3 grid gap-x-8 gap-y-4 border-t-2 border-edge pt-4 sm:grid-cols-3">
          {STEPS.map((x, i) => (
            <li key={x.title}>
              <span className="font-display text-2xl text-ink/40">{i + 1}</span>
              <h3 className="font-bold">{x.title}</h3>
              <p className="mt-1 text-sm text-ink/70">{x.text}</p>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}

function Today() {
  const s = useStore();
  const p = s.profile!;
  const now = s.nowDate;
  const recs = s.recommendations;
  const urgent = [...recs].sort((a, b) => dday(a.opp, now) - dday(b.opp, now)).slice(0, 3);
  const { recommendedQuest: next, treeProgress, tree } = s.careerPath!;
  const nextNode = next && tree.find(n => n.skill === next.skillId);
  // 스킬트리 화면의 ‘지금 찍으면 좋은 노드’와 같은 규칙으로 추천 순위를 매긴다
  const mode = careerInterestOf(p);
  const moves = useMemo(() => nextMoves(unifiedTree(tree, mode, next?.skillId), { recommended: next?.skillId }), [tree, mode, next?.skillId]);
  const ranks = useMemo(() => new Map(moves.map((move, index) => [move.skill, index + 1])), [moves]);
  const quests = s.followed
    .map((id) => s.opportunities.find((o) => o.id === id))
    .filter((o) => o !== undefined && dday(o, now) >= 0)
    .map((o) => o!)
    .sort((a, b) => dday(a, now) - dday(b, now));
  const fresh = s.opportunities.filter((o) => s.newOpps.includes(o.id));

  return (
    <div className="space-y-8">
      <StatusWindow profile={p} treeProgress={treeProgress}>
        <GrowthReplayButton intro />
        <Link href="/tree" className="btn-primary">
          스킬트리 열기 <ChevronRight size={16} />
        </Link>
      </StatusWindow>

      {fresh.length > 0 && (
        <section className="unlock rounded-lg border-2 border-edge bg-gold text-on-gold p-4">
          <h2 className="flex items-center gap-1.5 font-bold">
            <KeyRound size={16} /> 새 기회가 열렸어요
          </h2>
          <ul className="mt-2 space-y-1">
            {fresh.map((o) => (
              <li key={o.id}>
                <Link href={`/opportunities/${o.id}`} onClick={() => s.clearNew()} className="flex items-center gap-2 text-sm font-semibold underline">
                  {o.title} <DDay opp={o} now={now} />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* 창업 계정의 퀘스트는 직무용 방사형 그림에 맞지 않아 홈에서는 보여 주지 않는다 */}
      {mode !== "startup" && <section aria-label="내 스킬트리">
        <div className="flex items-baseline justify-between border-b-2 border-edge pb-2">
          <h2 className="text-lg font-bold">내 스킬트리{moves.length > 0 && <span className="ml-2 text-xs font-semibold text-gold">빛나는 노드가 추천 · 숫자는 우선순위</span>}</h2>
          <Link href="/tree" className="text-sm font-semibold underline">크게 보기</Link>
        </div>
        <div className="window mx-auto mt-4 max-w-2xl overflow-hidden">
          <LandingTree tree={tree} goal={jobById(p.jobId)?.name ?? "목표 직무"} owner="나" ranks={ranks} />
        </div>
      </section>}

      <Duel />

      <div className="grid gap-8 lg:grid-cols-2">
        <div className="space-y-6">
          <section>
            <h2 className="border-b-2 border-edge pb-2 text-lg font-bold">오늘 할 일</h2>
            {next && nextNode && (
              // 추천 퀘스트는 게임의 시스템 알림 창처럼 띄운다
              <div className="system-window mt-4" role="group" aria-label="추천 퀘스트">
                <span className="system-corner left-0 top-0" /><span className="system-corner right-0 top-0 rotate-90" />
                <span className="system-corner bottom-0 right-0 rotate-180" /><span className="system-corner bottom-0 left-0 -rotate-90" />
                <span className="system-crest" />
                <p className="system-title">퀘스트 : {recommendedTitle(nextNode, next)}</p>
                <p className="mt-2 text-sm text-[#cfe6ff]">[{nextNode.kind}] 지금 도전하면 좋은 추천 퀘스트예요.</p>
                <div className="mt-5 flex flex-wrap justify-center gap-4">
                  <Link href="/tree" className="system-btn">스킬트리 열기</Link>
                  <Link href="/opportunities" className="system-btn">기회 보기</Link>
                </div>
              </div>
            )}
            <ul className="divide-y divide-line">
              {quests.map((o) => {
                const qp = questProgress(o, s.quests[o.id]);
                return (
                  <li key={o.id}>
                    <Link href={`/opportunities/${o.id}`} className="flex items-center gap-3 py-3 hover:bg-panel">
                      <span className="grid size-9 shrink-0 place-items-center rounded bg-gold text-on-gold">
                        <KeyRound size={18} />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="flex items-center gap-1.5 text-xs text-ink/60">
                          지원 퀘스트 {qp.done}/{qp.total} <DDay opp={o} now={now} />
                        </span>
                        <span className="block truncate font-bold">{o.title}</span>
                        <span className="exp mt-1 block !h-2">
                          <span className="block h-full bg-ok" style={{ width: `${(qp.done / qp.total) * 100}%` }} />
                        </span>
                      </span>
                      <ChevronRight size={18} className="text-ink/40" />
                    </Link>
                  </li>
                );
              })}
              {!next && quests.length === 0 && (
                <li className="py-3 text-sm text-ink/60">
                  {tree.length > 0 && tree.every((node) => node.state !== "none")
                    ? "트리의 모든 노드를 완료했어요."
                    : "지금 추천할 노드가 없어요."}
                </li>
              )}
            </ul>
            {quests.length === 0 && (
              <p className="mt-2 text-sm text-ink/60">기회 카드에서 &lsquo;지원 퀘스트 시작&rsquo;을 누르면 준비 목록이 여기에 생겨요.</p>
            )}
          </section>
          {/* 오늘 할 일 아래 빈 자리에 챗봇. 넓은 화면(2xl)에서는 오른쪽 기둥의 비서가 대신한다 */}
          <div className="2xl:hidden"><AssistantHero /></div>
        </div>

        <section>
          <div className="flex items-baseline justify-between border-b-2 border-edge pb-2">
            <h2 className="text-lg font-bold">마감이 가까운 기회</h2>
            <Link href="/opportunities" className="text-sm font-semibold underline">
              전체 보기
            </Link>
          </div>
          <div className="mt-3 space-y-2">
            {urgent.map((r) => (
              <OppCard key={r.opp.id} r={r} now={now} isNew={s.newOpps.includes(r.opp.id)} />
            ))}
            {urgent.length === 0 && <p className="text-sm text-ink/60">지금 조건에 맞는 열린 기회가 없어요.</p>}
          </div>
          <AiNotice className="mt-2" />
        </section>
      </div>
    </div>
  );
}

export default function Home() {
  const s = useStore();
  const mounted = useMounted();
  return mounted && s.ready && s.profile ? <Today /> : <Landing />;
}
