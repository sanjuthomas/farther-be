export function formatAge(seconds: number | null): string {
  if (seconds === null) {
    return "—";
  }
  if (seconds < 60) {
    return `${seconds}s`;
  }
  if (seconds < 3600) {
    return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  }
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return `${h}h ${m}m`;
}

export function shortPath(path: string): string {
  const parts = path.split("/");
  return parts.slice(-2).join("/");
}

export function toneForLag(lag: number): "ok" | "warn" | "bad" {
  if (lag <= 0) {
    return "ok";
  }
  if (lag < 50) {
    return "warn";
  }
  return "bad";
}
