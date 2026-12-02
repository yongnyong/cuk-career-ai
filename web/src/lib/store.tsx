"use client";
// 클라이언트 상태.
// - 서버 모드: 계정·세션은 API 서버가 관리하고(HttpOnly 쿠키), 내 데이터는 서버에 저장한다.
// - 로컬 모드: API 서버에 닿지 않을 때의 대체 동작. 계정이 이 브라우저 안에서만 유효하다(비밀번호는 salt+PBKDF2 해시).
// 수집 공고는 서버에서 다시 읽고, 개인 상태·수동 공고·가상 시계는 브라우저에도 저장한다.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { SEED_OPPORTUNITIES } from "./data/opportunities";
import { applyOverrides, jobById, registerStartupSkills, type CatalogOverrides } from "./data/catalog";
import startupData from "./data/startupCatalog.json";
import { restoreDemoProfile } from "./data/personas";
import startupDemo from "./data/startupDemo.json";
import { startupSkills } from "./startup";
import { careerInterestOf } from "./interest";
import { opportunityQuery, retrievedRecommendations } from "./opportunitySearch";
import type { Recommendation } from "./engine";
import type { OpportunityExplanation, OpportunitySearchResult } from "./types";
import { buildCareerPath, evaluate, latest, syncNotices, fmt } from "./engine";
import { withMyNodes } from "./customTree";
import type { CareerInterest, Notice, Opportunity, Profile, SkillState, StartupCatalog, StartupPlan, TreeSignal } from "./types";

const STARTUP_CATALOG = startupData as StartupCatalog;
registerStartupSkills(startupSkills(STARTUP_CATALOG));

export const DEMO_START = "2026-11-22T09:00:00+09:00";
const KEY = "cuk-career-ai:v2";

function recordSkill(profile: Profile, skill: string, value: SkillState, inTree: boolean): Profile {
  const updated = { ...profile, skills: { ...profile.skills, [skill]: value } };
  const saved = profile.completedPreparation?.[profile.jobId] ?? [];
  if (value !== "none" && inTree && !saved.includes(skill) && !jobById(profile.jobId)?.nodes.some((node) => node.skill === skill)) {
    updated.completedPreparation = { ...profile.completedPreparation, [profile.jobId]: [...saved, skill] };
  } else if (value === "none" && profile.completedPreparation) {
    updated.completedPreparation = Object.fromEntries(Object.entries(profile.completedPreparation)
      .map(([jobId, ids]) => [jobId, ids.filter((id) => id !== skill)]));
  }
  return updated;
}

interface UserData {
  careerInterest?: CareerInterest;
  profile: Profile | null;
  followed: string[];
  quests: Record<string, Record<string, boolean>>;
  notices: Notice[];
  newOpps: string[];
}
interface Account {
  salt: string;
  hash: string; // 시연용 계정은 빈 문자열(비밀번호 없음)
  data: UserData;
}
const isCollected = (o: Opportunity) => /^(cuk|kst|w24|man|hist|startup)-/.test(o.id); // 서버 수집 공고
// 실제 공고가 있으면 실제 계정에는 가상 공고를 보여주지 않는다(시연용 계정은 둘 다 본다)
const visibleOpps = (s: { opportunities: Opportunity[]; session: string | null }, isAdmin: boolean) =>
  !isAdmin && !isDemo(s.session) && s.opportunities.some(isCollected) ? s.opportunities.filter((o) => !o.isVirtual) : s.opportunities;
const isDemo = (id: string | null) => !!id && id.startsWith("demo-"); // 시연용 계정은 서버에 저장하지 않는다

// API 호출. 서버에 닿지 않거나 JSON이 아니면 null(= 서버 없음)
async function call(path: string, method = "GET", body?: unknown, demoOwner?: string | null) {
  try {
    const r = await fetch("/api" + path, {
      method,
      headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...(demoOwner?.startsWith("demo-") ? { "x-demo-id": demoOwner } : {}) },
      body: body ? JSON.stringify(body) : undefined,
      credentials: "same-origin",
    });
    if (!r.headers.get("content-type")?.includes("application/json")) return null;
    return { ok: r.ok, status: r.status, data: await r.json() };
  } catch {
    return null;
  }
}
const errorOf = (data: { detail?: unknown }) => (typeof data.detail === "string" ? data.detail : "요청을 처리하지 못했어요.");
// 서버가 준 내 데이터에서 아는 필드만 꺼낸다
const fromServer = (st: Partial<UserData> | null): UserData => ({ ...emptyUser(), ...(st ? pickKeys(st) : {}) });
const pickKeys = (st: Partial<UserData>): Partial<UserData> => ({
  ...(st.careerInterest && { careerInterest: st.careerInterest }),
  ...(st.profile !== undefined && { profile: st.profile }),
  ...(Array.isArray(st.followed) && { followed: st.followed }),
  ...(st.quests && { quests: st.quests }),
  ...(Array.isArray(st.notices) && { notices: st.notices }),
  ...(Array.isArray(st.newOpps) && { newOpps: st.newOpps }),
});

