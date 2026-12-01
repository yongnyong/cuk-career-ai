// 다음 수 추천: 지금 찍을 수 있는 노드 가운데 셋을 고르고, 왜 지금인지 한 줄로 말한다.
// 고르는 일은 규칙이 한다(즉시, 실패 없음). 말로 풀어 주는 일은 비서(생성형 AI)가 이 결과를 받아서 한다.
import type { TreeNode } from "./engine";

export interface NextMove { skill: string; name: string; reason: string; score: number }

type Options = { lastDone?: string | null; recommended?: string | null; count?: number };

export function nextMoves(tree: readonly TreeNode[], { lastDone, recommended, count = 3 }: Options = {}): NextMove[] {
  const byId = new Map(tree.map((node) => [node.skill, node]));
  const last = lastDone ? byId.get(lastDone) : undefined;
  const open = tree.filter((node) => !node.groupChildren && node.state === "none" && !node.locked);
  const scored = open.map((node, index) => {
    const reasons: [number, string][] = [];
    if (last && node.prereq.includes(last.skill)) reasons.push([40, `방금 ‘${last.name}’을(를) 끝내서 열렸어요`]);
    const posted = new Set(node.opportunities.filter((o) => !o.isVirtual).map((o) => o.id)).size;
    if (posted) reasons.push([12 + 6 * Math.min(posted, 3), `지금 열린 공고 ${posted}건이 이 준비를 봐요`]);
    const asked = (basis: string) => new Set((node.evidence ?? []).filter((e) => e.basis === basis).map((e) => e.reference.id)).size;
    if (asked("required")) reasons.push([20, `공고 ${asked("required")}곳이 필수로 적었어요`]);
    else if (asked("preferred")) reasons.push([14, `공고 ${asked("preferred")}곳이 우대로 적었어요`]);
    const unlocks = tree.filter((other) => other.state === "none" && other.prereq.includes(node.skill));
    if (unlocks.length) reasons.push([8 + 5 * Math.min(unlocks.length, 3),
      unlocks.length === 1 ? `끝내면 ‘${unlocks[0].name}’이(가) 열려요` : `끝내면 ‘${unlocks[0].name}’ 등 ${unlocks.length}개가 열려요`]);
    if (last && node.kind === last.kind && node.skill !== last.skill) reasons.push([6, `방금 한 ${last.kind} 준비와 이어서 하기 좋아요`]);
    if (node.skill === recommended) reasons.push([10, "내 학년과 목표 직무 기준으로 가장 먼저 권해요"]);
    if (node.credentialPriority?.rank === 1) reasons.push([7, "이 직무에서 먼저 검토하는 자격이에요"]);
    if (node.required) reasons.push([5, "이 직무 트랙의 기본 준비예요"]);
    reasons.sort((a, b) => b[0] - a[0]);
    const score = reasons.reduce((sum, [points]) => sum + points, 0);
    return { node, index, score, reason: reasons[0]?.[1] ?? "지금 바로 시작할 수 있어요" };
  });
  scored.sort((a, b) => b.score - a.score || a.node.depth - b.node.depth || a.index - b.index);
  // 어학 시험은 서로 대신할 수 있는 선택지라 셋 안에 하나만 넣는다
  let language = false;
  const picked = scored.filter(({ node }) => node.kind !== "어학" || (!language && (language = true)));
  return picked.slice(0, count).map(({ node, score, reason }) => ({ skill: node.skill, name: node.name, reason, score }));
}

/** 완료 직후 비서에게 보내는 질문. 고른 셋을 그대로 넘겨 비서의 설명이 트리의 강조와 어긋나지 않게 한다 */
// 목표 기업은 질문에 넣지 않는다. 넣으면 비서가 '저장된 목표와 다르다'며 기억을 고칠지 되묻는다.
// 목표는 비서에게 한 번 말해 기억시키면(예: "목표를 삼성전자 입사로 정정해 줘") 이후 답에 반영된다.
export function coachQuestion(doneName: string, moves: readonly NextMove[]): string {
  if (!moves.length) return `방금 ‘${doneName}’ 노드를 완료했어. 이제 뭘 하면 좋을지 짧게 알려줘.`;
  const names = moves.map((move) => `‘${move.name}’`).join(", ");
  return `방금 ‘${doneName}’ 노드를 완료했어. 다음 후보는 ${names}인데, 내 상황에서 뭐부터 하면 좋을지 이유와 함께 세 문장 이내로 알려줘.`;
}
