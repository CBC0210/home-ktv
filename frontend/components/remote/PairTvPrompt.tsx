"use client";

import { useState } from "react";
import { approveTvPairing } from "@/lib/api";

interface Props {
  roomId: string;
  roomName: string;
  code: string;
  onClose: () => void;
}

/**
 * Phone side of TV pairing (#7): approve the TV whose QR code was scanned.
 * Sits above the first-join tutorial (z-[70]) so a new guest approves first.
 */
export default function PairTvPrompt({ roomId, roomName, code, onClose }: Props) {
  const [state, setState] = useState<"ask" | "busy" | "done">("ask");
  const [error, setError] = useState<string | null>(null);

  async function approve() {
    setState("busy"); setError(null);
    try {
      await approveTvPairing(roomId, code);
      setState("done");
      window.setTimeout(onClose, 1500);
    } catch (e) {
      setState("ask");
      setError(e instanceof Error ? e.message : "核准失敗，請重試");
    }
  }

  return (
    <div className="fixed inset-0 z-[80] bg-black/85 backdrop-blur-md flex items-center justify-center p-6">
      <div className="bg-[#1a1a1a] border border-white/10 rounded-3xl p-6 w-full max-w-sm shadow-2xl text-center">
        {state === "done" ? (
          <>
            <div className="text-4xl mb-3">✅</div>
            <h2 className="text-white font-bold text-lg">電視已連上</h2>
            <p className="text-white/40 text-sm mt-1">電視畫面會在幾秒內開始</p>
          </>
        ) : (
          <>
            <div className="text-4xl mb-3">📺</div>
            <h2 className="text-white font-bold text-lg">讓這台電視連上「{roomName}」？</h2>
            <p className="text-white/50 text-sm mt-2">請確認電視上顯示的配對碼相同</p>
            <p className="font-mono text-3xl tracking-[0.3em] text-violet-300 my-4">{code}</p>
            {error && <p className="text-red-400 text-xs mb-3">{error}</p>}
            <div className="flex gap-2">
              <button
                onClick={onClose}
                className="flex-1 py-3 rounded-2xl bg-white/8 text-white/70 text-sm hover:bg-white/12 transition-colors"
              >
                取消
              </button>
              <button
                onClick={approve}
                disabled={state === "busy"}
                className="flex-1 py-3 rounded-2xl bg-violet-600 text-white text-sm font-medium hover:bg-violet-500 transition-colors disabled:opacity-40"
              >
                {state === "busy" ? "連接中…" : "允許"}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