const emptyUser = (): UserData => ({ profile: null, careerInterest: undefined, followed: [], quests: {}, notices: [], newOpps: [] });
const pickUser = (s: State): UserData => ({
  careerInterest: s.profile ? careerInterestOf(s.profile) : s.careerInterest,
  profile: s.profile,
  followed: s.followed,
  quests: s.quests,
  notices: s.notices,
  newOpps: s.newOpps,
});

async function hashPassword(salt: string, pw: string) {
  // 느린 KDF(PBKDF2)로 무차별 대입을 어렵게 한다. 서버 연결 시에는 서버에서 argon2로 처리한다.
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(pw), "PBKDF2", false, ["deriveBits"]);
  const buf = await crypto.subtle.deriveBits({ name: "PBKDF2", salt: enc.encode(salt), iterations: 600_000, hash: "SHA-256" }, key, 256);
  return Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");
}

interface State {
  careerInterest?: CareerInterest;
  session: string | null; // 로그인한 아이디
  users: Record<string, Account>;
  profile: Profile | null;
  now: string; // 가상 시계 (시연용)
  opportunities: Opportunity[];
  followed: string[];
  quests: Record<string, Record<string, boolean>>;
  notices: Notice[];
  newOpps: string[];
}

const initial = (): State => ({
  session: null,
  users: {},
  profile: null,
  now: DEMO_START,
  opportunities: SEED_OPPORTUNITIES,
  followed: [],
  quests: {},
  notices: [],
  newOpps: [],
});

interface Ctx extends State {
  allVisibleOpportunities: Opportunity[];
  recommendations: Recommendation[];
  preparationRecommendations: Recommendation[];
  opportunitySearch: { query: string; status: "idle" | "loading" | "ready" | "fallback"; mode?: string; indexVersion?: string; focus?: string };
  explainOpportunity: (id: string) => Promise<OpportunityExplanation | null>;
  ready: boolean; // 저장소 복원과 서버 세션 확인 완료 여부
  treeSettled: boolean; // 공고와 공고 근거를 다 받아 트리 크기가 정해졌는지(그 전의 진화 판정은 믿지 않는다)
  mode: "server" | "local";
  isAdmin: boolean;
  catalog: CatalogOverrides; // 관리자가 고친 직무·스킬
  catalogVersion: number;
  saveCatalog: (next: CatalogOverrides) => Promise<string | null>;
  // 관리자 계정: 실제·가상 공고를 모두 보고 서버 현황을 볼 수 있다
  nowDate: Date;
  careerPath: ReturnType<typeof buildCareerPath> | null;
  startupCatalog: StartupCatalog;
  startupPlan: StartupPlan | null;
  startupPlanError: string;
  startupApplicationStale: Record<string, boolean>;
  startupPlanRevision: number;
  saveStartupApplication: (body: object, revision?: number) => Promise<void>;
  refreshStartupPlan: () => Promise<void>;
  generateStartupPlan: () => Promise<void>;
  editStartupPlan: (fields: Record<string, string>, newProject?: boolean) => Promise<void>;
  selectStartupOpportunity: (id: string) => Promise<void>;
  getQuestAction: (() => Promise<string | undefined>) | null;
  signup: (id: string, pw: string, interest?: CareerInterest) => Promise<string | null>; // 실패 시 사유 반환
  login: (id: string, pw: string) => Promise<string | null>;
  loginDemo: (id: string, profile: Profile) => Promise<string | null>;
  logout: () => Promise<string | null>;
  finishOnboarding: (profile: Profile) => Promise<string | null>;
  setProfile: (p: Profile) => void;
  setSkill: (skill: string, st: SkillState) => void;
  setScore: (skill: string, value: string) => void; // 점수·등급 저장(값이 있으면 완료로 표시)
  follow: (oppId: string) => void;
  unfollow: (oppId: string) => void;
  toggleQuest: (oppId: string, item: string) => void;
  setNow: (iso: string) => void;
  addOpportunity: (o: Opportunity) => void;
  approve: (oppId: string) => void;
  correctDeadline: (oppId: string, newDeadline: string) => void;
  clearNew: () => void;
  deleteMyData: () => void;
  resetDemo: () => void;
}

const StoreCtx = createContext<Ctx | null>(null);

