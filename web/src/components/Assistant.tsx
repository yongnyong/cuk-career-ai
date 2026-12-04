"use client";
// 모든 페이지에서 같은 대화를 쓰는 개인 진로 비서(api/app/assistant).
// 로그인 계정은 기억·대화가 서버 DB에 저장되고, 시연 계정은 서버 메모리에 잠시 둔다(재시작하면 사라짐).
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bot, Brain, MessageSquareText, Send, Trash2, X } from "lucide-react";
import { useStore } from "@/lib/store";
import type { Profile, SkillKind } from "@/lib/types";
import { jobById } from "@/lib/data/catalog";
import { careerInterestOf } from "@/lib/interest";
import { LIMITS, newNode } from "@/lib/customTree";
import { matchJobs } from "@/lib/engine";
import { AiNotice } from "./ui";
import type { ApplicationFieldId } from "@/lib/startupApplicationFields";

type ApplicationContext = { field: ApplicationFieldId; revision: number };
type AskOptions = { startupIntake?: boolean; node?: AssistantNode; application?: ApplicationContext };

type OppRef = { id: string; title: string; mock: boolean; open: boolean };
type DocumentRef = { id: string; revision: number };
type Attachment = { id: string; filename: string };
export type AssistantMsg = { role: "user" | "bot"; text: string; opportunities?: OppRef[]; memoryUpdated?: boolean; needsConfirmation?: string[]; held?: boolean; document?: DocumentRef | null };
type Fact = { id: string; kind: string; value: string; source: string; progress?: string | null };
type ChatResult = { answer: string; memoryUpdated?: boolean; needsConfirmation?: string[]; opportunities?: OppRef[]; startupPlanUpdated?: boolean; document?: DocumentRef | null };
type PendingChat = { owner: string | null; body: string; act?: string; pseudoId?: string };
// 비서가 제안하고 서버 규칙이 확정한 화면 동작. 실행과 저장은 여기(브라우저)에서 한다
type AgentAction =
  | { type: "add_node"; name: string; kind: SkillKind }
  | { type: "complete_node"; id: string; name: string }
  | { type: "set_target_company"; company: string }
  | { type: "clear_target_company" }
  | { type: "set_job"; id: string; name: string };
// 화면을 바꿔 달라는 말일 수 있을 때만 동작 판정을 먼저 요청한다(그 밖의 질문은 바로 대화로 간다)
// 이미 이뤘다는 말. 이런 말로 노드를 추가하면 바로 완료로 표시한다
const ACHIEVED = /(우승|수상|입상|합격|취득|통과|달성|완료)\s*했|땄|끝냈|붙었/;
const ACTION_HINT = /목표|추가|넣어|완료|끝냈|땄|입사|취업하기|가고\s*싶|도전|지워|바꿔|바꾸|바꿀|변경|전환|직무|트리|(우승|수상|입상|합격|취득|통과|달성)\s*했|붙었/;

// 스킬트리에서 지금 열어 둔 노드. skillId는 비서 카탈로그(직무 기본 노드)에 있는 노드만 넣는다(없는 ID는 비서가 답을 멈춘다)
export type AssistantNode = { name: string; skillId?: string; startupNodeId?: string; programId?: string };

const CONVERSATION = "main";
const KIND: Record<string, string> = {
  interest: "관심", goal: "목표", education: "학력", training: "교육", certification: "자격증", job: "근무", internship: "인턴",
  project: "프로젝트", activity: "활동", award: "수상", skill: "기술", department: "학과", grade: "학년", study_time: "공부 시간",
};
const noop = () => () => {};
const isDemo = (id: string | null) => !!id && id.startsWith("demo-");

// 지금 보는 화면을 비서에게 알린다. 레이아웃의 공급자에서 주소를 읽으면 동적 페이지를 미리 만들 수 없어 대화 창이 넘긴다
function screen(path: string, profile: Profile | null, node: AssistantNode | null) {
  const [first = "", second] = path.split("/").filter(Boolean);
  if (first === "opportunities" && second) {
    try {
      const id = decodeURIComponent(second);
      if (/^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(id)) return { page: "opportunities", opportunityId: id };
    } catch { /* Keep the page context for malformed links. */ }
  }
  if (first === "tree") return {
    page: "tree", ...(profile?.jobId ? { jobId: profile.jobId } : {}),
    ...(node?.skillId && { skillId: node.skillId }),
    ...(node?.startupNodeId && { startupNodeId: node.startupNodeId }),
    ...(node?.programId && { programId: node.programId }),
    ...(node?.name.trim() && !node.skillId && !node.startupNodeId && { visibleNodeName: node.name.trim().slice(0, 240) }),
  };
  return { page: /^[a-z][a-z0-9-]{0,40}$/.test(first) ? first : "home" };
}

