"use client";

import { useEffect, useRef, useState } from "react";
import QRCode from "react-qr-code";
import { apiBase, shareOrigin } from "@/lib/endpoint";
import { claimTvPairing, getRoom, startTvPairing } from "@/lib/api";

const POLL_MS = 2000;
const RETRY_MS = 5000;

interface Props {
  roomId: string;
  notice?: string;
  onToken: (token: string) => void;
}

async function requestPlayerSession(roomId: string, password: string): Promise<string> {
  const res = await fetch(`${apiBase()}/api/rooms/${encodeURIComponent(roomId)}/player-session`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password }),
  });
  if (!res.ok) throw new Error(res.status === 429 ? "嘗試次數過多，請稍後再試。" : "房間密碼錯誤或暫時無法連線。");
  return (await res.json()).access_token as string;
}

/**
 * Unlocks the TV player without typing on the TV (#7).
 *
 * Shows a QR code + 6-digit code; a phone already in the room scans it and
 * approves, then this screen claims the player token with its own secret.
 * A password-free room connects immediately. The room password stays
 * available as a fallback.
 */
export default function PlayerPairing({ roomId, notice, onToken }: Props) {
  const [mode, setMode] = useState<"pair" | "password">("pair");
  const [pair, setPair] = useState<{ code: string; url: string } | null>(null);
  const [status, setStatus] = useState(notice ?? "");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const onTokenRef = useRef(onToken);
  onTokenRef.current = onToken;

  useEffect(() => {
    if (mode !== "pair") return;
    let cancelled = false;
    let timer: number | undefined;
    const wait = (ms: number, fn: () => void) => { timer = window.setTimeout(fn, ms); };

    async function begin() {
      try {
        const room = await getRoom(roomId);
        if (cancelled) return;
        if (!room.has_password) {
          onTokenRef.current(await requestPlayerSession(roomId, ""));
          return;
        }
        const p = await startTvPairing(roomId);
        if (cancelled) return;
        setPair({ code: p.code, url: `${shareOrigin()}/r/${roomId}/remote?pair=${p.code}` });
        poll(p.code, p.secret);
      } catch {
        if (cancelled) return;
        setPair(null);
        setStatus("暫時連不上伺服器，稍後自動重試…");
        wait(RETRY_MS, begin);
      }
    }

    async function poll(code: string, secret: string) {
      if (cancelled) return;
      try {
        const r = await claimTvPairing(roomId, code, secret);
        if (cancelled) return;
        if (r === null) { void begin(); return; }        // expired → new code
        if (r.status === "approved") { onTokenRef.current(r.access_token); return; }
        setStatus("");
        wait(POLL_MS, () => void poll(code, secret));
      } catch {
        if (!cancelled) wait(RETRY_MS, () => void poll(code, secret));
      }
    }

    void begin();
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [mode, roomId]);

  if (mode === "password") {
    return (
      <div className="min-h-screen bg-gray-950 text-white grid place-items-center p-6">
        <form className="w-full max-w-sm space-y-5" onSubmit={async (e) => {
          e.preventDefault(); setBusy(true); setError("");
          try { onToken(await requestPlayerSession(roomId, password)); setPassword(""); }
          catch (err) { setError(err instanceof Error ? err.message : "連線失敗，請重試。"); }
          finally { setBusy(false); }
        }}>
          <h1 className="text-2xl font-bold">用房間密碼連接</h1>
          <p className="text-gray-400">輸入 {roomId} 的房間密碼。這台裝置驗證後，重新整理仍可繼續使用。</p>
          <label className="block">房間密碼<input autoFocus className="mt-2 w-full rounded-xl bg-gray-800 p-3" type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} /></label>
          {error && <p role="alert" className="text-red-400">{error}</p>}
          <button disabled={busy} className="w-full rounded-xl bg-violet-600 p-3 disabled:opacity-50">{busy ? "連接中…" : "連接播放器"}</button>
          <button type="button" onClick={() => { setMode("pair"); setError(""); }} className="w-full rounded-xl bg-white/10 p-3 text-gray-300">改用手機掃碼</button>
        </form>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gray-950 text-white grid place-items-center p-6">
      <div className="flex flex-col md:flex-row items-center gap-10 max-w-3xl">
        <div className="bg-white p-4 rounded-3xl shrink-0">
          {pair ? (
            <QRCode value={pair.url} size={260} bgColor="#ffffff" fgColor="#0f0f0f" />
          ) : (
            <div className="w-[260px] h-[260px] grid place-items-center text-gray-500">準備中…</div>
          )}
        </div>
        <div className="space-y-5 text-center md:text-left">
          <h1 className="text-3xl font-bold">用手機連接這台電視</h1>
          <ol className="text-lg text-gray-300 space-y-2 list-decimal list-inside">
            <li>用已經加入「{roomId}」的手機掃描 QR Code</li>
            <li>確認手機上的配對碼和下面一樣</li>
            <li>按「允許」，電視就會自動開始</li>
          </ol>
          <div>
            <p className="text-gray-500 text-sm">配對碼</p>
            <p className="font-mono text-5xl tracking-[0.3em] text-violet-300">{pair?.code ?? "------"}</p>
          </div>
          <p className="text-gray-500 text-sm min-h-[1.25rem]">{status || "配對碼 5 分鐘內有效，過期會自動換新的。"}</p>
          <button onClick={() => setMode("password")} className="rounded-xl bg-white/10 px-5 py-3 text-gray-300 focus:outline-none focus:ring-2 focus:ring-violet-400">
            改用房間密碼
          </button>
        </div>
      </div>
    </div>
  );
}
