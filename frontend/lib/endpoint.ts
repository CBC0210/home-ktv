/**
 * Where the browser should reach the FastAPI backend.
 *
 * Zero-config default = LAN: the backend runs on the same host as the page,
 * on its own port (8000), so scanning the TV's QR code from a phone on the
 * same Wi-Fi just works — no Cloudflare, no reverse proxy, no env needed.
 *
 * Behind a single-origin reverse proxy / Cloudflare Tunnel, set
 * NEXT_PUBLIC_API_URL to the public origin (e.g. https://ktv.example.com)
 * — it is then used verbatim for HTTP and ws/wss is derived from it.
 *
 * NEXT_PUBLIC_* is inlined by Next at build time; the window branch only
 * runs in the browser (all callers are client components).
 */
const ENV_URL = (process.env.NEXT_PUBLIC_API_URL ?? "").trim().replace(/\/+$/, "");
const API_PORT = (process.env.NEXT_PUBLIC_API_PORT ?? "8000").trim();

// Private/LAN hostnames: when the page itself was opened this way (e.g. the TV
// browser at http://192.168.x.x:3002), talk to the backend directly on the
// LAN even if NEXT_PUBLIC_API_URL points at a tunnel. Otherwise every video
// and audio byte would leave the house, hit Cloudflare and come back, capped
// by the home uplink — which made playback stutter at song start.
const LAN_HOST_RE =
  /^(localhost|127(?:\.\d{1,3}){3}|10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|169\.254(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|[A-Za-z0-9-]+\.local)$/;

export function isLanHost(hostname: string): boolean {
  return LAN_HOST_RE.test(hostname);
}

export function apiBase(): string {
  if (typeof window !== "undefined" && (!ENV_URL || isLanHost(window.location.hostname))) {
    return `${window.location.protocol}//${window.location.hostname}:${API_PORT}`;
  }
  return ENV_URL;
}

/**
 * Origin to put in links/QR codes meant for other devices (phones). Uses the
 * public origin when configured, so a phone on mobile data can still join
 * even when the TV page was opened via its LAN address.
 */
export function shareOrigin(): string {
  if (ENV_URL) return ENV_URL;
  return typeof window !== "undefined" ? window.location.origin : "";
}

export function wsBase(): string {
  const b = apiBase();
  if (b) return b.replace(/^http/, "ws"); // http→ws, https→wss
  if (typeof window !== "undefined") {
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    return `${proto}://${window.location.host}`;
  }
  return "";
}
