export function classifyDiffLine(line: string): string {
  if (line.startsWith("@@")) {
    return "block px-2.5 text-zinc-400 bg-zinc-800/50";
  }
  if (line.startsWith("+")) {
    return "block px-2.5 text-emerald-400 bg-emerald-950/35";
  }
  if (line.startsWith("-")) {
    return "block px-2.5 text-rose-400 bg-rose-950/35";
  }
  return "block px-2.5 text-zinc-300";
}
