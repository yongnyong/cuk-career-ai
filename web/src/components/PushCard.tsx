"use client";
import { useEffect, useState } from "react";
import { BellOff, BellRing, Clock, Send } from "lucide-react";
import { useStore } from "@/lib/store";
import { disablePush, enablePush, previewPush, pushState, type PushState } from "@/lib/push";

const LABEL: Record<PushState, string> = {
  on: "이 기기에서 켜짐",
  off: "꺼짐",
  blocked: "브라우저 설정에서 알림이 차단돼 있어요",
  unsupported: "이 브라우저는 푸시 알림을 지원하지 않아요",
};

/** 핸드폰 알림 켜기. 전화번호 없이 '알림 허용'만으로 이 기기에 맞춤 공고 알림을 보낸다 */
export function PushCard() {
  const s = useStore();
  const [state, setState] = useState<PushState | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");

  useEffect(() => {
    let alive = true;
    pushState().then((v) => alive && setState(v)).catch(() => alive && setState("unsupported"));
    return () => { alive = false; };
  }, []);

  const run = async (work: () => Promise<string>) => {
    setBusy(true);
    setNote("");
    try {
      setNote(await work());
    } catch (e) {
      setNote(e instanceof Error ? e.message : "잠시 뒤에 다시 시도해 주세요.");
    } finally {
      setBusy(false);
    }
  };
  const profile = s.profile;
  if (!profile || state === null) return null;

  return (
    <div className="card space-y-2 p-4 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <BellRing size={16} className="text-accent" />
        <span className="font-bold">핸드폰 알림</span>
        <span className={`chip ${state === "on" ? "bg-emerald-100 text-emerald-700" : "bg-slate-200 text-slate-500"}`}>{LABEL[state]}</span>
        <div className="ml-auto flex flex-wrap gap-1.5">
          {state === "off" && (
            <button className="btn !py-1 text-xs" disabled={busy} onClick={() => run(async () => {
              const next = await enablePush(profile, s.session);
              setState(next);
              return next === "on" ? "켰어요. 맞는 공고가 올라오면 이 기기로 알려 드릴게요." : LABEL[next];
            })}>
              <BellRing size={12} /> 이 기기에서 알림 켜기
            </button>
          )}
          {state === "on" && (
            <>
              <button className="btn !py-1 text-xs" disabled={busy} onClick={() => run(async () => {
                const r = await previewPush(s.session);
                return r.sent ? `알림을 보냈어요(${r.sent}대).` : "보낼 기기를 찾지 못했어요. 알림을 다시 켜 주세요.";
              })}>
                <Send size={12} /> 지금 맞춤 공고 받아 보기
              </button>
              <button className="btn !py-1 text-xs" disabled={busy} onClick={() => run(async () => {
                const r = await previewPush(s.session, "closing");
                return r.sent ? `마감 임박 알림을 보냈어요(${r.sent}대).` : "보낼 기기를 찾지 못했어요. 알림을 다시 켜 주세요.";
              })}>
                <Clock size={12} /> 마감 임박 받아 보기
              </button>
              <button className="btn-ghost !py-1 text-xs" disabled={busy} onClick={() => run(async () => { setState(await disablePush(s.session)); return "껐어요."; })}>
                <BellOff size={12} /> 끄기
              </button>
            </>
          )}
        </div>
      </div>
      <p className="text-xs text-slate-500">
        전화번호를 받지 않아요. 이 기기의 알림 주소와 학과·학년·학적·목표 직무만 저장하고, 새 공고·마감 정정·마감 임박을 조건에 맞는 것만 골라 한 통으로 묶어 보내요.
        홈 화면에 추가하거나 앱으로 설치하면 화면을 닫아도 알림이 와요.
      </p>
      {note && <p className="text-xs text-accent" role="status">{note}</p>}
    </div>
  );
}