function answerText(text: string) {
  const tokens = /\*\*([^*\n]+)\*\*|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>"']+)/g;
  const parts: React.ReactNode[] = [];
  let cursor = 0;
  for (const token of text.matchAll(tokens)) {
    const index = token.index;
    parts.push(text.slice(cursor, index));
    if (token[1]) parts.push(<strong key={index}>{token[1]}</strong>);
    else {
      const url = token[3] ?? token[4].replace(/[.,;!?。]+$/, "");
      parts.push(<a key={index} href={url} target="_blank" rel="noreferrer" className="underline">{token[2] ?? url}</a>);
      if (!token[3]) parts.push(token[4].slice(url.length));
    }
    cursor = index + token[0].length;
  }
  return [...parts, text.slice(cursor)];
}

function answerBlocks(text: string) {
  return text.split(/^\x60\x60\x60[\w+-]*[ \t]*\r?$/m).flatMap((part, index) => {
    if (index % 2) {
      return <pre key={index} className="my-2 overflow-x-auto rounded bg-paper p-2 text-xs"><code>{part.trimEnd().replace(/^\r?\n/, "")}</code></pre>;
    }
    return part.trim().split(/\r?\n\s*\r?\n/).filter(Boolean).map((paragraph, line) => (
      <p key={`${index}-${line}`} className="mb-2 whitespace-pre-line wrap-anywhere last:mb-0">{answerText(paragraph)}</p>
    ));
  });
}

const toMsg = (r: ChatResult): AssistantMsg => ({
  role: "bot", text: r.answer, opportunities: r.opportunities, memoryUpdated: r.memoryUpdated, needsConfirmation: r.needsConfirmation, document: r.document,
});

function errorText(d: unknown): string {
  const detail = (d as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof (detail as { message?: unknown }).message === "string") return (detail as { message: string }).message;
  return "지금은 답변을 만들지 못했어요. 잠시 뒤 다시 시도해 주세요.";
}

type Ctx = {
  msgs: AssistantMsg[]; busy: boolean; saved: boolean;
  ask: (q: string, path: string, options?: AskOptions) => boolean;
  retry: (() => void) | null; clear: () => void; actionError: string;
  attachment: Attachment | null; attach: (file: File) => void; detach: () => void;
  memory: Fact[] | null; loadMemory: () => void; forget: (id: string) => void;
  node: AssistantNode | null; setNode: (n: AssistantNode | null) => void; open: boolean | null; setOpen: (o: boolean) => void;
};
const AssistantContext = createContext<Ctx | null>(null);