export function StoreProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<State>(initial);
  const [ready, setReady] = useState(false);
  const [mode, setMode] = useState<"server" | "local">("local");
  // 관리자가 고친 테크트리. 바뀔 때마다 catalogVersion을 올려 화면을 다시 그린다
  const [catalog, setCatalog] = useState<CatalogOverrides>({ skills: {}, jobs: {} });
  const [catalogVersion, setCatalogVersion] = useState(0);
  const [isAdmin, setIsAdmin] = useState(false); // 서버가 알려준 관리자 여부(저장하지 않는다)
  const [oppsLoaded, setOppsLoaded] = useState(false); // 서버 공고 목록의 첫 응답(성공·실패)이 왔는지
  const activeSession = useRef<string | null>(null);
  const stateWrites = useRef(Promise.resolve());
  useEffect(() => { activeSession.current = state.session; }, [state.session]);
  const [planError, setPlanError] = useState<{ owner: string | null; message: string } | null>(null);
  const startupPlanError = planError?.owner === state.session ? planError.message : "";
  const [ownedPlan, setOwnedPlan] = useState<{
    owner: string | null; plan: StartupPlan | null; revision: number; application_stale?: Record<string, boolean>;
  }>({ owner: null, plan: null, revision: 0 });
  // 서버에 저장된 계획이 없으면 시연 계정 서준은 준비해 둔 시연 계획을 쓴다
  const startupPlan = (ownedPlan.owner === state.session ? ownedPlan.plan : null)
    ?? (state.session === "demo-seojun" ? startupDemo as StartupPlan : null);
  const startupApplicationStale = useMemo(() => ownedPlan.owner === state.session ? ownedPlan.application_stale ?? {} : {}, [ownedPlan, state.session]);
  const refreshStartupPlan = useCallback(async () => {
    if (!state.session || activeSession.current !== state.session) return;
    const r = await call("/assistant/startup-plan", "GET", undefined, state.session);
    if (r?.ok && activeSession.current === state.session) {
      setOwnedPlan(previous => previous.owner === state.session && previous.revision > r.data.revision
        ? previous : { owner: state.session, ...r.data });
    }
  }, [state.session]);
  const saveStartupApplication = useCallback(async (body: object, revision = ownedPlan.revision) => {
    if (!state.session || activeSession.current !== state.session) throw new Error("다시 로그인해 주세요.");
    const r = await call("/assistant/startup-application", "POST", { ...body, revision }, state.session);
    if (!r?.ok) {
      if (r?.status === 409) throw new Error("다른 창에서 변경됐어요. 팀 정보를 다시 불러온 뒤 수정 내용을 확인해 주세요.");
      throw new Error(typeof r?.data?.detail === "string" ? r.data.detail : "초안을 저장하지 못했어요. 팀 아이디어·대상 고객과 서버 연결을 확인해 주세요.");
    }
    if (activeSession.current === state.session) {
      setOwnedPlan(previous => previous.owner === state.session && previous.revision > r.data.revision
        ? previous : { owner: state.session, ...r.data });
    }
  }, [ownedPlan.revision, state.session]);
  const generateStartupPlan = useCallback(async () => {
    const owner = state.session;
    if (!owner || activeSession.current !== owner) return;
    const latest = await call("/assistant/startup-plan", "GET", undefined, owner);
    if (!latest?.ok || activeSession.current !== owner) throw new Error("아이템을 불러오지 못했어요.");
    const r = await call("/assistant/startup-plan/generate", "POST", { revision: latest.data.revision }, owner);
    if (!r?.ok) throw new Error(r?.status === 409 ? "계획이 바뀌었어요. 다시 시도해 주세요." : "맞춤 노드를 생성하지 못했어요. 잠시 후 다시 시도해 주세요.");
    if (activeSession.current !== owner) return;
    setOwnedPlan(previous => previous.owner === owner && previous.revision > r.data.revision
      ? previous : { owner, ...r.data });
    if (r.data.plan?.generation_status !== "generated" && r.data.plan?.generation_status !== "fixture") {
      throw new Error("맞춤 생성에 연결하지 못해 기본 준비 항목을 표시하고 있어요.");
    }
  }, [state.session]);
  const patchStartupPlan = useCallback(async (body: object) => {
    if (!state.session || activeSession.current !== state.session) throw new Error("다시 로그인해 주세요.");
    const latest = await call("/assistant/startup-plan", "GET", undefined, state.session);
    if (!latest?.ok || activeSession.current !== state.session) throw new Error("계획을 읽지 못했어요. 다시 시도해 주세요.");
    if (ownedPlan.owner === state.session && JSON.stringify(latest.data.plan) !== JSON.stringify(ownedPlan.plan)) {
      setOwnedPlan({ owner: state.session, ...latest.data });
      throw new Error("다른 창에서 계획이 바뀌었어요. 최신 내용을 확인하고 다시 적용해 주세요.");
    }
    const r = await call("/assistant/startup-plan", "PATCH", { ...body, revision: latest.data.revision }, state.session);
    if (r?.status === 409) {
      await refreshStartupPlan();
      throw new Error("다른 창에서 계획이 바뀌었어요. 최신 내용을 확인하고 다시 적용해 주세요.");
    }
    if (!r?.ok) throw new Error(r?.data?.detail?.message ?? r?.data?.detail ?? "계획을 저장하지 못했어요. 다시 시도해 주세요.");
    if (activeSession.current === state.session) {
      setOwnedPlan(previous => previous.owner === state.session && previous.revision > r.data.revision
        ? previous : { owner: state.session, ...r.data });
    }
  }, [ownedPlan.owner, ownedPlan.plan, refreshStartupPlan, state.session]);
  const setStartupPlanError = useCallback((message: string) => {
    if (activeSession.current === state.session) setPlanError(message ? { owner: state.session, message } : null);
  }, [state.session]);
  const editStartupPlan = useCallback(async (fields: Record<string, string>, newProject = false) => {
    if (!Object.keys(fields).length && !newProject) return;
    try { await patchStartupPlan({ fields, new_project: newProject }); setStartupPlanError(""); }
    catch (error) { setStartupPlanError(error instanceof Error ? error.message : "계획을 저장하지 못했어요."); }
  }, [patchStartupPlan, setStartupPlanError]);
  const selectStartupOpportunity = useCallback(async (id: string) => {
    try { await patchStartupPlan({ opportunity_id: id }); setStartupPlanError(""); }
    catch (error) { setStartupPlanError(error instanceof Error ? error.message : "공고를 연결하지 못했어요."); }
  }, [patchStartupPlan, setStartupPlanError]);
  useEffect(() => {
    if (!ready || !state.session) return;
    const sync = () => { void refreshStartupPlan(); };
    sync();
    window.addEventListener("focus", sync);
    return () => window.removeEventListener("focus", sync);
  }, [ready, state.session, refreshStartupPlan]);
  const [startupCatalog, setStartupCatalog] = useState<StartupCatalog>(STARTUP_CATALOG);

  // 브라우저 저장소(외부 시스템)에서 한 번 복원한다
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    try {
      const raw = localStorage.getItem(KEY);
      if (raw) {
        const saved = JSON.parse(raw);
        // 저장된 공고 목록에 없는 가상 공고(나중에 추가된 것)는 채워 넣는다
        const have = new Set((saved.opportunities ?? []).map((o: Opportunity) => o.id));
        const opportunities = [...(saved.opportunities ?? []), ...SEED_OPPORTUNITIES.filter((o) => !have.has(o.id))];
        const profile = saved.profile;
        // 시연 계정은 매번 직접 선택한다. 저장된 진행 기록은 users에 유지한다.
        const localSession = !isDemo(saved.session) && saved.session && saved.users?.[saved.session];
        setState({ ...initial(), ...saved, opportunities, profile,
          careerInterest: profile ? careerInterestOf(profile) : saved.careerInterest,
          ...(!localSession && { ...emptyUser(), session: null }) });
      }
    } catch {
      /* 저장소 사용 불가 시 기본값 */
    }
    // 서버 세션 확인: 200이면 서버 데이터로 시작, 401이면 로그아웃 상태, 응답이 없으면 로컬 모드
    Promise.all([call("/me"), call("/catalog")]).then(([r, c]) => {
      if (c?.ok && c.data && typeof c.data === "object") {
        applyOverrides(c.data);
        setCatalog({ skills: c.data.skills ?? {}, jobs: c.data.jobs ?? {} });
        setCatalogVersion((v) => v + 1);
      }
      if (r && (r.ok || r.status === 401)) {
        setMode("server");
        setIsAdmin(r.ok && r.data.admin === true);
        setState((s) =>
          r.ok ? { ...s, ...fromServer(r.data.state), session: r.data.id, now: new Date().toISOString() } : isDemo(s.session) ? s : { ...s, ...emptyUser(), session: null },
        );
      }
      setReady(true);
    });
  }, []);
  /* eslint-enable react-hooks/set-state-in-effect */

  const lastSaved = useRef<string | null>(null);
  useEffect(() => {
    if (!ready) return;
    try {
      // Exclude public snapshots before serialization, rather than after a quota failure.
      const saved = JSON.stringify({ ...state,
        ...(mode === "server" && !isDemo(state.session) && { ...emptyUser(), session: null }),
        opportunities: state.opportunities.filter(o => !isCollected(o) || o.id.startsWith("man-")) });
      if (saved === lastSaved.current) return;
      localStorage.setItem(KEY, saved);
      lastSaved.current = saved;
    } catch { /* Browser storage may be disabled. */ }
  }, [state, ready, mode]);

  // 서버 모드: 내 데이터가 바뀌면 잠시 모아 서버에 저장
  const { session, profile, careerInterest, followed, quests, notices, newOpps } = state;
  const writeUserState = useCallback((owner: string, data: UserData) => {
    const previous = stateWrites.current;
    const write = previous.then(() => activeSession.current === owner
      ? call("/me/state", "PUT", { state: data })
      : null);
    stateWrites.current = write.then(() => undefined);
    return write;
  }, []);
  useEffect(() => {
    // During first-time setup the form saves the first complete profile explicitly.
    if (!ready || mode !== "server" || !session || isDemo(session) || !profile) return;
    const t = setTimeout(() => { void writeUserState(session, { profile, careerInterest, followed, quests, notices, newOpps }); }, 600);
    return () => clearTimeout(t);
  }, [ready, mode, session, profile, careerInterest, followed, quests, notices, newOpps, writeUserState]);

  // 상태 변경 후 알림 재계산
  const update = useCallback((fn: (s: State) => State) => {
    setState((prev) => {
      let s = fn(prev);
      s = { ...s, notices: syncNotices(s.notices, s.opportunities, s.followed, new Date(s.now), s.quests) };
      // 로그인 중이면 계정별 데이터에 반영
      if (s.session && s.users[s.session])
        s = { ...s, users: { ...s.users, [s.session]: { ...s.users[s.session], data: pickUser(s) } } };
      return s;
    });
  }, []);

  // 서버가 수집한 실제 공고. 이전에 받아 둔 실제 공고는 서버 목록으로 바꿔 끼운다
  useEffect(() => {
    if (!ready) return;
    let active = true;
    let sequence = 0;
    let lastSignature = "";
    const refresh = async () => {
      const request = ++sequence;
      const r = await call("/opportunities");
      if (active) setOppsLoaded(true);
      if (!active || request !== sequence || !r?.ok || !Array.isArray(r.data)) return;
      const signature = JSON.stringify(r.data.map((o: Opportunity) => [o.id, o.versions]));
      if (signature === lastSignature) return;
      lastSignature = signature;
      update((s) => ({ ...s, opportunities: [...s.opportunities.filter((o) => !isCollected(o)), ...r.data] }));
    };
    void refresh();
    window.addEventListener("focus", refresh);
    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, 60_000);
    return () => { active = false; window.removeEventListener("focus", refresh); window.clearInterval(interval); };
  }, [ready, update]);

  useEffect(() => {
    if (!ready) return;
    let current = true;
    void call("/startup/catalog").then((r) => {
      if (current && r?.ok && Array.isArray(r.data.nodes) && Array.isArray(r.data.opportunities)) {
        registerStartupSkills(startupSkills(r.data));
        setStartupCatalog(r.data);
      }
    });
    return () => { current = false; };
  }, [ready]);
  const allVisibleOpportunities = useMemo(() => {
    const merged = new Map(startupCatalog.opportunities.map(o => [o.id, o]));
    for (const posting of state.opportunities) {
      const previous = merged.get(posting.id);
      if (!previous || latest(posting).version > latest(previous).version
        || latest(posting).version === latest(previous).version && (
          latest(posting).checkedAt > latest(previous).checkedAt
          || latest(posting).checkedAt === latest(previous).checkedAt && startupCatalog === STARTUP_CATALOG)) {
        merged.set(posting.id, posting);
      }
    }
    return visibleOpps({ opportunities: [...merged.values()], session }, isAdmin);
  }, [state.opportunities, session, isAdmin, startupCatalog]);
  const visible = useMemo(() => {
    if (!profile || isAdmin) return allVisibleOpportunities;
    return allVisibleOpportunities.filter((o) => careerInterestOf(profile) === "startup" ? o.type === "창업지원" : o.type !== "창업지원");
  }, [allVisibleOpportunities, isAdmin, profile]);
  const asOf = state.now;
  const searchQuery = useMemo(() => profile ? opportunityQuery(profile, startupPlan) : "", [profile, startupPlan]);
  const searchFocus = profile && careerInterestOf(profile) === "startup"
    ? [startupPlan?.goal, startupPlan?.support].filter(Boolean).join(" ") : "";
  const searchKey = useMemo(() => session && searchQuery ? JSON.stringify([session, searchQuery,
    searchFocus, visible.map(o => [o.id, o.versions, o.sections])]) : "", [session, searchQuery, searchFocus, visible]);
  const [searchSnapshot, setSearchSnapshot] = useState<{ key: string; result: OpportunitySearchResult | null }>();
  useEffect(() => {
    if (!ready || !searchKey) return;
    let current = true;
    const load = async () => {
      let offset = 0;
      let combined: OpportunitySearchResult | null = null;
      do {
        const response = await call("/assistant/opportunity-search", "POST",
          { query: searchQuery, kind: careerInterestOf(profile!), focus: searchFocus, offset, limit: 500 }, session);
        if (!current) return;
        if (!response?.ok || !Array.isArray(response.data.hits)) {
          setSearchSnapshot({ key: searchKey, result: null });
          return;
        }
        const page = response.data as OpportunitySearchResult;
        if (combined && combined.indexVersion !== page.indexVersion) {
          setSearchSnapshot({ key: searchKey, result: null });
          return;
        }
        combined = combined ? { ...page, hits: [...combined.hits, ...page.hits] } : page;
        if (page.nextOffset === null) break;
        if (page.nextOffset <= offset) {
          setSearchSnapshot({ key: searchKey, result: null });
          return;
        }
        offset = page.nextOffset;
      } while (current);
      if (current) setSearchSnapshot({ key: searchKey, result: combined });
    };
    void load();
    return () => { current = false; };
  }, [ready, searchKey, searchQuery, searchFocus, profile, session]);
  const searchResult = searchSnapshot?.key === searchKey ? searchSnapshot.result : null;
  const recommendations = useMemo(() => profile
    ? retrievedRecommendations(visible, profile, new Date(asOf), searchResult) : [],
    [visible, profile, asOf, searchResult]);
  const preparationRecommendations = useMemo(() => profile
    ? retrievedRecommendations(visible, profile, new Date(asOf), searchResult, "preparation") : [],
    [visible, profile, asOf, searchResult]);
  const opportunitySearch = useMemo<Ctx["opportunitySearch"]>(() => ({
    query: searchQuery,
    status: !searchKey ? "idle" : searchSnapshot?.key !== searchKey ? "loading" : searchResult ? "ready" : "fallback",
    mode: searchResult?.mode,
    indexVersion: searchResult?.indexVersion, focus: searchFocus,
  }), [searchQuery, searchKey, searchSnapshot, searchResult, searchFocus]);
  const explainOpportunity = useCallback(async (id: string) => {
    const response = await call("/assistant/opportunity-explanation", "POST",
      { query: searchQuery, postingIds: [id], indexVersion: searchResult?.indexVersion, focus: searchFocus }, session);
    return response?.ok ? response.data as OpportunityExplanation : null;
  }, [searchQuery, session, searchResult, searchFocus]);
  const signalRequest = useMemo(() => profile && careerInterestOf(profile) !== "startup" ? {
    asOf,
    profile: {
      departmentId: profile.departmentId, grade: profile.grade, status: profile.status,
      jobId: profile.jobId, skills: profile.skills, scores: profile.scores,
    },
  } : null, [profile, asOf]);
  const signalKey = signalRequest ? JSON.stringify([session, catalogVersion, signalRequest]) : "";
  const [snapshot, setSnapshot] = useState<{ key: string; signals: TreeSignal[] }>();
  const [signalDone, setSignalDone] = useState("");
  useEffect(() => {
    if (!ready || !signalRequest) return;
    let current = true;
    void call("/preparation/tree-signals", "POST", signalRequest).then((response) => {
      if (current && response?.ok && Array.isArray(response.data.signals)) {
        setSnapshot({ key: signalKey, signals: response.data.signals });
      }
      if (current) setSignalDone(signalKey);
    });
    return () => { current = false; };
  }, [ready, signalKey, signalRequest]);
  const careerPath = useMemo(() => {
    if (!profile) return null;
    const path = buildCareerPath(profile, visible, new Date(asOf), snapshot?.key === signalKey ? snapshot.signals : [],
      startupCatalog, startupPlan ?? undefined);
    return { ...path, tree: withMyNodes(path.tree, profile.myNodes?.[profile.jobId]) };
  }, [profile, signalKey, visible, asOf, snapshot, startupCatalog, startupPlan]);
  const recommendation = careerPath?.recommendedQuest;
  const questRequestKey = recommendation && profile
    ? JSON.stringify([signalKey, profile.weeklyHours, recommendation])
    : "";
  const actionCache = useRef<{ key: string; promise: Promise<string | undefined> } | null>(null);
  const getQuestAction = useMemo(() => {
    if (!questRequestKey || !profile || !recommendation || careerInterestOf(profile) === 'startup') return null;
    const stage = profile.grade <= 1 ? "explore" : profile.grade === 2 ? "prepare" : profile.grade === 3 ? "practice" : "apply";
    const timeBudget = profile.weeklyHours <= 3 ? "short" : profile.weeklyHours <= 8 ? "medium" : "long";
    const body = { skillId: recommendation.skillId, actionKind: recommendation.actionKind,
      basis: recommendation.signals[0]?.basis, stage, timeBudget };
    return () => {
      if (actionCache.current?.key === questRequestKey) return actionCache.current.promise;
      const promise = call("/preparation/quest-action", "POST", body).then((response) =>
        response?.ok && typeof response.data.actionId === "string" ? response.data.actionId : undefined);
      actionCache.current = { key: questRequestKey, promise };
      return promise;
    };
  }, [profile, recommendation, questRequestKey]);
  useEffect(() => {
    if (actionCache.current?.key !== questRequestKey) actionCache.current = null;
  }, [questRequestKey]);

  const api = useMemo<Ctx>(
    () => ({
      ...state,
      recommendations, preparationRecommendations, opportunitySearch, explainOpportunity,
      opportunities: visible,
      allVisibleOpportunities,
      startupCatalog,
      startupPlan, startupPlanError, refreshStartupPlan, generateStartupPlan, editStartupPlan, selectStartupOpportunity,
      startupApplicationStale, saveStartupApplication,
      startupPlanRevision: ownedPlan.revision,
      careerPath,
      getQuestAction,
      isAdmin,
      catalog,
      catalogVersion,
      saveCatalog: async (next) => {
        const r = await call("/admin/catalog", "PUT", next);
        if (!r?.ok) return r ? errorOf(r.data) : "서버에 연결하지 못했어요.";
        applyOverrides(next);
        setCatalog(next);
        setCatalogVersion((v) => v + 1);
        return null;
      },
      ready,
      treeSettled: oppsLoaded && (!signalRequest || signalDone === signalKey),
      mode,
      nowDate: new Date(state.now),
      signup: async (id, pw, interest) => {
        if (mode === "server") {
          const r = await call("/auth/signup", "POST", { id, password: pw, careerInterest: interest });
          if (!r) return "서버에 연결하지 못했어요. 잠시 뒤 다시 시도해 주세요.";
          if (!r.ok) return errorOf(r.data);
          setIsAdmin(r.data.admin === true);
          update((s) => ({ ...s, ...fromServer(r.data.state), session: r.data.id, now: new Date().toISOString() }));
          return null;
        }
        if (!/^[a-z0-9_]{4,16}$/.test(id)) return "아이디는 영문 소문자·숫자 4~16자로 입력해 주세요.";
        if (pw.length < 6) return "비밀번호는 6자 이상으로 입력해 주세요.";
        if (state.users[id]) return "이미 사용 중인 아이디예요.";
        const salt = crypto.randomUUID();
        const hash = await hashPassword(salt, pw);
        const data = { ...emptyUser(), careerInterest: interest };
        update((s) => ({ ...s, ...data, session: id, users: { ...s.users, [id]: { salt, hash, data } } }));
        return null;
      },
      login: async (id, pw) => {
        if (mode === "server") {
          const r = await call("/auth/login", "POST", { id, password: pw });
          if (!r) return "서버에 연결하지 못했어요. 잠시 뒤 다시 시도해 주세요.";
          if (!r.ok) return errorOf(r.data);
          setIsAdmin(r.data.admin === true);
          update((s) => ({ ...s, ...fromServer(r.data.state), session: r.data.id, now: new Date().toISOString() }));
          return null;
        }
        const acc = state.users[id];
        const fail = "아이디 또는 비밀번호가 맞지 않아요.";
        if (!acc || !acc.hash) return fail;
        if ((await hashPassword(acc.salt, pw)) !== acc.hash) return fail;
        update((s) => ({ ...s, ...acc.data, session: id }));
        return null;
      },
      loginDemo: async (id, profile) => {
        if (mode === "server") {
          const result = await call("/auth/logout", "POST");
          if (!result?.ok) return "서버 세션을 종료하지 못했어요. 다시 시도해 주세요.";
        }
        activeSession.current = id;
        setIsAdmin(false);
        update((s) => {
          const restored = restoreDemoProfile(profile, s.users[id]?.data.profile);
          return {
          ...s,
          ...emptyUser(),
          ...(s.users[id]?.data ?? {}),
          profile: restored,
          careerInterest: restored.careerInterest,
          session: id,
          now: DEMO_START,
          users: s.users[id] ? s.users : { ...s.users, [id]: { salt: "", hash: "", data: emptyUser() } },
          };
        });
        return null;
      },
      logout: async () => {
        if (mode === "server" && !isDemo(state.session)) {
          const result = await call("/auth/logout", "POST");
          if (!result?.ok) return "로그아웃하지 못했어요. 다시 시도해 주세요.";
        }
        activeSession.current = null;
        setIsAdmin(false);
        update((s) => ({ ...s, ...emptyUser(), session: null }));
        return null;
      },
      finishOnboarding: async (profile) => {
        const owner = state.session;
        if (!owner) return "다시 로그인해 주세요.";
        const careerInterest = careerInterestOf(profile);
        if (mode === "server" && !isDemo(owner)) {
          const result = await writeUserState(owner, { ...pickUser(state), profile, careerInterest });
          if (!result?.ok) return "프로필을 저장하지 못했어요. 잠시 뒤 다시 시도해 주세요.";
        }
        if (activeSession.current !== owner) return "로그인 계정이 바뀌었어요.";
        update((s) => s.session === owner ? { ...s, profile, careerInterest } : s);
        return null;
      },
      setProfile: (p) => update((s) => ({ ...s, profile: p, careerInterest: careerInterestOf(p) })),
      setScore: (skill, value) =>
        update((s) => {
          if (!s.profile) return s;
          const scores = { ...s.profile.scores };
          if (value) scores[skill] = value;
          else delete scores[skill];
          const cur = s.profile.skills[skill] ?? "none";
          const status = value && cur === "none" ? "self" : cur;
          const inTree = !!careerPath?.tree.some((node) => node.skill === skill);
          return { ...s, profile: { ...recordSkill(s.profile, skill, status, inTree), scores } };
        }),
      setSkill: (skill, st) => {
        if (skill.startsWith("SUP-")) {
          void patchStartupPlan({ node_id: skill, completed: st !== "none" })
            .then(() => setStartupPlanError(""))
            .catch(error => setStartupPlanError(error instanceof Error ? error.message : "완료 상태를 저장하지 못했어요."));
          return;
        }
        update((s) => (s.profile ? { ...s, profile: recordSkill(s.profile, skill, st, !!careerPath?.tree.some((node) => node.skill === skill)) } : s));
      },
      follow: (id) => update((s) => (s.followed.includes(id) ? s : { ...s, followed: [...s.followed, id] })),
      unfollow: (id) =>
        update((s) => ({
          ...s,
          followed: s.followed.filter((x) => x !== id),
          notices: s.notices.map((n) => (n.oppId === id && n.status === "scheduled" ? { ...n, status: "cancelled" } : n)),
        })),
      toggleQuest: (id, item) =>
        update((s) => ({ ...s, quests: { ...s.quests, [id]: { ...s.quests[id], [item]: !s.quests[id]?.[item] } } })),
      setNow: (iso) => update((s) => ({ ...s, now: iso })),
      addOpportunity: (o) =>
        update((s) => {
          const matched =
            s.profile && (o.jobs.includes(s.profile.jobId) || o.jobs.length === 0) && evaluate(o, s.profile).overall !== "fail";
          const notices = matched
            ? [
                ...s.notices,
                {
                  id: `${o.id}:1:새 기회`,
                  oppId: o.id,
                  version: 1,
                  kind: "새 기회" as const,
                  fireAt: s.now,
                  message: `[새 기회] ${o.title} — 내 스킬트리에 연결됐어요. 마감 ${fmt(latest(o).deadline)}`,
                  status: "sent" as const,
                  idempotencyKey: `${o.id}:1:새 기회`,
                },
              ]
            : s.notices;
          return { ...s, opportunities: [...s.opportunities, o], newOpps: [...s.newOpps, o.id], notices };
        }),
      approve: (id) =>
        update((s) => ({ ...s, opportunities: s.opportunities.map((o) => (o.id === id ? { ...o, reviewed: true } : o)) })),
      correctDeadline: (id, nd) =>
        update((s) => ({
          ...s,
          opportunities: s.opportunities.map((o) => {
            if (o.id !== id) return o;
            const v = latest(o);
            const sections = o.sections.map((sec) =>
              sec.id === "§5" ? { ...sec, text: sec.text.replace(/접수 마감: [^.]+까지/, `접수 마감: ${fmt(nd)}까지`) } : sec,
            );
            return {
              ...o,
              sections,
              versions: [
                ...o.versions,
                {
                  version: v.version + 1,
                  checkedAt: s.now,
                  deadline: nd,
                  changes: [{ field: "마감", before: fmt(v.deadline), after: fmt(nd) }],
                },
              ],
            };
          }),
        })),
      clearNew: () => update((s) => ({ ...s, newOpps: [] })),
      deleteMyData: () => {
        if (mode === "server" && !isDemo(state.session)) void call("/me", "DELETE");
        update((s) => {
          const users = { ...s.users };
          if (s.session) delete users[s.session];
          return { ...s, ...emptyUser(), session: null, users };
        });
      },
      resetDemo: () => update(() => initial()),
    }),
    [state, update, ready, oppsLoaded, signalDone, signalKey, signalRequest, mode, isAdmin, catalog, catalogVersion, visible, allVisibleOpportunities, careerPath, getQuestAction, startupCatalog, startupPlan, startupPlanError, refreshStartupPlan, generateStartupPlan, editStartupPlan, selectStartupOpportunity, patchStartupPlan, recommendations, preparationRecommendations, opportunitySearch, explainOpportunity, startupApplicationStale, saveStartupApplication, ownedPlan.revision, writeUserState, setStartupPlanError],
  );

  return <StoreCtx.Provider value={api}>{children}</StoreCtx.Provider>;
}

export function useStore() {
  const c = useContext(StoreCtx);
  if (!c) throw new Error("StoreProvider 밖에서 useStore 사용");
  return c;
}
