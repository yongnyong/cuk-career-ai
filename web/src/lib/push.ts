// 핸드폰·브라우저 푸시 알림 켜기. 전화번호를 받지 않고, 이 기기의 구독 정보와 공고 판정에 쓰는 프로필 일부만 서버에 보낸다.
import { getDepartment } from "./data/departments";
import type { Profile } from "./types";

export type PushState = "unsupported" | "off" | "on" | "blocked";

const headers = (session: string | null) => ({
  "Content-Type": "application/json",
  ...(session?.startsWith("demo-") ? { "x-demo-id": session } : {}),
});

async function post(path: string, session: string | null, body?: unknown) {
  const r = await fetch(`/api/push/${path}`, { method: "POST", headers: headers(session), body: body ? JSON.stringify(body) : undefined, credentials: "same-origin" });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "알림 서버에 닿지 못했어요.");
  return data;
}

const supported = () => typeof window !== "undefined" && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

// 서버 공개키(base64url)를 브라우저가 받는 바이트 배열로 바꾼다
function keyBytes(key: string) {
  const raw = atob((key + "=".repeat((4 - (key.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

/** 공고 판정에 쓰는 값만 고른다. 아이디·입학년도·점수·거주지는 보내지 않는다 */
export const pushProfile = (p: Profile) => ({
  departmentId: p.departmentId,
  field: getDepartment(p.departmentId)?.field ?? "open",
  grade: p.grade,
  status: p.status,
  jobId: p.jobId,
  interests: p.interests.slice(0, 10),
});

export async function pushState(): Promise<PushState> {
  if (!supported()) return "unsupported";
  if (Notification.permission === "denied") return "blocked";
  const reg = await navigator.serviceWorker.getRegistration("/sw.js");
  return reg && (await reg.pushManager.getSubscription()) ? "on" : "off";
}

export async function enablePush(profile: Profile, session: string | null): Promise<PushState> {
  if (!supported()) return "unsupported";
  const keyResponse = await fetch("/api/push/key");
  if (!keyResponse.ok) throw new Error("이 서버는 푸시 알림을 켜 두지 않았어요.");
  const { key } = await keyResponse.json();
  if ((await Notification.requestPermission()) !== "granted") return Notification.permission === "denied" ? "blocked" : "off";
  await navigator.serviceWorker.register("/sw.js");
  const reg = await navigator.serviceWorker.ready;
  const sub = (await reg.pushManager.getSubscription())
    ?? (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) }).catch(() => {
      throw new Error("이 창에서는 알림을 켤 수 없어요. 시크릿 창이면 일반 창에서 다시 열어 주세요.");
    }));
  await post("subscribe", session, { subscription: sub.toJSON(), profile: pushProfile(profile) });
  return "on";
}

export async function disablePush(session: string | null): Promise<PushState> {
  const reg = supported() ? await navigator.serviceWorker.getRegistration("/sw.js") : undefined;
  const sub = await reg?.pushManager.getSubscription();
  if (sub) {
    await post("unsubscribe", session, { endpoint: sub.endpoint }).catch(() => undefined);
    await sub.unsubscribe();
  }
  return supported() ? "off" : "unsupported";
}

/** 알림이 실제로 오는지: 지금 내 조건에 맞는 공고 한 건(closing이면 마감이 가장 가까운 것)을 내 기기로 보낸다 */
export const previewPush = (session: string | null, kind: "new" | "closing" = "new") =>
  post(`preview?kind=${kind}`, session) as Promise<{ sent: number; gone: number; failed: number }>;
