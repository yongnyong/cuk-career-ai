"use client";
import { useMemo, useState } from "react";
import type { TreeNode } from "@/lib/engine";
import { layoutRadial, nodeWeights, RADIAL_RX, RADIAL_RY } from "@/lib/treeRadial";
import { spacePreview } from "@/lib/landingTreeLayout";

// Node and browser trig implementations may differ at the last decimal place.
const coordinate = (value: number) => Number(value.toFixed(3));

export function LandingTree({ tree, goal, owner = "민지", ranks }: { tree: TreeNode[]; goal: string; owner?: string; ranks?: Map<string, number> }) {
  const [selected, setSelected] = useState<string | null>(null);
  const graph = useMemo(() => {
    const layout = layoutRadial(tree);
    const weights = nodeWeights(tree);
    const scale = Math.min(255 / (layout.outer * RADIAL_RX), 220 / (layout.outer * RADIAL_RY));
    const preview = spacePreview(tree.map(node => {
      const p = layout.positions.get(node.skill)!;
      return { id: node.skill, name: node.name, x: 320 + p.x * scale, y: 280 + p.y * scale,
        tier: weights.get(node.skill)?.tier ?? 2 };
    }));
    const byId = new Map(tree.map(node => [node.skill, node]));
    const points = new Map(preview.points.map(p => [p.id, { ...p,
      x: coordinate(p.x), y: coordinate(p.y), node: byId.get(p.id)! }]));
    const edges = tree.flatMap(node => {
      const parents = [...new Set([...node.prereq, ...(node.sequence ?? []),
        ...(node.groupParent ? [node.groupParent] : []), ...(node.portfolioSources ?? [])])].filter(id => points.has(id));
      return (parents.length ? parents : [null]).map(source => ({
        id: `${source ?? 'goal'}-${node.skill}`, source: source ? points.get(source)! : { x: 320, y: 280 },
        target: points.get(node.skill)!, root: source === null,
      }));
    });
    return { layout, scale, points, edges };
  }, [tree]);
  const chosen = tree.find(node => node.skill === selected);
  return <div className="bg-paper">
    <div className="flex items-center justify-between border-b border-line px-4 py-2 text-xs text-ink/60">
      <span>{owner}의 전체 트리</span><span>{tree.length}개 노드</span>
    </div>
    <svg viewBox="0 10 640 540" className="block w-full" aria-label={`${owner}의 ${goal} 전체 방사형 스킬트리`}>
      {graph.layout.sectors.map(sector => {
        const angle = (sector.start + sector.end) / 2;
        return <text key={sector.kind}
          x={coordinate(320 + Math.cos(angle) * 265)} y={coordinate(280 + Math.sin(angle) * 240)}
          textAnchor={Math.cos(angle) > .4 ? "end" : Math.cos(angle) < -.4 ? "start" : "middle"}
          dominantBaseline="middle" className="fill-ink/40" fontSize="12" fontWeight="400">
          {sector.kind}
        </text>;
      })}
      {graph.layout.rings.map(ring => <ellipse key={ring.stage} cx="320" cy="280"
        rx={coordinate(ring.r * RADIAL_RX * graph.scale)} ry={coordinate(ring.r * RADIAL_RY * graph.scale)}
        fill="none" stroke="currentColor" className="text-ink/10" strokeDasharray="2 6" />)}
      {graph.edges.map(edge => <line key={edge.id} x1={edge.source.x} y1={edge.source.y}
        x2={edge.target.x} y2={edge.target.y} stroke={edge.root ? "#46a6ff" : "#7c6cff"}
        strokeWidth={1.2} opacity={selected ? (edge.target.node.skill === selected || edge.id.startsWith(`${selected}-`) ? .9 : .13) : .35}
        strokeDasharray={edge.root ? "3 5" : undefined} />)}
      <circle cx="320" cy="280" r="48" className="fill-panel stroke-accent" strokeWidth="1.5" />
      <text x="320" y="270" textAnchor="middle" className="fill-ink/60" fontSize="11">목표 직무</text>
      <text x="320" y="291" textAnchor="middle" className="fill-ink" fontSize="14" fontWeight="700">{goal}</text>
      {[...graph.points.values()].map(p => <g key={p.node.skill} role="button" tabIndex={0}
        aria-label={`${p.node.name}, ${p.node.state === "none" ? "준비 전" : "완료"}`}
        className="cursor-pointer outline-none" onMouseEnter={() => setSelected(p.node.skill)}
        onFocus={() => setSelected(p.node.skill)} onClick={() => setSelected(p.node.skill)}
        onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setSelected(p.node.skill); } }}>
        <title>{p.node.name}</title>
        <circle cx={p.x} cy={p.y} r="14" fill="transparent" />
        {ranks?.has(p.node.skill) && <circle className="recommend-halo" cx={p.x} cy={p.y} r={p.tier * 2 + 9} fill="#f5c451" />}
        <circle cx={p.x} cy={p.y} r={p.tier * 2 + 3}
          fill={p.node.state !== "none" ? '#2fd39a' : '#171a35'}
          stroke={selected === p.node.skill || ranks?.has(p.node.skill) ? '#f5c451' : p.node.state !== "none" ? '#2fd39a' : '#8d80ff'} strokeWidth={selected === p.node.skill ? 3 : ranks?.has(p.node.skill) ? 2.5 : 1.5} />
        {ranks?.has(p.node.skill) && <text x={p.x} y={p.y - p.tier * 2 - 9} textAnchor="middle" fill="#f5c451" fontSize="12" fontWeight="700">추천 {ranks.get(p.node.skill)}</text>}
      </g>)}
    </svg>
    <div className="min-h-16 border-t border-line px-4 py-3 text-sm" aria-live="polite">
      {chosen ? <><strong>{chosen.name}</strong><span className="ml-2 text-xs text-ink/60">{chosen.state === 'none' ? '준비 전' : '완료'}</span>{ranks?.has(chosen.skill) && <span className="ml-2 text-xs font-bold text-gold">추천 {ranks.get(chosen.skill)}순위</span>}</>
        : <span className="text-xs text-ink/60">노드를 가리키거나 누르면 이름을 확인할 수 있어요.</span>}
    </div>
  </div>;
}