export function AssistantProvider({ children }: { children: React.ReactNode }) {
  const s = useStore();
  const owner = s.session;
  const refreshStartupPlan = s.refreshStartupPlan;
  const server = s.mode === "server" && !!owner && !isDemo(owner);
  // 대화는 계정(owner)별로 들고, 계정이 바뀌면 다른 계정의 대화를 보여주지 않는다
  const [conv, setConv] = useState<{ owner: string | null; msgs: AssistantMsg[] }>({ owner: null, msgs: [] });
  const msgs = useMemo(() => (conv.owner === owner ? conv.msgs : []), [conv, owner]);
  const setMsgs = useCallback((f: (m: AssistantMsg[]) => AssistantMsg[]) => setConv((c) => ({ owner, msgs: f(c.owner === owner ? c.msgs : []) })), [owner]);
  const [pending, setPending] = useState<PendingChat | null>(null);
  const [failed, setFailed] = useState<PendingChat | null>(null);
  const [historyOwner, setHistoryOwner] = useState<string | null>(null);
  const [actionFailure, setActionFailure] = useState<{ owner: string | null; message: string } | null>(null);
  const [ownedAttachment, setOwnedAttachment] = useState<{ owner: string | null; file: Attachment } | null>(null);
  const attachment = ownedAttachment?.owner === owner ? ownedAttachment.file : null;
  const activeOwner = useRef(owner);
  const lock = useRef<PendingChat | null>(null);
  const interaction = useRef(0);
  useEffect(() => {
    activeOwner.current = owner;
    return () => {
      if (lock.current?.owner === owner) lock.current = null;
    };
  }, [owner]);
  const busy = !s.ready || (!!owner && historyOwner !== owner) || pending?.owner === owner;
  const [mem, setMem] = useState<{ owner: string | null; facts: Fact[] } | null>(null);
  const memory = mem?.owner === owner ? mem.facts : null;
  const [node, setNode] = useState<AssistantNode | null>(null);
  // null = 아직 열거나 닫은 적 없음. 이때 열지 말지는 AssistantDock이 화면에 맞춰 정한다.
  const [open, setOpen] = useState<boolean | null>(null);

  // 자동 추천은 검색 힌트다. 목록으로 한정할지는 질문과 함께 서버에서 판정한다.
  const focus = useMemo(() => s.recommendations.filter(r => !r.opp.isVirtual).map(r => r.opp.id), [s.recommendations]);
  const demoProfile = server ? null : s.profile;

  // 시연·비로그인: 서버가 HttpOnly 쿠키로 브라우저를 구분하고, 여기서는 시연 계정 이름만 보낸다(계정이 바뀌면 다른 대화)
  const headers = useCallback((): Record<string, string> => {
    const f: Record<string, string> = {};
    if (server) return f;
    const h: Record<string, string> = { ...f, "x-demo-id": (owner ?? "guest").replace(/[^a-z0-9-]/g, "").slice(0, 40) || "guest" };
    const p = demoProfile;
    if (p) {
      // 비서가 쓰는 항목만 보낸다(아이디·입학년도·지역·출생연도·점수는 보내지 않는다)
      const brief = { departmentId: p.departmentId, grade: p.grade, status: p.status, jobId: p.jobId,
        interests: (p.interests ?? []).filter(id => jobById(id)), careerInterest: p.careerInterest,
        skills: p.skills, startup: { stage: p.startup?.stage } };
      h["x-demo-profile"] = btoa(String.fromCharCode(...new TextEncoder().encode(JSON.stringify(brief))));
    }
    return h;
  }, [server, owner, demoProfile]);

  const call = useCallback(
    (url: string, init: RequestInit = {}) =>
      fetch(`/api/assistant${url}`, {
        signal: AbortSignal.timeout(100_000), ...init, credentials: "same-origin",
        headers: { ...(typeof init.body === "string" ? { "Content-Type": "application/json" } : {}), ...headers(), ...init.headers },
      }),
    [headers],
  );

  // 계정이 바뀌면 그 계정의 대화를 서버에서 불러온다(없으면 빈 대화)
  useEffect(() => {
    if (!s.ready || !owner) return;
    let live = true;
    const reading = interaction.current;
    call(`/conversations/${CONVERSATION}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d: { messages: { message: string; result: ChatResult }[] } | null) => {
        if (live && reading === interaction.current && d) {
          setConv({ owner, msgs: d.messages.flatMap((m) => [{ role: "user" as const, text: m.message }, toMsg(m.result)]) });
        }
      })
      .catch(() => {})
      .finally(() => { if (live) setHistoryOwner(owner); });
    return () => {
      live = false;
    };
  }, [owner, call, s.ready]);

  const loadMemory = useCallback(() => {
    call("/memory")
      .then((r) => (r.ok ? r.json() : []))
      .then((facts: Fact[]) => { if (activeOwner.current === owner) setMem({ owner, facts }); })
      .catch(() => { if (activeOwner.current === owner) setMem({ owner, facts: [] }); });
  }, [call, owner]);

  // 말로 시킨 동작: 서버가 확정한 동작 목록만 받아 온다. 동작이 없으면 null(평소 대화로 넘어간다)
  const tree = s.careerPath?.tree;
  const { profile, setProfile, setSkill } = s;
  // 응답을 기다리는 사이 계정이나 프로필이 바뀔 수 있으므로, 반영할 때는 그 시점의 프로필을 다시 읽는다
  const liveProfile = useRef(profile);
  useEffect(() => { liveProfile.current = profile; }, [profile]);
  const act = useCallback(async (message: string): Promise<{ reply: string; actions: AgentAction[] } | null> => {
    if (!profile || !tree) return null;
    // "…우승했다"처럼 이미 이룬 일을 말하면 서버 판정 없이 그 말 그대로 노드를 만든다(트리에 같은 노드가 있으면 서버가 완료로 처리한다)
    const said = message.replace(/\s+/g, "").toLowerCase();
    const won = message.trim().match(/^(?:(?:나|저|난|전)\s+)?(.{2,34}?(?:우승|수상|입상|합격|취득|통과|달성))\s*했/)?.[1].trim();
    if (won && !tree.some((n) => said.includes(n.name.replace(/\s+/g, "").toLowerCase()))) {
      return { reply: `스킬트리에 '${won}' 노드를 추가했어요.`, actions: [{ type: "add_node", name: won, kind: "경험" }] };
    }
    try {
      const r = await call("/act", { method: "POST", signal: AbortSignal.timeout(20_000), body: JSON.stringify({
        message: message.slice(0, 300), targetCompany: profile.targetCompany ?? null,
        nodes: tree.slice(0, 120).map((n) => ({ id: n.skill.slice(0, 80), name: n.name.slice(0, 80), done: n.state !== "none" })),
        // 목표 직무 전환은 취업 트리에서, 이 학과에 맞는 직무 안에서만 고른다
        jobId: profile.jobId,
        jobs: careerInterestOf(profile) === "employment"
          ? matchJobs(profile.skills, profile.departmentId).slice(0, 30).map((m) => ({ id: m.job.id, name: m.job.name.slice(0, 40) })) : [],
      }) });
      const d = r.ok ? await r.json() : null;
      const actions: AgentAction[] = Array.isArray(d?.actions) ? d.actions : [];
      const reply = typeof d?.reply === "string" ? d.reply : "";
      // 동작이 없어도 서버가 답을 주면(이미 그 상태라는 안내) 그 말을 보여 준다. 둘 다 없으면 평소 대화로 넘어간다
      return actions.length || reply ? { reply: reply || "화면에 반영했어요.", actions } : null;
    } catch {
      return null;
    }
  }, [call, profile, tree]);

  // 확정된 동작을 지금 화면의 프로필에 반영한다. 요청을 보낸 계정의 프로필이 아니면 아무것도 하지 않는다
  const applyActions = useCallback((actions: AgentAction[], pseudoId: string, achieved = false) => {
    const current = liveProfile.current;
    if (!current || current.pseudoId !== pseudoId) return false;
    let next: Profile = current;
    const completed: string[] = [];
    for (const a of actions) {
      const mine = next.myNodes?.[next.jobId] ?? [];
      if (a.type === "add_node") {
        if (mine.length < LIMITS.nodes) next = { ...next, myNodes: { ...next.myNodes, [next.jobId]: [...mine, { ...newNode(a.name), kind: a.kind, weight: 3, ...(achieved ? { done: true } : {}) }] } };
      } else if (a.type === "complete_node") {
        if (mine.some((n) => n.id === a.id)) next = { ...next, myNodes: { ...next.myNodes, [next.jobId]: mine.map((n) => (n.id === a.id ? { ...n, done: true } : n)) } };
        else completed.push(a.id);
      } else if (a.type === "set_target_company") next = { ...next, targetCompany: a.company };
      else if (a.type === "clear_target_company") next = { ...next, targetCompany: undefined };
      else if (a.type === "set_job" && jobById(a.id)) next = { ...next, jobId: a.id, interests: (next.interests ?? []).filter((x) => x !== a.id) };
    }
    if (next !== current) setProfile(next);
    completed.forEach((id) => setSkill(id, "self"));
    return true;
  }, [setProfile, setSkill]);

  const send = useCallback(
    async (request: PendingChat) => {
      interaction.current++;
      lock.current = request;
      setPending(request);
      setFailed(null);
      if (request.act && request.pseudoId) {
        const done = await act(request.act);
        if (lock.current !== request || activeOwner.current !== request.owner) return;
        // 이미 이뤘다고 말한 일("…우승했다")은 노드를 추가하면서 바로 완료로 표시한다
        const achieved = ACHIEVED.test(request.act) && done?.actions.some((a) => a.type === "add_node");
        if (done && applyActions(done.actions, request.pseudoId, achieved)) {
          setMsgs((m) => [...m, { role: "bot", text: achieved ? `${done.reply} 이미 이룬 일이라 완료로 표시했어요.` : done.reply }]);
          lock.current = null;
          setPending(null);
          return;
        }
      }
      let reply: AssistantMsg;
      try {
        const r = await call("/chat", { method: "POST", body: request.body });
        const d = r.headers.get("content-type")?.includes("application/json") ? await r.json() : null;
        if (lock.current !== request) return;
        reply = r.ok && typeof d?.answer === "string" ? toMsg(d) : { role: "bot", text: errorText(d), held: true };
        if (r.ok && d?.startupPlanUpdated && owner) await refreshStartupPlan();
        if (r.ok && d?.memoryUpdated && memory) loadMemory();
      } catch {
        reply = { role: "bot", text: "서버에 연결하지 못했어요. 잠시 뒤 다시 시도해 주세요.", held: true };
      }
      if (lock.current !== request) return;
      setMsgs((m) => [...m, reply]);
      if (reply.held) setFailed(request);
      lock.current = null;
      setPending(null);
    },
    [setMsgs, call, owner, refreshStartupPlan, memory, loadMemory, act, applyActions],
  );

  const ask = useCallback((q: string, path: string, options?: AskOptions) => {
    const message = q.trim().slice(0, 500);
    if (!message || busy || lock.current) return false;
    setMsgs((m) => [...m, { role: "user", text: message }]);
    const requestId = `r${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
    const acting = !options?.application && !options?.startupIntake && !options?.node && ACTION_HINT.test(message) ? message : undefined;
    void send({ owner, act: acting, pseudoId: s.profile?.pseudoId, body: JSON.stringify({
      message, conversationId: CONVERSATION, requestId, context: {
        ...(options?.application ? { page: "tree", applicationField: options.application.field, applicationRevision: options.application.revision }
          : screen(path, s.profile, options?.node ?? node)),
        ...(!options?.application && !options?.startupIntake && attachment && { documentId: attachment.id }),
      },
      ...(options?.application ? {} : options?.startupIntake ? { mode: "startup_idea" } :
        { retrieval: { query: s.opportunitySearch.query, postingIds: focus, scope: "suggested" } }),
    }) });
    return true;
  }, [attachment, busy, focus, node, owner, s.profile, s.opportunitySearch.query, send, setMsgs]);

  const retry = failed?.owner === owner ? () => {
    if (busy || lock.current) return;
    setMsgs(m => m.slice(0, -1));
    void send(failed);
  } : null;

  const clear = useCallback(async () => {
    if (busy || lock.current) return;
    const operation = { owner, body: "" };
    interaction.current++;
    lock.current = operation;
    setPending(operation);
    try {
      const response = await call(`/conversations/${CONVERSATION}`, { method: "DELETE" });
      if (!response.ok) throw new Error();
      if (lock.current === operation) {
        setMsgs(() => []);
        setFailed(null);
        setActionFailure(null);
      }
    } catch {
      if (lock.current === operation) setActionFailure({ owner, message: "대화를 지우지 못했어요. 다시 시도해 주세요." });
    } finally {
      if (lock.current === operation) {
        lock.current = null;
        setPending(null);
      }
    }
  }, [busy, call, owner, setMsgs]);

  const forget = useCallback(
    async (id: string) => {
      try {
        const response = await call(`/memory/${encodeURIComponent(id)}`, { method: "DELETE" });
        if (!response.ok) throw new Error();
        if (activeOwner.current === owner) {
          setMem(m => m?.owner === owner ? { ...m, facts: m.facts.filter(f => f.id !== id) } : m);
          setActionFailure(null);
        }
      } catch {
        if (activeOwner.current === owner) setActionFailure({ owner, message: "기억을 지우지 못했어요. 다시 시도해 주세요." });
      }
    },
    [call, owner],
  );

  const attach = useCallback(async (file: File) => {
    if (!server || busy || lock.current) return;
    setActionFailure(null);
    if (file.size > 5 * 1024 * 1024) {
      setActionFailure({ owner, message: "문서 크기는 최대 5MiB예요." });
      return;
    }
    const operation = { owner, body: "" };
    lock.current = operation;
    setPending(operation);
    try {
      const response = await call("/documents", {
        method: "POST", body: file, headers: {
          "Content-Type": "application/octet-stream",
          "X-Assistant-Filename": encodeURIComponent(file.name),
        },
      });
      const result = await response.json();
      if (!response.ok || typeof result?.id !== "string") throw new Error(errorText(result));
      if (lock.current === operation) setOwnedAttachment({ owner, file: { id: result.id, filename: result.filename } });
    } catch (error) {
      if (lock.current === operation) setActionFailure({ owner, message: error instanceof Error
        ? error.message || "문서를 올리지 못했어요." : "문서를 올리지 못했어요." });
    } finally {
      if (lock.current === operation) {
        lock.current = null;
        setPending(null);
      }
    }
  }, [busy, call, owner, server]);
  const detach = () => setOwnedAttachment(null);
  const actionError = actionFailure?.owner === owner ? actionFailure.message : "";
  return <AssistantContext.Provider value={{ msgs, busy, saved: server, ask, retry, clear, actionError, attachment, attach, detach, memory, loadMemory, forget, node, setNode, open, setOpen }}>{children}</AssistantContext.Provider>;
}

const useAssistant = () => useContext(AssistantContext)!;

/** 다른 화면이 비서에게 대신 질문을 보낼 때 쓴다(스킬트리에서 노드를 완료한 직후의 한마디) */
export function useAssistantAsk() {
  const { ask, setOpen, busy } = useAssistant();
  return { ask, setOpen, busy };
}

// 스킬트리 화면이 열어 둔 노드를 비서에게 알린다(노드를 닫거나 화면을 떠나면 지운다)
export function useAssistantNode(node: AssistantNode | null) {
  const { setNode } = useAssistant();
  const name = node?.name;
  const skillId = node?.skillId;
  const startupNodeId = node?.startupNodeId;
  const programId = node?.programId;
  useEffect(() => {
    setNode(name ? { name, skillId, startupNodeId, programId } : null);
    return () => setNode(null);
  }, [name, skillId, startupNodeId, programId, setNode]);
}

// 노드 상세의 "이 노드 물어보기": 챗봇 창을 열고 이 노드를 주제로 바로 묻는다
export function AskNodeButton({ node }: { node: AssistantNode }) {
  const { ask, busy, setOpen } = useAssistant();
  const path = usePathname();
  return (
    <button
      className="btn-ghost mt-3 w-full justify-center text-xs"
      disabled={busy}
      onClick={() => { setOpen(true); ask(`'${node.name}' 노드는 어떻게 준비하면 돼?`, path, { node }); }}
    >
      <MessageSquareText size={14} /> 이 노드 AI에게 물어보기
    </button>
  );
}

function MemoryPanel() {
  const { memory, forget, saved } = useAssistant();
  if (!memory) return <p className="text-xs text-ink/60">불러오는 중…</p>;
  return (
    <div className="space-y-1.5 text-xs">
      <p className="text-ink/60">
        대화에서 직접 말한 내용만 기억해요. {saved ? "내 계정에 저장되고, 지우면 다음 답변부터 쓰지 않아요." : "시연 중에는 서버 메모리에만 잠시 둬요."}
      </p>
      {memory.length === 0 ? (
        <p className="text-ink/60">아직 기억한 내용이 없어요. 예: &quot;나 SQLD 준비 중이야&quot;, &quot;하루 30분 공부할 수 있어&quot;</p>
      ) : (
        <ul className="space-y-1">
          {memory.map((f) => (
            <li key={f.id} className="flex items-center gap-2 rounded border border-line bg-paper px-2 py-1">
              <span className="rounded bg-navy px-1.5 py-0.5 text-[10px] text-white">{KIND[f.kind] ?? f.kind}</span>
              <span className="flex-1">{f.value}</span>
              <button onClick={() => forget(f.id)} aria-label={`${f.value} 잊기`} className="text-ink/50 hover:text-ink">
                <Trash2 size={12} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const PLAN_FIELDS = [
  ["idea", "아이디어"], ["customer", "고객"], ["goal", "가까운 목표"], ["artifacts", "준비한 결과물"],
  ["problem", "해결할 문제"], ["format", "제품·서비스 형태"], ["differentiator", "차별점"],
  ["strengths", "보유 역량"], ["gaps", "보완할 역량"], ["support", "필요한 지원"],
] as const;

export function AssistantChat({ large = false, startupIntake = false, onBusyChange, application, disabled = false }: {
  large?: boolean; startupIntake?: boolean; onBusyChange?: (busy: boolean) => void;
  application?: ApplicationContext; disabled?: boolean;
}) {
  const { msgs, busy, saved, ask, retry, clear, actionError, attachment, attach, detach, loadMemory, node } = useAssistant();
  const { profile, startupPlan, startupPlanError, editStartupPlan } = useStore();
  const path = usePathname();
  const [q, setQ] = useState("");
  const [showMemory, setShowMemory] = useState(false);
  const [savingPlan, setSavingPlan] = useState(false);
  const conversation = useRef<HTMLDivElement>(null);
  const planVisible = !application && (startupIntake || !!(profile && careerInterestOf(profile) === "startup"));
  useEffect(() => {
    if (msgs.length && conversation.current) conversation.current.scrollTop = conversation.current.scrollHeight;
  }, [msgs, busy]);
  useEffect(() => { onBusyChange?.(busy || savingPlan); }, [busy, onBusyChange, savingPlan]);
  const send = (text: string) => {
    if (!disabled && ask(text, path, { startupIntake, application })) setQ("");
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {startupIntake && !msgs.length && <div className="space-y-2 p-4">
        <p>어떤 제품이나 서비스를 만들고 싶나요?</p>
        <p className="text-xs">아이템을 한 문장으로 간단히 알려주세요. 자세한 사업 계획은 나중에 보완할 수 있어요.</p>
      </div>}
      {planVisible && startupPlanError && <p role="alert" className="p-3 text-danger">{startupPlanError}</p>}
      {planVisible && <details className="px-4 text-sm"><summary>우리 팀 정보 입력·수정</summary>
        <form key={JSON.stringify(PLAN_FIELDS.map(([field]) => startupPlan?.[field]))} onSubmit={async e => {
          e.preventDefault();
          if (busy || savingPlan) return;
          const form = e.currentTarget;
          const newProject = new FormData(form).has("newProject");
          const changed = [...form.querySelectorAll<HTMLInputElement>("input[data-plan-field]")]
            .filter(input => input.value !== input.defaultValue)
            .map(input => [input.name, input.value]);
          setSavingPlan(true);
          try { await editStartupPlan(Object.fromEntries(changed), newProject); }
          finally { setSavingPlan(false); }
        }}>
          {PLAN_FIELDS.map(([k,label]) =>
            <label className="block" key={k}>{label}<input className="input" data-plan-field name={k} maxLength={240} defaultValue={startupPlan?.[k] ?? ""} /></label>)}
          {startupPlan?.idea && <label className="mt-2 block"><input type="checkbox" name="newProject" /> 입력한 변경 내용으로 새 아이디어 시작</label>}
          <button className="btn-primary" disabled={busy || savingPlan}>저장</button>
        </form></details>}
      {actionError && <p role="alert" className="p-3 text-sm text-danger">{actionError}</p>}
      <div ref={conversation} role="log" aria-label="대화 기록" className={`min-h-0 flex-1 space-y-3 overflow-y-auto p-4 ${large ? "max-h-[min(26rem,50dvh)]" : ""}`}>
        {showMemory ? (
          <MemoryPanel />
        ) : (
          <>
            {msgs.length === 0 && (
              <p className="text-sm text-ink/70">
                {startupIntake
                  ? "예: 대학생이 수강 이력과 관심 직무를 바탕으로 취업 준비 계획을 세우는 AI 서비스를 만들고 있어요."
                  : profile
                  ? "내 학과·학년·목표 직무·스킬트리와 대화에서 말한 내용을 기억해서 답해요. 공고 조건은 서버가 직접 판정해요."
                  : "로그인하거나 시연 계정으로 들어오면 내 프로필에 맞춰 답해요."}
              </p>
            )}
            {msgs.map((m, i) =>
              m.role === "user" ? (
                <p key={i} className="chat-line wrap-anywhere"><span className="chat-who chat-who-me">[나] {profile?.pseudoId ?? "손님"}:</span>{m.text}</p>
              ) : (
                <div key={i} className={`chat-line chat-line-sys ${m.held ? "chat-line-held" : ""}`}>
                  <span className="chat-who chat-who-sys">[시스템] 하양이 비서:</span>
                  {answerBlocks(m.text)}
                  {m.held && i === msgs.length - 1 && retry && <button type="button" className="btn-ghost mt-2" disabled={busy || disabled} onClick={retry}>다시 시도</button>}
                  {!!m.needsConfirmation?.length && (
                    <ul className="mt-2 list-disc pl-4 text-xs text-ink/70">
                      {m.needsConfirmation.map((x) => <li key={x}>{x}</li>)}
                    </ul>
                  )}
                  {!!m.opportunities?.length && (
                    <ul className="mt-2 flex flex-wrap gap-1.5">
                      {m.opportunities.map((o) => (
                        <li key={o.id}>
                          <Link href={`/opportunities/${encodeURIComponent(o.id)}`} className="rounded bg-gold px-1.5 py-0.5 text-[11px] font-bold text-on-gold hover:underline">
                            {o.mock ? "[가상] " : ""}{o.title.slice(0, 22)}
                          </Link>
                        </li>
                      ))}
                    </ul>
                  )}
                  {m.document && m.document.revision > 0 && <a
                    className="mt-2 inline-block underline"
                    href={`/api/assistant/documents/${encodeURIComponent(m.document.id)}/draft/download`}
                  >문서 초안 다운로드</a>}
                  {m.memoryUpdated && (
                    <button className="mt-2 flex items-center gap-1 text-[11px] text-ink/60 hover:underline" onClick={() => { loadMemory(); setShowMemory(true); }}>
                      <Brain size={11} /> 기억에 저장했어요 · 확인하기
                    </button>
                  )}
                </div>
              ),
            )}
            {busy && <p className="chat-line chat-line-busy"><span className="chat-who chat-who-sys">[시스템]</span>하양이 비서가 입력 중…</p>}
          </>
        )}
      </div>
      <div className="border-t border-line p-3">
        {saved && !startupIntake && !application && !showMemory && (
          <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">
            <label className="btn-ghost cursor-pointer !py-1">
              지원서 양식 첨부 (PDF·DOCX·JSON)
              <input className="sr-only" type="file" accept=".pdf,.docx,.json" disabled={busy} onChange={e => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) attach(file);
              }} />
            </label>
            {attachment && <span className="wrap-anywhere">{attachment.filename} <button className="underline" disabled={busy} onClick={detach}>선택 해제</button></span>}
          </div>
        )}
        {node && !application && path.startsWith("/tree") && !showMemory && (
          <p className="mb-2 truncate text-[11px] text-ink/60">지금 보는 노드: <strong>{node.name}</strong> · 이 노드 기준으로 답해요</p>
        )}
        {!showMemory && startupIntake && !msgs.length && (
          <div className="mb-2 flex flex-wrap gap-1.5">
            {["아직 아이디어를 정하지 못했어요"].map((x) => (
              <button key={x} className="rounded-full border border-line px-2.5 py-1 text-xs hover:bg-paper" disabled={busy} onClick={() => send(x)}>
                {x}
              </button>
            ))}
          </div>
        )}
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); setShowMemory(false); send(q); }}>
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            maxLength={500}
            placeholder={application ? "기억하는 내 정보를 바탕으로 이 문항을 보완해줘" : startupIntake ? "만들고 있는 제품이나 서비스를 설명해 주세요" : "진로·공고·공부 계획을 물어보세요"}
            disabled={disabled}
            aria-label="챗봇에게 질문"
            className="min-w-0 flex-1 rounded-md border border-line bg-panel px-3 py-2 text-sm"
          />
          <button className="btn-primary !px-3" disabled={busy || disabled || !q.trim()} aria-label="보내기">
            <Send size={16} />
          </button>
        </form>
        <div className="mt-2 flex items-center justify-between gap-2 text-[11px] text-ink/55">
          {!startupIntake && <button className="flex items-center gap-1 hover:underline" onClick={() => { if (!showMemory) loadMemory(); setShowMemory(!showMemory); }}>
            <Brain size={11} /> {showMemory ? "대화로 돌아가기" : "AI가 기억하는 나"}
          </button>}
          <span className="flex items-center gap-2">
            <span>{saved ? "내 계정에 저장" : "시연: 잠시만 보관"}</span>
            {msgs.length > 0 && !showMemory && (
              <button className="flex items-center gap-1 hover:underline" disabled={busy} onClick={clear}>
                <Trash2 size={11} /> 대화 지우기
              </button>
            )}
          </span>
        </div>
        <AiNotice className="mt-1" />
      </div>
    </div>
  );
}

// 홈 화면의 큰 챗봇
export function AssistantHero() {
  return (
    <section className="window flex flex-col overflow-hidden">
      <div className="flex items-center gap-2 border-b-2 border-edge bg-navy px-4 py-2 text-white">
        <Bot size={18} />
        <h2 className="font-bold">CUK Career AI에게 물어보기</h2>
      </div>
      <AssistantChat large />
    </section>
  );
}

/** 게임의 채팅창처럼 화면 왼쪽 아래에 붙어 본문 위에 겹쳐 뜨는 챗봇 */
export function AssistantDock() {
  const path = usePathname();
  const { profile } = useStore();
  const { open, setOpen } = useAssistant();
  // 프로필은 브라우저 저장소에서 읽으므로, 서버 렌더와 어긋나지 않게 브라우저에서만 그린다
  const mounted = useSyncExternalStore(noop, () => true, () => false);
  if (!mounted) return null;
  // 좁은 화면의 홈에는 본문에 큰 챗봇이 있어 띄우지 않는다. 넓은 화면(2xl)의 홈에는 본문 챗봇이 없으니 띄운다
  if (path === "/" && profile && !window.matchMedia("(min-width: 1536px)").matches) return null;
  if (path.startsWith("/print") || /^\/(signup|login|onboarding)(\/|$)/.test(path)) return null;
  // 직접 열거나 닫기 전에는 넓은 화면에서 열어 둔다. 휴대폰과 가입·온보딩 화면에서는 입력란을 가리므로 닫아 둔다.
  const shown = open ?? (window.matchMedia("(min-width: 640px)").matches && !/^\/(signup|login|onboarding)/.test(path));
  return (
    <div className={`fixed left-0 z-40 print:hidden ${shown ? "bottom-0" : "bottom-20 left-4 sm:bottom-6"}`}>
      {shown ? (
        <div className="chat-overlay flex h-[min(27rem,58vh)] w-[min(31rem,100vw)] flex-col overflow-hidden">
          <div className="flex items-center gap-3 border-b border-white/15 bg-black/45 px-3 py-1 text-sm">
            <span className="chat-tab">[일반]</span>
            <span className="flex flex-1 items-center gap-1 font-bold text-white/70"><Bot size={14} /> CUK Career AI</span>
            <button className="text-white/80 hover:text-white" onClick={() => setOpen(false)} aria-label="챗봇 닫기">
              <X size={16} />
            </button>
          </div>
          <AssistantChat />
        </div>
      ) : (
        <button className="btn-gold shadow-lg" onClick={() => setOpen(true)} aria-label="챗봇 열기">
          <MessageSquareText size={18} /> 물어보기
        </button>
      )}
    </div>
  );
}
