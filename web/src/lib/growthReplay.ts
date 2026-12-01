// 성장 재생: 빈 트리에서 지금 트리까지 노드가 하나씩 켜지는 순서를 만든다.
// 노드를 언제 완료했는지는 저장하지 않으므로, 실제 완료 순서가 아니라 준비 단계 순서(안쪽 고리 → 바깥 고리)로 재생한다.
import { hayangStage, type HayangStage } from "./hayang";
import { ringOf } from "./treeRadial";

type ReplayNode = { skill: string; name: string; state: string; depth: number };

export type ReplayEvent =
  | { type: "intro"; ms: number }
  | { type: "ring"; stage: number; ms: number }
  | { type: "node"; skill: string; name: string; ms: number }
  | { type: "spawn"; skill: string; name: string; done: boolean; ms: number } // 트리 생성: 노드가 자리에 돋아난다
  | { type: "evolve"; from: HayangStage; to: HayangStage; ms: number }
  | { type: "end"; ms: number };

/** 하나씩 또박또박 찍히다가 점점 빨라져 연달아 찍힌다(약 0.5초 → 0.055초) */
export const beat = (index: number) => Math.max(55, Math.round(520 * 0.74 ** index));

/** 트리 생성: 앞의 여섯 개는 큼직하게 하나씩 소개하고, 그 뒤는 빠르게 넘긴다 */
export const spawnBeat = (index: number) => index < 6 ? 760 : Math.max(45, Math.round(760 * 0.6 ** (index - 5)));
/** 이 길이 이상인 박자는 노드를 화면 가운데에 크게 띄운다 */
export const BIG_BEAT = 400;

const inOrder =<T extends ReplayNode>(nodes: readonly T[]) => nodes.map((n, index) => ({ n, index }))
  .sort((a, b) => ringOf(a.n.depth) - ringOf(b.n.depth) || a.n.depth - b.n.depth || a.index - b.index).map((x) => x.n);
const ringEvents = (tree: readonly ReplayNode[], ms: number): ReplayEvent[] =>
  [...new Set(tree.map((n) => ringOf(n.depth)))].sort((a, b) => a - b).map((stage) => ({ type: "ring", stage, ms }));

/** full이면 아직 안 한 노드까지 모두 켜는 '완성 미리보기'. certified는 내 집 마련 인증 여부(미리보기는 인증까지 마친 모습) */
export function replayScript(tree: readonly ReplayNode[], full = false, certified = full): ReplayEvent[] {
  const lit = inOrder(tree.filter((n) => full || n.state !== "none"));
  const events: ReplayEvent[] = [{ type: "intro", ms: 1100 }, ...ringEvents(tree, 380)];
  let stage: HayangStage = 1;
  lit.forEach((node, index) => {
    events.push({ type: "node", skill: node.skill, name: node.name, ms: beat(index) });
    const next = hayangStage(Math.round(((index + 1) / Math.max(tree.length, 1)) * 100), certified);
    if (next > stage) {
      events.push({ type: "evolve", from: stage, to: next, ms: 1500 });
      stage = next;
    }
  });
  events.push({ type: "end", ms: 0 });
  return events;
}

/** 트리 생성 연출: 처음 로그인하거나 목표 직무가 바뀌었을 때, 모든 노드가 자리에 돋아나고 마지막에 지금 단계의 하양이가 나온다 */
export function creationScript(tree: readonly ReplayNode[], stage: HayangStage = 1): ReplayEvent[] {
  const events: ReplayEvent[] = [{ type: "intro", ms: 900 }, ...ringEvents(tree, 220)];
  inOrder(tree).forEach((node, index) => {
    events.push({ type: "spawn", skill: node.skill, name: node.name, done: node.state !== "none", ms: spawnBeat(index) });
  });
  if (stage > 1) events.push({ type: "evolve", from: 1, to: stage, ms: 1300 });
  events.push({ type: "end", ms: 0 });
  return events;
}

/** index번째 이벤트까지 끝났을 때의 화면 상태 */
export function replayState(events: readonly ReplayEvent[], index: number) {
  const lit: string[] = [];
  const shown: string[] = [];
  const rings: number[] = [];
  let stage: HayangStage = 1;
  for (const event of events.slice(0, index + 1)) {
    if (event.type === "node") lit.push(event.skill);
    if (event.type === "spawn") {
      shown.push(event.skill);
      if (event.done) lit.push(event.skill);
    }
    if (event.type === "ring") rings.push(event.stage);
    if (event.type === "evolve") stage = event.to;
  }
  return { lit, shown, rings, stage, current: events[Math.min(index, events.length - 1)] };
}
